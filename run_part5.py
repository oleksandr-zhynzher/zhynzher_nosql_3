#!/usr/bin/env python3
"""
Part 5 — GDS Algorithms on AuraDB.
AuraDB-specific fixes:
  - gds.graph.project requires {memory: '2GB'} in config
  - gds.util.asNode not available; use path column instead
  - Memory '1GB' is invalid; valid values start at '2GB'
"""

import time
from neo4j import GraphDatabase

URI  = "neo4j+s://d7e96b5d.databases.neo4j.io"
AUTH = ("d7e96b5d", "pKDs40lJ7yP7ot-tgebDtm3VKhKYL_uDuqbdN_Mpx68")
DB   = "d7e96b5d"

driver = GraphDatabase.driver(URI, auth=AUTH, max_connection_lifetime=7200)

def q(cypher, params=None):
    with driver.session(database=DB) as s:
        return list(s.run(cypher, params or {}).data())

def drop_graph(name):
    try: q(f"CALL gds.graph.drop('{name}')")
    except: pass

def banner(title):
    print(f"\n{'═'*62}")
    print(f"  {title}")
    print(f"{'═'*62}")

def show(rows, limit=20):
    for r in rows[:limit]:
        print("  ", {k: v for k, v in r.items()})
    if len(rows) > limit:
        print(f"  ... {len(rows)} total rows")

# Current state check
banner("Database state before Part 5")
for label, cypher in [
    ("Total rels",  "MATCH ()-[r]->() RETURN count(r) AS n"),
    ("RATED",       "MATCH ()-[r:RATED]->() RETURN count(r) AS n"),
    ("HAS_GENRE",   "MATCH ()-[r:HAS_GENRE]->() RETURN count(r) AS n"),
    ("CO_RATED",    "MATCH ()-[r:CO_RATED]->() RETURN count(r) AS n"),
    ("SIMILAR_USER","MATCH ()-[r:SIMILAR_USER]->() RETURN count(r) AS n"),
]:
    n = q(cypher)[0]["n"]
    print(f"  {label:<16}: {n:>10,}")

# ═══════════════════════════════════════════════════════════════
# 5.1 — PageRank on Movie-Movie CO_RATED graph
# CO_RATED edges already exist from run_continue.py (173 800)
# ═══════════════════════════════════════════════════════════════
banner("PART 5.1 — PageRank on Movie CO_RATED graph")

# Drop any stale projections
drop_graph("movieGraph")

n_co = q("MATCH ()-[r:CO_RATED]->() RETURN count(r) AS n")[0]["n"]
if n_co == 0:
    print("  No CO_RATED edges — materialising now...")
    t0 = time.time()
    res = q("""
    CALL apoc.periodic.iterate(
      'MATCH (m1:Movie)<-[r1:RATED]-(u:User)-[r2:RATED]->(m2:Movie)
       WHERE r1.rating = 5 AND r2.rating = 5 AND id(m1) < id(m2)
       WITH m1, m2, count(u) AS w WHERE w >= 3 RETURN m1, m2, w',
      'MERGE (m1)-[co:CO_RATED]->(m2) SET co.weight = w',
      {batchSize: 500, iterateList: false, parallel: false}
    )
    YIELD batches, total RETURN batches, total
    """)
    n_co = q("MATCH ()-[r:CO_RATED]->() RETURN count(r) AS n")[0]["n"]
    print(f"  Materialised {n_co:,} CO_RATED edges in {time.time()-t0:.0f}s")
else:
    print(f"  CO_RATED edges already exist: {n_co:,}")

print("  Creating GDS projection movieGraph (memory=2GB)...")
res = q("""
CALL gds.graph.project(
  'movieGraph',
  'Movie',
  'CO_RATED',
  {
    memory: '2GB',
    undirectedRelationshipTypes: ['CO_RATED'],
    relationshipProperties: ['weight']
  }
)
YIELD graphName, nodeCount, relationshipCount
RETURN graphName, nodeCount, relationshipCount
""")
print(f"  Projection: {res[0]}")

print("  Running PageRank...")
res = q("""
CALL gds.pageRank.write('movieGraph', {
  maxIterations: 20,
  dampingFactor: 0.85,
  writeProperty: 'pageRankScore',
  relationshipWeightProperty: 'weight'
})
YIELD nodePropertiesWritten, ranIterations, didConverge
RETURN nodePropertiesWritten, ranIterations, didConverge
""")
print(f"  PageRank result: {res[0]}")

print("\n  Top-20 movies by PageRank:")
rows = q("""
MATCH (m:Movie) WHERE m.pageRankScore IS NOT NULL
RETURN m.title AS title, m.year AS year,
       round(m.pageRankScore * 10000)/10000 AS pageRank
ORDER BY pageRank DESC LIMIT 20
""")
show(rows, limit=20)

drop_graph("movieGraph")
q("MATCH ()-[co:CO_RATED]-() DELETE co")
print("  movieGraph dropped, CO_RATED deleted.")

# ═══════════════════════════════════════════════════════════════
# 5.2 — Louvain Community Detection on User-User SIMILAR_USER
# ═══════════════════════════════════════════════════════════════
banner("PART 5.2 — Louvain Community Detection on User graph")

drop_graph("userGraph")
q("MATCH ()-[s:SIMILAR_USER]-() DELETE s")

print("  Materialising SIMILAR_USER edges (rating>=4, commonMovies>=5)...")
t0 = time.time()
res = q("""
CALL apoc.periodic.iterate(
  'MATCH (u1:User)-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
   WHERE u1.userId < u2.userId AND r1.rating >= 4 AND r2.rating >= 4
   WITH u1, u2, count(m) AS w WHERE w >= 5
   RETURN u1, u2, w',
  'MERGE (u1)-[s:SIMILAR_USER]->(u2) SET s.weight = w',
  {batchSize: 500, iterateList: false, parallel: false}
)
YIELD batches, total RETURN batches, total
""")
print(f"  Result: {res[0]}  ({time.time()-t0:.0f}s)")

n_sim = q("MATCH ()-[s:SIMILAR_USER]->() RETURN count(s) AS n")[0]["n"]
total_rels = q("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
print(f"  SIMILAR_USER edges: {n_sim:,}  (total rels: {total_rels:,}/400,000)")

print("  Creating GDS projection userGraph (memory=2GB)...")
res = q("""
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
YIELD graphName, nodeCount, relationshipCount
RETURN graphName, nodeCount, relationshipCount
""")
print(f"  Projection: {res[0]}")

print("  Running Louvain...")
res = q("""
CALL gds.louvain.write('userGraph', {
  writeProperty: 'communityId',
  relationshipWeightProperty: 'weight'
})
YIELD communityCount, modularity
RETURN communityCount, modularity
""")
print(f"  Louvain result: {res[0]}")

print("\n  Top-10 communities by size:")
rows = q("""
MATCH (u:User) WHERE u.communityId IS NOT NULL
WITH u.communityId AS community, count(u) AS size
ORDER BY size DESC LIMIT 10
RETURN community, size
""")
show(rows, limit=10)

print("\n  Top-3 genres per community (5-star ratings):")
rows = q("""
MATCH (u:User) WHERE u.communityId IS NOT NULL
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
ORDER BY community
""")
show(rows, limit=10)

drop_graph("userGraph")
# Keep SIMILAR_USER for Dijkstra
print("  userGraph dropped. SIMILAR_USER edges kept for Dijkstra.")

# ═══════════════════════════════════════════════════════════════
# 5.3 — Dijkstra Shortest Path between users
# ═══════════════════════════════════════════════════════════════
banner("PART 5.3 — Dijkstra Shortest Path between users")

# Set inverted cost on edges
q("MATCH ()-[s:SIMILAR_USER]->() SET s.cost = 1.0 / toFloat(s.weight)")
print("  cost = 1/weight set on SIMILAR_USER edges.")

drop_graph("userGraphDijkstra")
res = q("""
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
YIELD graphName, nodeCount, relationshipCount
RETURN graphName, nodeCount, relationshipCount
""")
print(f"  Projection: {res[0]}")

for (uid1, uid2) in [(1, 6040), (100, 5000), (500, 3000)]:
    print(f"\n  Dijkstra: user {uid1} → user {uid2}")
    # Use path column to get node properties (gds.util.asNode not available on AuraDB)
    rows = q(f"""
    MATCH (source:User {{userId: {uid1}}}), (target:User {{userId: {uid2}}})
    CALL gds.shortestPath.dijkstra.stream('userGraphDijkstra', {{
      sourceNode: source,
      targetNode: target,
      relationshipWeightProperty: 'cost'
    }})
    YIELD path, totalCost
    RETURN [n IN nodes(path) | n.userId] AS userIdPath,
           length(path)                  AS hopCount,
           round(totalCost * 1000) / 1000 AS totalCost
    """)
    if rows:
        r = rows[0]
        print(f"    Hops: {r['hopCount']}  Cost: {r['totalCost']}")
        print(f"    Path: {r['userIdPath']}")
    else:
        print("    No path found (users disconnected in this subset).")

drop_graph("userGraphDijkstra")
q("MATCH ()-[s:SIMILAR_USER]-() DELETE s")
print("\n  Cleaned up SIMILAR_USER edges.")

# Final state
banner("Final database state")
for label, cypher in [
    ("Users",       "MATCH (n:User)             RETURN count(n) AS n"),
    ("Movies",      "MATCH (n:Movie)            RETURN count(n) AS n"),
    ("Genres",      "MATCH (n:Genre)            RETURN count(n) AS n"),
    ("RATED",       "MATCH ()-[r:RATED]->()     RETURN count(r) AS n"),
    ("HAS_GENRE",   "MATCH ()-[r:HAS_GENRE]->() RETURN count(r) AS n"),
    ("pageRankScore on Movie",  "MATCH (m:Movie) WHERE m.pageRankScore IS NOT NULL RETURN count(m) AS n"),
    ("communityId on User",     "MATCH (u:User) WHERE u.communityId IS NOT NULL RETURN count(u) AS n"),
]:
    n = q(cypher)[0]["n"]
    print(f"  {label:<30}: {n:>8,}")

driver.close()
print("\nPart 5 complete!")
