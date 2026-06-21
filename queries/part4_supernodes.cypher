// =============================================================
// PART 4 — Supernode Detection
// =============================================================

// ── 4.1 Top-20 Movie nodes by incoming RATED degree ──────────
// Movies that many users rated become supernodes on the in-edge
// side. American Beauty leads with ~3 428 RATED edges.

MATCH (m:Movie)<-[r:RATED]-()
WITH m, count(r) AS inDegree
ORDER BY inDegree DESC LIMIT 20
RETURN m.movieId AS movieId, m.title AS title, inDegree;

// ── 4.2 Top-20 User nodes by outgoing RATED degree ───────────
// Power-users who rated thousands of films are supernodes on
// the out-edge side and slow "find similar users" queries.

MATCH (u:User)-[r:RATED]->()
WITH u, count(r) AS outDegree
ORDER BY outDegree DESC LIMIT 20
RETURN u.userId AS userId, outDegree;

// ── 4.3 Genre nodes by HAS_GENRE degree ──────────────────────
// Drama and Comedy are genre-level supernodes: they connect to
// 1 600+ and 1 200+ movies respectively.

MATCH (g:Genre)<-[r:HAS_GENRE]-()
WITH g, count(r) AS degree
ORDER BY degree DESC
RETURN g.name AS genre, degree;

// ── 4.4 Demonstrate the performance cost of a supernode ───────
// PROFILE shows that traversing American Beauty (3 428 edges)
// forces Neo4j to iterate every neighbor and join two
// adjacency lists before the WHERE filter is applied.

PROFILE
MATCH (u:User {userId: 1})-[:RATED]->(m:Movie {movieId: 2858})<-[:RATED]-(other:User)
RETURN count(other) AS coViewers;

// ── 4.5 Mitigation A: exclude supernodes from co-viewing paths
// Filtering out the top-5 most-rated movies before traversal
// cuts the intermediate row count from millions to thousands.

MATCH (u:User {userId: 1})-[:RATED]->(m:Movie)
WHERE NOT m.movieId IN [2858, 260, 1196, 1210, 480]
MATCH (m)<-[:RATED]-(other:User)
RETURN count(DISTINCT other) AS potentialPeers;

// ── 4.6 Mitigation B: degree-aware filtering ─────────────────
// Cache ratingCount on Movie nodes (run once after loading data)
// so queries can exclude supernodes without an aggregation step.

MATCH (m:Movie)<-[r:RATED]-()
WITH m, count(r) AS cnt
SET m.ratingCount = cnt;

// Now any traversal can cheaply skip supernodes:
MATCH (u:User {userId: 1})-[:RATED]->(m:Movie)
WHERE m.ratingCount < 1000
MATCH (m)<-[:RATED]-(other:User)
RETURN count(DISTINCT other) AS potentialPeers;
