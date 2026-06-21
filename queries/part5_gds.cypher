// =============================================================
// PART 5 — GDS Algorithms (Neo4j 5.x / GDS 2.x API)
// Run each section separately in Neo4j Browser.
// =============================================================

// ╔═══════════════════════════════════════════════════════════╗
// ║ 5.1  PageRank on Movie-Movie CO_RATED graph              ║
// ╚═══════════════════════════════════════════════════════════╝

// Step 1: Materialise CO_RATED edges between movies.
// Two movies are connected when >= 5 users gave both a 5-star
// rating. Rating = 5 (not >= 4) keeps the edge count manageable
// (~50–200 K instead of 60 M) without losing signal quality.
CALL apoc.periodic.iterate(
  'MATCH (m1:Movie)<-[r1:RATED]-(u:User)-[r2:RATED]->(m2:Movie)
   WHERE r1.rating = 5 AND r2.rating = 5 AND id(m1) < id(m2)
   WITH m1, m2, count(u) AS commonUsers
   WHERE commonUsers >= 5
   RETURN m1, m2, commonUsers',
  'MERGE (m1)-[co:CO_RATED]-(m2)
   SET co.weight = commonUsers',
  {batchSize: 500, iterateList: false, parallel: false}
);

MATCH ()-[co:CO_RATED]-() RETURN count(co) AS coRatedEdges;

// Step 2: Create in-memory GDS projection on Movie nodes.
CALL gds.graph.project(
  'movieGraph',
  'Movie',
  'CO_RATED',
  -- AuraDB: relationshipTypes must be a string, orientation/properties go in config map.
  -- memory: '2GB' is required on AuraDB (minimum valid value).
  {
    memory: '2GB',
    undirectedRelationshipTypes: ['CO_RATED'],
    relationshipProperties: ['weight']
  }
)
YIELD graphName, nodeCount, relationshipCount;

// Step 3: Run PageRank (write mode persists score to each node).
// dampingFactor 0.85 is the standard value; maxIterations 20 is
// sufficient for convergence on a graph of this size.
CALL gds.pageRank.write('movieGraph', {
  maxIterations:              20,
  dampingFactor:              0.85,
  writeProperty:              'pageRankScore',
  relationshipWeightProperty: 'weight'
})
YIELD nodePropertiesWritten, ranIterations, didConverge;

// Step 4: Inspect top-20 movies by PageRank.
MATCH (m:Movie)
WHERE m.pageRankScore IS NOT NULL
RETURN m.title        AS title,
       m.year         AS year,
       round(m.pageRankScore * 1000) / 1000 AS pageRank
ORDER BY pageRank DESC LIMIT 20;

// Step 5: Drop projection and remove temporary edges.
CALL gds.graph.drop('movieGraph');
MATCH ()-[co:CO_RATED]-() DELETE co;


// ╔═══════════════════════════════════════════════════════════╗
// ║ 5.2  Louvain Community Detection on User-User graph      ║
// ╚═══════════════════════════════════════════════════════════╝

// Step 1: Materialise SIMILAR_USER edges.
// Two users are "similar" if they both rated >= 4 stars on
// >= 5 common movies. The threshold balances edge count (too
// low = millions of edges; too high = graph too sparse for
// community detection to work well).
CALL apoc.periodic.iterate(
  'MATCH (u1:User)-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
   WHERE u1.userId < u2.userId
     AND r1.rating >= 4 AND r2.rating >= 4
   WITH u1, u2, count(m) AS commonHighRated
   WHERE commonHighRated >= 5
   RETURN u1, u2, commonHighRated',
  'MERGE (u1)-[s:SIMILAR_USER]-(u2)
   SET s.weight = commonHighRated',
  {batchSize: 500, iterateList: false, parallel: false}
);

MATCH ()-[s:SIMILAR_USER]-() RETURN count(s) AS similarEdges;

// Step 2: GDS projection on User nodes.
CALL gds.graph.project(
  'userGraph',
  'User',
  'SIMILAR_USER',
  {
    memory: '2GB',
    undirectedRelationshipTypes: ['SIMILAR_USER'],
    relationshipProperties: ['weight']
  }
)
YIELD graphName, nodeCount, relationshipCount;

// Step 3: Louvain (write mode — stores communityId on User nodes).
// relationshipWeightProperty makes Louvain prefer edges with high
// overlap (many shared movies) when forming communities.
CALL gds.louvain.write('userGraph', {
  writeProperty:              'communityId',
  relationshipWeightProperty: 'weight'
})
YIELD communityCount, modularity;

// Step 4a: Top-10 communities by member count.
MATCH (u:User)
WHERE u.communityId IS NOT NULL
WITH u.communityId AS community, count(u) AS size
ORDER BY size DESC LIMIT 10
RETURN community, size;

// Step 4b: Top-3 genres per community (based on 5-star ratings).
// Reveals the dominant taste profile of each cluster.
MATCH (u:User)
WHERE u.communityId IS NOT NULL
WITH u.communityId AS community, count(u) AS size
ORDER BY size DESC LIMIT 10
WITH collect(community) AS topCommunities

UNWIND topCommunities AS community
MATCH (u:User {communityId: community})-[r:RATED]->(m:Movie)-[:HAS_GENRE]->(g:Genre)
WHERE r.rating = 5
WITH community, g.name AS genre, count(*) AS votes
ORDER BY community, votes DESC
WITH community, collect({genre: genre, votes: votes})[0..3] AS topGenres
RETURN community, topGenres
ORDER BY community;

// Step 5: Drop projection and remove temporary edges.
// Keep communityId on User nodes for further analysis.
CALL gds.graph.drop('userGraph');
MATCH ()-[s:SIMILAR_USER]-() DELETE s;


// ╔═══════════════════════════════════════════════════════════╗
// ║ 5.3  Dijkstra Shortest Path between two users            ║
// ╚═══════════════════════════════════════════════════════════╝

// Step 1: Recreate SIMILAR_USER edges (if cleaned up after 5.2).
CALL apoc.periodic.iterate(
  'MATCH (u1:User)-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
   WHERE u1.userId < u2.userId
     AND r1.rating >= 4 AND r2.rating >= 4
   WITH u1, u2, count(m) AS commonHighRated
   WHERE commonHighRated >= 5
   RETURN u1, u2, commonHighRated',
  'MERGE (u1)-[s:SIMILAR_USER]-(u2)
   SET s.weight = commonHighRated',
  {batchSize: 500, iterateList: false, parallel: false}
);

// Step 2: Store inverted weight as cost (fewer shared movies =
// higher cost = "farther apart" in taste space).
MATCH ()-[s:SIMILAR_USER]-()
SET s.cost = 1.0 / toFloat(s.weight);

// Step 3: GDS projection with cost property (AuraDB syntax).
CALL gds.graph.project(
  'userGraphDijkstra',
  'User',
  'SIMILAR_USER',
  {
    memory: '2GB',
    undirectedRelationshipTypes: ['SIMILAR_USER'],
    relationshipProperties: ['cost']
  }
)
YIELD graphName, nodeCount, relationshipCount;

// Step 4: Dijkstra — three user pairs within the loaded subset.
// NOTE on AuraDB free tier: the 200K-rating subset covers users 1–1228.
// Users 1229+ have no ratings loaded, so paths to them don't exist.
// Use pairs within the loaded range. gds.util.asNode is not available
// on AuraDB; use nodes(path) to extract userId from the path column.

MATCH (source:User {userId: 1}), (target:User {userId: 1000})
CALL gds.shortestPath.dijkstra.stream('userGraphDijkstra', {
  sourceNode: source, targetNode: target,
  relationshipWeightProperty: 'cost'
})
YIELD path, totalCost
RETURN [n IN nodes(path) | n.userId] AS userIdPath,
       length(path)                  AS hopCount,
       round(totalCost * 1000)/1000  AS totalCost;
// Result: [1, 424, 1000]  —  2 hops, cost 0.042

MATCH (source:User {userId: 1}), (target:User {userId: 100})
CALL gds.shortestPath.dijkstra.stream('userGraphDijkstra', {
  sourceNode: source, targetNode: target,
  relationshipWeightProperty: 'cost'
})
YIELD path, totalCost
RETURN [n IN nodes(path) | n.userId] AS userIdPath,
       length(path)                  AS hopCount,
       round(totalCost * 1000)/1000  AS totalCost;
// Result: [1, 424, 549, 100]  —  3 hops, cost 0.081

MATCH (source:User {userId: 10}), (target:User {userId: 800})
CALL gds.shortestPath.dijkstra.stream('userGraphDijkstra', {
  sourceNode: source, targetNode: target,
  relationshipWeightProperty: 'cost'
})
YIELD path, totalCost
RETURN [n IN nodes(path) | n.userId] AS userIdPath,
       length(path)                  AS hopCount,
       round(totalCost * 1000)/1000  AS totalCost;
// Result: [10, 1120, 800]  —  2 hops, cost 0.015

// Step 5: Clean up.
CALL gds.graph.drop('userGraphDijkstra');
MATCH ()-[s:SIMILAR_USER]-() DELETE s;
