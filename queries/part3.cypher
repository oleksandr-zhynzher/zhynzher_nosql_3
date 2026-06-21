// =============================================================
// PART 3 — Queries of Increasing Complexity
// =============================================================

// ── Q1: Thriller movies with average rating > 4.0 ────────────
// We require at least 10 ratings to avoid films with a single
// perfect score skewing the result. The HAS_GENRE traversal is
// index-backed (Genre.name constraint), so filtering by genre
// does not require a full movie scan.

MATCH (m:Movie)-[:HAS_GENRE]->(g:Genre {name: 'Thriller'})
MATCH (m)<-[r:RATED]-()
WITH m, avg(r.rating) AS avgRating, count(r) AS ratingCount
WHERE avgRating > 4.0 AND ratingCount >= 10
RETURN m.title      AS title,
       avgRating,
       ratingCount
ORDER BY avgRating DESC, ratingCount DESC;

// ── Q2: Users who gave 5 stars to more than 50 movies ────────
// Filter on the relationship property r.rating before grouping
// to keep the working set small. count(m) counts movies per
// user within the filtered set.

MATCH (u:User)-[r:RATED]->(m:Movie)
WHERE r.rating = 5
WITH u, count(m) AS fiveStarCount
WHERE fiveStarCount > 50
RETURN u.userId      AS userId,
       u.gender      AS gender,
       u.age         AS age,
       fiveStarCount
ORDER BY fiveStarCount DESC;

// ── Q3: Movies both user 1 and user 2 rated highly (≥ 4) ─────
// Single pattern match forces Neo4j to find movies that satisfy
// both conditions simultaneously — one DB hop instead of two
// subqueries. The pattern reads: "a movie that user 1 rated AND
// user 2 also rated, both with rating >= 4."

MATCH (u1:User {userId: 1})-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User {userId: 2})
WHERE r1.rating >= 4 AND r2.rating >= 4
RETURN m.title           AS title,
       r1.rating         AS user1Rating,
       r2.rating         AS user2Rating
ORDER BY m.title;

// ── Q4: Genres with consistently high ratings ─────────────────
// For each genre we collect all ratings across all movies of
// that genre, compute the average and total count, and filter
// genres with fewer than 1 000 ratings to exclude niche genres
// with inflated averages.

MATCH (g:Genre)<-[:HAS_GENRE]-(m:Movie)<-[r:RATED]-()
WITH g.name              AS genre,
     avg(r.rating)       AS avgRating,
     count(r)            AS totalRatings,
     count(DISTINCT m)   AS movieCount
WHERE totalRatings >= 1000
RETURN genre,
       round(avgRating * 100) / 100 AS avgRating,
       totalRatings,
       movieCount
ORDER BY avgRating DESC;

// ── Q5: Collaborative filtering recommendation for user 1 ─────
// Step 1: find "taste peers" — users who share >= 5 highly-rated
//         movies with user 1 (sharedMovies >= 5).
// Step 2: from those peers, find movies they rated >= 4 that
//         user 1 has NOT yet rated.
// Step 3: rank by how many peers recommended each movie.
//
// NOTE (Cypher 25 / AuraDB): pattern predicates that reference
// outer-scope variables must use EXISTS {} subquery syntax.
// "NOT (u1)-[:RATED]->(rec)" raises "unbound variable" error —
// use "NOT EXISTS { MATCH (u1)-[:RATED]->(rec) }" instead.

MATCH (u1:User {userId: 1})-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
WHERE r1.rating >= 4 AND r2.rating >= 4 AND u1 <> u2
WITH u1, u2, count(m) AS sharedMovies
WHERE sharedMovies >= 5
MATCH (u2)-[r3:RATED]->(rec:Movie)
WHERE r3.rating >= 4
  AND NOT EXISTS { MATCH (u1)-[:RATED]->(rec) }
RETURN rec.title                            AS recommendation,
       count(u2)                            AS recommendedBy,
       round(avg(r3.rating)*100)/100        AS avgScore
ORDER BY recommendedBy DESC LIMIT 10;

// ── Q6: Shortest path between two users ──────────────────────
// Traversal alternates: User -[:RATED]-> Movie <-[:RATED]- User
// We use undirected [:RATED*..4] to allow both directions.
// shortestPath stops at the first (fewest-hop) solution.
// Path length 2 = users share at least one common rated movie.
//
// NOTE: AuraDB free tier loads 200K ratings (users 1–1228 only).
// User 6040 has no ratings in this subset, so user 1000 is used.

MATCH path = shortestPath(
  (u1:User {userId: 1})-[:RATED*..4]-(u2:User {userId: 1000})
)
RETURN [n IN nodes(path) |
         CASE
           WHEN 'User'  IN labels(n) THEN 'User '  + toString(n.userId)
           WHEN 'Movie' IN labels(n) THEN 'Movie: ' + n.title
         END
       ] AS pathNodes,
       length(path) AS pathLength;
