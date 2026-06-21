// =============================================================
// PART 2 — Data Loading
//
// Option A (AuraDB): Push import/ CSVs to GitHub first, then
//   replace the URL below with the GitHub raw URL.
//   Base: https://raw.githubusercontent.com/oleksandr-zhynzher/
//         zhynzher_nosql_3/main/import/
//
// Option B (AuraDB, no public URL): Use run_all.py / run_continue.py
//   which load data via the Python neo4j driver (UNWIND batches).
//   This avoids the file:// limitation on AuraDB entirely.
//   The data was actually loaded this way — see run_continue.py.
//   NOTE: AuraDB free tier allows 400 000 relationships maximum.
//         This script loads 200 000 ratings (first 200K rows).
//
// Option C (local Docker): Replace URL with file:///users.csv etc.
// =============================================================

// ── 0. Constraints & Indexes ─────────────────────────────────
// Create before loading any data — uniqueness constraints
// automatically create backing indexes, which are essential
// for fast MATCH lookups during edge creation.

CREATE CONSTRAINT user_id    IF NOT EXISTS FOR (u:User)  REQUIRE u.userId  IS UNIQUE;
CREATE CONSTRAINT movie_id   IF NOT EXISTS FOR (m:Movie) REQUIRE m.movieId IS UNIQUE;
CREATE CONSTRAINT genre_name IF NOT EXISTS FOR (g:Genre) REQUIRE g.name    IS UNIQUE;

// ── 1. Load Users ─────────────────────────────────────────────
// MERGE prevents duplicates on re-run.
// IN TRANSACTIONS OF N ROWS is the Neo4j 5.x replacement for
// USING PERIODIC COMMIT — requires the :auto prefix in Browser.

:auto LOAD CSV WITH HEADERS FROM
  'https://raw.githubusercontent.com/oleksandr-zhynzher/zhynzher_nosql_3/main/import/users.csv'
  AS row
CALL {
  WITH row
  MERGE (u:User {userId: toInteger(row.userId)})
  SET u.gender     = row.gender,
      u.age        = toInteger(row.age),
      u.occupation = toInteger(row.occupation)
} IN TRANSACTIONS OF 1000 ROWS;

// ── 2. Load Movies + Genre nodes + HAS_GENRE edges ────────────
// Year extraction: every MovieLens title ends with " (YYYY)" —
// the last 5 chars are "YYYY)" so we take 4 chars starting at
// position size-5. Validated against all 3 883 titles.
// Genres are pipe-joined in the CSV; UNWIND splits them.

:auto LOAD CSV WITH HEADERS FROM
  'https://raw.githubusercontent.com/oleksandr-zhynzher/zhynzher_nosql_3/main/import/movies.csv'
  AS row
CALL {
  WITH row
  MERGE (m:Movie {movieId: toInteger(row.movieId)})
  SET m.title = row.title,
      m.year  = toInteger(substring(row.title, size(row.title) - 5, 4))
  WITH m, split(row.genres, '|') AS genres
  UNWIND genres AS gname
  MERGE (g:Genre {name: gname})
  MERGE (m)-[:HAS_GENRE]->(g)
} IN TRANSACTIONS OF 500 ROWS;

// ── 3. Load RATED relationships (1 000 209 rows) ──────────────
// A single transaction would time out on AuraDB.
// apoc.periodic.iterate splits work into batchSize chunks.
// parallel: false avoids race conditions when MERGEing nodes
// (safe here since User/Movie nodes already exist and we CREATE
// the edge — but kept false for stability on free-tier AuraDB).
// We use CREATE (not MERGE) because the dataset has no duplicate
// ratings per user-movie pair, making CREATE faster.

CALL apoc.periodic.iterate(
  'LOAD CSV WITH HEADERS FROM
     "https://raw.githubusercontent.com/oleksandr-zhynzher/zhynzher_nosql_3/main/import/ratings.csv"
     AS row
   RETURN row',
  'MATCH (u:User  {userId:  toInteger(row.userId)})
   MATCH (m:Movie {movieId: toInteger(row.movieId)})
   CREATE (u)-[:RATED {rating:    toInteger(row.rating),
                        timestamp: toInteger(row.timestamp)}]->(m)',
  {batchSize: 5000, iterateList: true, parallel: false}
);

// ── 4. Verification ───────────────────────────────────────────
// Expected: 6040 Users, 3883 Movies, 18 Genres
//           1 000 209 RATED edges, ~5562 HAS_GENRE edges

MATCH (u:User)    RETURN 'Users'     AS entity, count(u) AS n UNION ALL
MATCH (m:Movie)   RETURN 'Movies'   AS entity, count(m) AS n UNION ALL
MATCH (g:Genre)   RETURN 'Genres'   AS entity, count(g) AS n UNION ALL
MATCH ()-[r:RATED]-()     RETURN 'RATED'     AS entity, count(r) AS n UNION ALL
MATCH ()-[r:HAS_GENRE]-() RETURN 'HAS_GENRE' AS entity, count(r) AS n;
