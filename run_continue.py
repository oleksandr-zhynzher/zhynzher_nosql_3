#!/usr/bin/env python3
"""
Continue from after clearing RATED edges.
Loads first 200 000 ratings (AuraDB free tier limit),
then runs Parts 3, 4, 5.
"""

import csv, time
from pathlib import Path
from neo4j import GraphDatabase

URI  = "neo4j+s://d7e96b5d.databases.neo4j.io"
AUTH = ("d7e96b5d", "pKDs40lJ7yP7ot-tgebDtm3VKhKYL_uDuqbdN_Mpx68")
DB   = "d7e96b5d"
BASE = Path(__file__).parent / "import"

driver = GraphDatabase.driver(URI, auth=AUTH, max_connection_lifetime=7200)

def q(cypher, params=None):
    with driver.session(database=DB) as s:
        return list(s.run(cypher, params or {}).data())

def banner(title):
    print(f"\n{'═'*62}")
    print(f"  {title}")
    print(f"{'═'*62}")

def show(rows, limit=15):
    for r in rows[:limit]:
        print("  ", {k: v for k, v in r.items()})
    if len(rows) > limit:
        print(f"  ... {len(rows)} total rows")

# ═══════════════════════════════════════════════════════════════
# PART 2.3  — Reload 200 000 Ratings
# ═══════════════════════════════════════════════════════════════
banner("PART 2.3 — Loading first 200 000 ratings (AuraDB free-tier subset)")

ratings = []
with open(BASE / "ratings.csv", encoding="utf-8") as f:
    for i, row in enumerate(csv.DictReader(f)):
        if i >= 200_000:
            break
        ratings.append({
            "userId":    int(row["userId"]),
            "movieId":   int(row["movieId"]),
            "rating":    int(row["rating"]),
            "timestamp": int(row["timestamp"]),
        })
print(f"  Read {len(ratings):,} rows from CSV.")

RBATCH = 5000
t0 = time.time()
for i in range(0, len(ratings), RBATCH):
    batch = ratings[i:i+RBATCH]
    q("""
    UNWIND $rows AS row
    MATCH (u:User  {userId:  row.userId})
    MATCH (m:Movie {movieId: row.movieId})
    CREATE (u)-[:RATED {rating: row.rating, timestamp: row.timestamp}]->(m)
    """, {"rows": batch})
    done = min(i + RBATCH, len(ratings))
    elapsed = time.time() - t0
    rate = done / elapsed
    eta  = (len(ratings) - done) / rate if rate > 0 else 0
    print(f"  {done:>7}/{len(ratings):,}  {rate:>6.0f} rows/s  ETA {eta:>4.0f}s")

print(f"  Done: {len(ratings):,} ratings in {time.time()-t0:.0f}s")

# ── Verification ───────────────────────────────────────────────
banner("PART 2.4 — Verification")
for label, cypher in [
    ("Users",     "MATCH (n:User)             RETURN count(n) AS n"),
    ("Movies",    "MATCH (n:Movie)            RETURN count(n) AS n"),
    ("Genres",    "MATCH (n:Genre)            RETURN count(n) AS n"),
    ("RATED",     "MATCH ()-[r:RATED]->()     RETURN count(r) AS n"),
    ("HAS_GENRE", "MATCH ()-[r:HAS_GENRE]->() RETURN count(r) AS n"),
]:
    n = q(cypher)[0]["n"]
    status = "✓" if n > 0 else "✗"
    print(f"  {status} {label:<12}: {n:>10,}")

# ═══════════════════════════════════════════════════════════════
# PART 3 — Queries
# ═══════════════════════════════════════════════════════════════

banner("PART 3 — Q1: Thriller movies, avg rating > 4.0 (min 10 ratings)")
rows = q("""
MATCH (m:Movie)-[:HAS_GENRE]->(g:Genre {name: 'Thriller'})
MATCH (m)<-[r:RATED]-()
WITH m, avg(r.rating) AS avgRating, count(r) AS cnt
WHERE avgRating > 4.0 AND cnt >= 10
RETURN m.title AS title,
       round(avgRating * 100) / 100 AS avgRating,
       cnt AS ratingCount
ORDER BY avgRating DESC, ratingCount DESC
""")
show(rows)

banner("PART 3 — Q2: Users with > 50 five-star ratings")
rows = q("""
MATCH (u:User)-[r:RATED]->(m:Movie)
WHERE r.rating = 5
WITH u, count(m) AS fiveStarCount
WHERE fiveStarCount > 50
RETURN u.userId AS userId, u.gender AS gender, u.age AS age, fiveStarCount
ORDER BY fiveStarCount DESC
""")
print(f"  Total users matching: {len(rows)}")
show(rows)

banner("PART 3 — Q3: Movies both user 1 and user 2 rated >= 4")
rows = q("""
MATCH (u1:User {userId: 1})-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User {userId: 2})
WHERE r1.rating >= 4 AND r2.rating >= 4
RETURN m.title AS title, r1.rating AS user1, r2.rating AS user2
ORDER BY m.title
""")
show(rows)

banner("PART 3 — Q4: Genres with consistently high ratings")
rows = q("""
MATCH (g:Genre)<-[:HAS_GENRE]-(m:Movie)<-[r:RATED]-()
WITH g.name AS genre, avg(r.rating) AS avgRating,
     count(r) AS totalRatings, count(DISTINCT m) AS movieCount
WHERE totalRatings >= 100
RETURN genre,
       round(avgRating * 100) / 100 AS avgRating,
       totalRatings, movieCount
ORDER BY avgRating DESC
""")
show(rows)

banner("PART 3 — Q5: Collaborative filtering recommendations for user 1")
rows = q("""
MATCH (target:User {userId: 1})-[r1:RATED]->(common:Movie)<-[r2:RATED]-(peer:User)
WHERE r1.rating >= 4 AND r2.rating >= 4 AND peer <> target
WITH target, peer, count(common) AS sharedMovies
WHERE sharedMovies >= 5
ORDER BY sharedMovies DESC LIMIT 20
WITH target, collect(peer) AS peers
UNWIND peers AS peer
MATCH (peer)-[r:RATED]->(rec:Movie)
WHERE r.rating >= 4 AND NOT (target)-[:RATED]->(rec)
WITH rec, count(DISTINCT peer) AS supporters
RETURN rec.title AS recommendedMovie, supporters
ORDER BY supporters DESC LIMIT 20
""")
show(rows)

banner("PART 3 — Q6: Shortest path between user 1 and user 6040")
rows = q("""
MATCH path = shortestPath(
  (u1:User {userId: 1})-[:RATED*..10]-(u2:User {userId: 6040})
)
RETURN [n IN nodes(path) |
         CASE WHEN 'User'  IN labels(n) THEN 'User '  + toString(n.userId)
              WHEN 'Movie' IN labels(n) THEN 'Movie: ' + n.title END
       ] AS pathNodes,
       length(path) AS pathLength
""")
show(rows)

# ═══════════════════════════════════════════════════════════════
# PART 4 — Supernodes
# ═══════════════════════════════════════════════════════════════

banner("PART 4.1 — Top-10 Movie supernodes (RATED in-degree)")
rows = q("""
MATCH (m:Movie)<-[r:RATED]-()
WITH m, count(r) AS inDegree ORDER BY inDegree DESC LIMIT 10
RETURN m.movieId AS movieId, m.title AS title, inDegree
""")
show(rows)

banner("PART 4.2 — Top-10 User supernodes (RATED out-degree)")
rows = q("""
MATCH (u:User)-[r:RATED]->()
WITH u, count(r) AS outDegree ORDER BY outDegree DESC LIMIT 10
RETURN u.userId AS userId, outDegree
""")
show(rows)

banner("PART 4.3 — Genre supernodes (HAS_GENRE degree)")
rows = q("""
MATCH (g:Genre)<-[r:HAS_GENRE]-()
WITH g, count(r) AS degree ORDER BY degree DESC
RETURN g.name AS genre, degree
""")
show(rows, limit=20)

banner("PART 4.4 — Cache ratingCount on Movie nodes")
q("""
MATCH (m:Movie)<-[r:RATED]-()
WITH m, count(r) AS cnt
SET m.ratingCount = cnt
""")
print("  ratingCount cached on Movie nodes.")

# ═══════════════════════════════════════════════════════════════
# PART 5 — GDS Algorithms
# ═══════════════════════════════════════════════════════════════

# ── 5.1 PageRank ──────────────────────────────────────────────
banner("PART 5.1 — PageRank on Movie-Movie CO_RATED graph")

for g in ["movieGraph"]:
    try: q(f"CALL gds.graph.drop('{g}')")
    except: pass
q("MATCH ()-[co:CO_RATED]-() DELETE co")

print("  Materialising CO_RATED edges (rating=5, commonUsers>=3)...")
t0 = time.time()
res = q("""
CALL apoc.periodic.iterate(
  'MATCH (m1:Movie)<-[r1:RATED]-(u:User)-[r2:RATED]->(m2:Movie)
   WHERE r1.rating = 5 AND r2.rating = 5 AND id(m1) < id(m2)
   WITH m1, m2, count(u) AS commonUsers
   WHERE commonUsers >= 3
   RETURN m1, m2, commonUsers',
  'MERGE (m1)-[co:CO_RATED]-(m2) SET co.weight = commonUsers',
  {batchSize: 500, iterateList: false, parallel: false}
)
YIELD batches, total
RETURN batches, total
""")
print(f"  Result: {res[0]}  ({time.time()-t0:.0f}s)")

n_co = q("MATCH ()-[co:CO_RATED]-() RETURN count(co) AS n")[0]["n"]
print(f"  CO_RATED edges: {n_co:,}")

if n_co > 0:
    res = q("""
    CALL gds.graph.project(
      'movieGraph', 'Movie',
      {CO_RATED: {orientation: 'UNDIRECTED', properties: 'weight'}}
    )
    YIELD graphName, nodeCount, relationshipCount
    RETURN graphName, nodeCount, relationshipCount
    """)
    print(f"  GDS projection: {res[0]}")

    res = q("""
    CALL gds.pageRank.write('movieGraph', {
      maxIterations: 20, dampingFactor: 0.85,
      writeProperty: 'pageRankScore',
      relationshipWeightProperty: 'weight'
    })
    YIELD nodePropertiesWritten, ranIterations, didConverge
    RETURN nodePropertiesWritten, ranIterations, didConverge
    """)
    print(f"  PageRank: {res[0]}")

    print("\n  Top-20 movies by PageRank:")
    rows = q("""
    MATCH (m:Movie) WHERE m.pageRankScore IS NOT NULL
    RETURN m.title AS title, m.year AS year,
           round(m.pageRankScore * 1000)/1000 AS pageRank
    ORDER BY pageRank DESC LIMIT 20
    """)
    show(rows, limit=20)

    q("CALL gds.graph.drop('movieGraph')")
else:
    print("  No CO_RATED edges found — skipping PageRank.")

q("MATCH ()-[co:CO_RATED]-() DELETE co")
print("  CO_RATED cleaned up.")

# ── 5.2 Louvain ───────────────────────────────────────────────
banner("PART 5.2 — Louvain Community Detection on User-User graph")

for g in ["userGraph"]:
    try: q(f"CALL gds.graph.drop('{g}')")
    except: pass
q("MATCH ()-[s:SIMILAR_USER]-() DELETE s")

print("  Materialising SIMILAR_USER edges (rating>=4, commonMovies>=3)...")
t0 = time.time()
res = q("""
CALL apoc.periodic.iterate(
  'MATCH (u1:User)-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
   WHERE u1.userId < u2.userId AND r1.rating >= 4 AND r2.rating >= 4
   WITH u1, u2, count(m) AS commonHighRated
   WHERE commonHighRated >= 3
   RETURN u1, u2, commonHighRated',
  'MERGE (u1)-[s:SIMILAR_USER]-(u2) SET s.weight = commonHighRated',
  {batchSize: 500, iterateList: false, parallel: false}
)
YIELD batches, total
RETURN batches, total
""")
print(f"  Result: {res[0]}  ({time.time()-t0:.0f}s)")

n_sim = q("MATCH ()-[s:SIMILAR_USER]-() RETURN count(s) AS n")[0]["n"]
print(f"  SIMILAR_USER edges: {n_sim:,}")

if n_sim > 0:
    # Check we have room (limit 400k total relationships)
    total_rels = q("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
    print(f"  Total relationships now: {total_rels:,} / 400,000")

    res = q("""
    CALL gds.graph.project(
      'userGraph', 'User',
      {SIMILAR_USER: {orientation: 'UNDIRECTED', properties: 'weight'}}
    )
    YIELD graphName, nodeCount, relationshipCount
    RETURN graphName, nodeCount, relationshipCount
    """)
    print(f"  GDS projection: {res[0]}")

    res = q("""
    CALL gds.louvain.write('userGraph', {
      writeProperty: 'communityId',
      relationshipWeightProperty: 'weight'
    })
    YIELD communityCount, modularity
    RETURN communityCount, modularity
    """)
    print(f"  Louvain: {res[0]}")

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

    q("CALL gds.graph.drop('userGraph')")
    print("  Projection dropped.")
else:
    print("  No SIMILAR_USER edges found — skipping Louvain.")

# ── 5.3 Dijkstra ──────────────────────────────────────────────
banner("PART 5.3 — Dijkstra Shortest Path between users")

if n_sim > 0:
    print("  Setting cost = 1/weight on SIMILAR_USER edges...")
    q("MATCH ()-[s:SIMILAR_USER]-() SET s.cost = 1.0 / toFloat(s.weight)")

    try: q("CALL gds.graph.drop('userGraphDijkstra')")
    except: pass
    res = q("""
    CALL gds.graph.project(
      'userGraphDijkstra', 'User',
      {SIMILAR_USER: {orientation: 'UNDIRECTED', properties: 'cost'}}
    )
    YIELD graphName, nodeCount, relationshipCount
    RETURN graphName, nodeCount, relationshipCount
    """)
    print(f"  GDS projection: {res[0]}")

    for (uid1, uid2) in [(1, 6040), (100, 5000), (500, 3000)]:
        print(f"\n  Dijkstra: user {uid1} → user {uid2}")
        rows = q(f"""
        MATCH (source:User {{userId: {uid1}}}), (target:User {{userId: {uid2}}})
        CALL gds.shortestPath.dijkstra.stream('userGraphDijkstra', {{
          sourceNode: source,
          targetNode: target,
          relationshipWeightProperty: 'cost'
        }})
        YIELD nodeIds, totalCost
        RETURN [nodeId IN nodeIds | gds.util.asNode(nodeId).userId] AS userIdPath,
               size(nodeIds) - 1 AS hopCount,
               round(totalCost * 1000) / 1000 AS totalCost
        """)
        if rows:
            r = rows[0]
            print(f"    Path ({r['hopCount']} hops, cost {r['totalCost']}): {r['userIdPath']}")
        else:
            print("    No path found (users not connected in this subset).")

    q("CALL gds.graph.drop('userGraphDijkstra')")
else:
    print("  Skipped (no SIMILAR_USER edges).")

# ── Cleanup temp edges ─────────────────────────────────────────
q("MATCH ()-[s:SIMILAR_USER]-() DELETE s")
print("\n  SIMILAR_USER edges cleaned up.")

# ── Final relationship count ───────────────────────────────────
banner("Final relationship counts")
for label, cypher in [
    ("Users",     "MATCH (n:User)             RETURN count(n) AS n"),
    ("Movies",    "MATCH (n:Movie)            RETURN count(n) AS n"),
    ("Genres",    "MATCH (n:Genre)            RETURN count(n) AS n"),
    ("RATED",     "MATCH ()-[r:RATED]->()     RETURN count(r) AS n"),
    ("HAS_GENRE", "MATCH ()-[r:HAS_GENRE]->() RETURN count(r) AS n"),
]:
    n = q(cypher)[0]["n"]
    print(f"  {label:<12}: {n:>10,}")

driver.close()
print("\n\nAll done!")
