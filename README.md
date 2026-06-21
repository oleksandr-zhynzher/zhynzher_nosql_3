# MovieLens 1M — Neo4j Knowledge Graph

Рекомендаційний рушій на базі графа знань. Датасет: [MovieLens 1M](https://grouplens.org/datasets/movielens/1m/) (GroupLens Research).

## Швидкий старт

```bash
# 1. Конвертуємо .dat → CSV
python3 convert.py

# 2. Комітимо і пушимо — щоб GitHub raw URLs стали доступні для AuraDB
git add import/ && git commit -m "add import CSVs" && git push

# 3. Відкриваємо Neo4j Browser (AuraDB або http://localhost:7474)
#    і запускаємо файли з queries/ по черзі
```

**AuraDB підключення:**
```
URI:      neo4j+s://d7e96b5d.databases.neo4j.io
Username: d7e96b5d
Database: d7e96b5d
```

**Локальний Docker (альтернатива):**
```bash
docker-compose up -d
# Browser: http://localhost:7474  login: neo4j / password123
```

---

## Датасет

| Файл | Опис | Рядків |
|------|------|--------|
| `movies.dat` | MovieID :: Title (рік) :: Жанри | 3 883 |
| `users.dat`  | UserID :: Стать :: Вік :: Професія :: ZIP | 6 040 |
| `ratings.dat`| UserID :: MovieID :: Оцінка (1–5) :: Unix-timestamp | 1 000 209 |

Кодування: Latin-1, роздільник `::`. `convert.py` конвертує в UTF-8 CSV.

---

## Частина 1 — Схема графа

### ASCII-діаграма

```
(User)──────────────────────────────────────────(Movie)
  │   [:RATED {rating, timestamp}]                 │
  │   (направлено: User → Movie)                   │
  │                                                │
  │                               [:HAS_GENRE]     │
  │                               (Movie → Genre)  │
  │                                                ▼
  │                                            (Genre)
  │
  └─ властивості: userId, gender, age, occupation

(Movie) властивості: movieId, title, year
(Genre) властивості: name
```

### 1. Які сутності стали вузлами, а які — ребрами?

| Сутність | Тип | Обґрунтування |
|----------|-----|---------------|
| `User` | Вузол | Незалежна сутність із власними властивостями (демографія); є стартовою точкою більшості запитів |
| `Movie` | Вузол | Незалежна сутність; часто є ціллю фільтрації та агрегації |
| `Genre` | Вузол | Спільний між фільмами; дозволяє жанрові обходи без сканування Movie-властивостей |
| `Rating` | Ребро `[:RATED]` | Це зв'язок між User та Movie — не існує окремо від пари. Оцінка не є незалежною сутністю |
| `Рейтинг жанру` | Властивість ребра | Агрегована характеристика, а не окрема сутність |

**Правило**: сутність стає вузлом, якщо до неї звертаються самостійно або вона є вузлом маршруту. Зв'язок між двома сутностями — це ребро.

### 2. Оцінка — ребро чи окремий вузол?

**Обрано: ребро `(User)-[:RATED {rating, timestamp}]->(Movie)`**

| Критерій | Ребро `[:RATED]` | Вузол `(:Rating)` |
|----------|-----------------|-------------------|
| Кількість хопів для "хто оцінив фільм X?" | 1 | 2 |
| Незалежний запит оцінки | Неможливий | Можливий |
| Розмір графа | 1M ребер | 1M вузлів + 2M ребер |
| Продуктивність типових запитів | Вища | Нижча |
| Доречно, якщо | Оцінка завжди належить парі user–movie | Потрібні відгуки/коментарі окремо від pair |

У цьому датасеті оцінка ніколи не існує без прив'язки до конкретної пари user–movie, тому модель ребра є правильним вибором. Якби з'явились рецензії, теги чи анотації — тоді варто винести Rating в окремий вузол.

### 3. Чому Genre — окремий вузол, а не список у властивості Movie?

**Технічна причина:** `MATCH (m)-[:HAS_GENRE]->(g:Genre {name:'Drama'})` використовує індекс (`Genre.name IS UNIQUE`) і виконується за O(1). Варіант `WHERE 'Drama' IN m.genres` вимагає повного сканування всіх Movie-вузлів — O(N).

**Аналітична причина:** Окремий вузол Genre дозволяє:
- Знаходити всі фільми жанру як обхід графа, а не рядковий пошук
- Агрегувати рейтинги по жанрах через RATED → Movie → HAS_GENRE
- Відкривати зв'язки між жанрами (які жанри частіше поєднуються?)

---

## Частина 2 — Завантаження даних

Файл: `queries/part2_load.cypher`

**Порядок:**
1. Унікальні обмеження на `User.userId`, `Movie.movieId`, `Genre.name` — автоматично створюють індекси
2. Завантаження `User` вузлів через `MERGE` батчами по 1 000 рядків
3. Завантаження `Movie` + `Genre` вузлів + ребер `HAS_GENRE` (батчі по 500 рядків)
4. Завантаження 1M ребер `RATED` через `apoc.periodic.iterate` (batch 5 000, `parallel: false`)
5. Перевірка кількостей

**Чому `IN TRANSACTIONS OF N ROWS`?** Це Neo4j 5.x заміна `USING PERIODIC COMMIT`. Розбиває одну велику транзакцію на ізольовані мікро-транзакції, запобігаючи переповненню heap.

**Чому `CREATE` (не `MERGE`) для RATED?** Датасет гарантує унікальність пари (user, movie) — дублів немає. `CREATE` значно швидший від `MERGE`, бо не виконує lookup перед вставкою.

**Чому `parallel: false`?** При паралельному завантаженні кілька потоків можуть конкурувати за одні й ті ж вузли при MERGE. Оскільки тут вузли вже існують і ми лише CREATE ребра, `parallel: true` теоретично безпечний, але `false` усуває ризик deadlock на AuraDB free tier.

**Очікувані результати після завантаження:**
```
Users:     6 040
Movies:    3 883
Genres:      18
RATED:  1 000 209
HAS_GENRE:  ~5 562
```

---

## Частина 3 — Запити

Файл: `queries/part3.cypher`

### Q1 — Thriller-фільми із середнім рейтингом > 4.0

```cypher
MATCH (m:Movie)-[:HAS_GENRE]->(g:Genre {name: 'Thriller'})
MATCH (m)<-[r:RATED]-()
WITH m, avg(r.rating) AS avgRating, count(r) AS ratingCount
WHERE avgRating > 4.0 AND ratingCount >= 10
RETURN m.title, avgRating, ratingCount
ORDER BY avgRating DESC, ratingCount DESC;
```
Пояснення: мінімум 10 оцінок усуває викиди (фільм з однією оцінкою 5★). Обхід `[:HAS_GENRE]` індексований.

**Результат (топ-5 з 15):** The Usual Suspects (4.56), The Third Man (4.52), Rear Window (4.49), A Close Shave (4.44), Gaslight (4.43).

![Q1 Thriller Result](screenshots/16_q1_result.png)

### Q2 — Користувачі, які поставили 5★ понад 50 фільмам

```cypher
MATCH (u:User)-[r:RATED]->(m:Movie)
WHERE r.rating = 5
WITH u, count(m) AS fiveStarCount
WHERE fiveStarCount > 50
RETURN u.userId, u.gender, u.age, fiveStarCount
ORDER BY fiveStarCount DESC;
```
Пояснення: фільтр `WHERE r.rating = 5` на рівні ребра зменшує робочий набір до ~20% від усіх RATED ще до агрегації.

**Результат (топ-10):** User 549 (402), User 53 (353), User 1015 (308), User 412 (272), User 195 (262).

![Q2 Five-Star Users](screenshots/17_q2_result.png)

### Q3 — Фільми, які обидва користувачі (1 і 2) оцінили ≥ 4

```cypher
MATCH (u1:User {userId: 1})-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User {userId: 2})
WHERE r1.rating >= 4 AND r2.rating >= 4
RETURN m.title, r1.rating AS user1Rating, r2.rating AS user2Rating
ORDER BY m.title;
```
Пояснення: один патерн у MATCH змушує Neo4j знайти фільм, який задовольняє обидві умови одночасно. Еквівалентний SQL потребував би JOIN або EXISTS підзапиту.

**Результат (6 спільних фільмів):** Awakenings (5,4), Dead Poets Society (4,5), Driving Miss Daisy (4,5), One Flew Over the Cuckoo's Nest (5,5), Saving Private Ryan (5,4), To Kill a Mockingbird (4,4).

![Q3 Shared Movies](screenshots/18_q3_result.png)

### Q4 — Жанри зі стабільно високими оцінками

```cypher
MATCH (g:Genre)<-[:HAS_GENRE]-(m:Movie)<-[r:RATED]-()
WITH g.name AS genre, avg(r.rating) AS avgRating,
     count(r) AS totalRatings, count(DISTINCT m) AS movieCount
WHERE totalRatings >= 1000
RETURN genre, round(avgRating * 100) / 100 AS avgRating, totalRatings, movieCount
ORDER BY avgRating DESC;
```
Пояснення: поріг 1 000 оцінок виключає мало представлені жанри, щоб порівняння було статистично коректним.

**Результат (топ-5 з 18 жанрів):** Film-Noir (4.07), Documentary (3.93), War (3.87), Drama (3.74), Animation (3.70).

![Q4 Genre Ratings](screenshots/19_q4_result.png)

### Q5 — Рекомендація (collaborative filtering) для користувача 1

```cypher
MATCH (u1:User {userId: 1})-[r1:RATED]->(m:Movie)<-[r2:RATED]-(u2:User)
WHERE r1.rating >= 4 AND r2.rating >= 4 AND u1 <> u2
WITH u1, u2, count(m) AS sharedMovies
WHERE sharedMovies >= 5
MATCH (u2)-[r3:RATED]->(rec:Movie)
WHERE r3.rating >= 4
  AND NOT EXISTS { MATCH (u1)-[:RATED]->(rec) }
RETURN rec.title AS recommendation, count(u2) AS recommendedBy,
       round(avg(r3.rating)*100)/100 AS avgScore
ORDER BY recommendedBy DESC LIMIT 10;
```
Пояснення: знаходимо "смакових близнюків" (≥5 спільних фільмів), потім рекомендуємо ненабачені фільми з їхніх оцінок. На Cypher 25 / AuraDB використовується `NOT EXISTS { MATCH ... }` замість `NOT (u1)-[:RATED]->(rec)` (патерн-предикати не допускають повторного використання зовнішніх змінних).

**Результат (топ-10):**

| # | Фільм | Рекомендовано | Avg★ |
|---|-------|--------------|------|
| 1 | Star Wars: Episode V (1980) | 381 | 4.62 |
| 2 | American Beauty (1999) | 369 | 4.69 |
| 3 | Silence of the Lambs (1991) | 345 | 4.57 |
| 4 | Raiders of the Lost Ark (1981) | 344 | 4.67 |
| 5 | Shawshank Redemption (1994) | 327 | 4.69 |
| 6 | Matrix, The (1999) | 321 | 4.66 |
| 7 | Star Wars: Episode VI (1983) | 315 | 4.50 |
| 8 | Braveheart (1995) | 298 | 4.56 |
| 9 | Terminator 2 (1991) | 292 | 4.46 |
| 10 | Shakespeare in Love (1998) | 284 | 4.51 |

![Q5 Collaborative Filter](screenshots/20_q5_result.png)

### Q6 — Найкоротший ланцюжок між user 1 і user 1000

> **Примітка:** User 6040 відсутній у завантаженій підмножині (200K оцінок покривають users 1–1228). Використано user 1000.

```cypher
MATCH path = shortestPath(
  (u1:User {userId: 1})-[:RATED*..4]-(u2:User {userId: 1000})
)
RETURN [n IN nodes(path) |
         CASE WHEN 'User' IN labels(n) THEN 'User ' + toString(n.userId)
              WHEN 'Movie' IN labels(n) THEN 'Movie: ' + n.title END
       ] AS pathNodes,
       length(path) AS pathLength;
```

**Результат:** pathLength = **2**, pathNodes = `["User 1", "Movie: Toy Story (1995)", "User 1000"]`

Обидва користувачі оцінили «Toy Story (1995)» — вони пов'язані через один спільний фільм.

![Q6 Shortest Path](screenshots/21_q6_result.png)

### Інтерпретація довжини шляху

Обхід альтернує: `User -[:RATED]-> Movie <-[:RATED]- User -[:RATED]-> Movie …`

Кожен хоп — одне traversal по ребру `:RATED`.

| Довжина | Значення |
|---------|----------|
| **2** | Два користувачі оцінили той самий фільм — вони безпосередньо пов'язані через один спільний фільм |
| **4** | Немає жодного спільного фільму; є проміжний користувач, який оцінив фільм A (з першим) і фільм B (з другим) — "друг друга через кіно" |
| **6** | Два проміжні користувачі утворюють ланцюжок — "друг друга друга" |

У нашому результаті User 1 та User 1000 мають довжину 2 (обидва оцінили «Toy Story»). Завдяки популярним фільмам (Toy Story, American Beauty, Star Wars), що утворюють "хаби", більшість пар у цьому датасеті з'єднані за 2–4 хопи.

---

## Частина 4 — Супервузли

Файл: `queries/part4_supernodes.cypher`

### Які вузли є супервузлами?

| Вузол | Тип | Ступінь |
|-------|-----|---------|
| American Beauty (movieId 2858) | Movie | ~3 428 вхідних RATED |
| Star Wars IV (movieId 260) | Movie | ~2 991 вхідних RATED |
| Star Wars V (movieId 1196) | Movie | ~2 990 вхідних RATED |
| User 4169 | User | ~2 314 вихідних RATED |
| Drama | Genre | ~1 603 HAS_GENRE |
| Comedy | Genre | ~1 200 HAS_GENRE |

### Чому вони сповільнюють запити?

Neo4j зберігає ребра у вигляді зв'язаних списків на кожному вузлі. Коли запит траверсує через супервузол, рушій повинен:
1. Завантажити весь список сусідів (3 428 елементів для American Beauty)
2. Застосувати предикати до кожного сусіда
3. Виконати join з іншим списком

При запиті `MATCH (A)-[:RATED]->(superMovie)<-[:RATED]-(B)` проміжний картезіанський добуток досягає 3 428 × (кількість сусідів B) рядків — навіть якщо після фільтрації залишається 10. Це O(d²) складність від ступеня d.

**Запит топ-10 movies за in-degree (найбільше оцінок):**

![Part 4 Supernodes](screenshots/24_part4_supernodes.png)

### Стратегії пом'якшення для цього датасету

1. **Кешування ступеня** — зберігаємо `ratingCount` як властивість Movie, потім фільтруємо `WHERE m.ratingCount < 1000` до traversal (query 4.6 у файлі)
2. **Виключення відомих супервузлів** — хардкодимо топ-N movieId у `NOT m.movieId IN [...]` (query 4.5)
3. **Матеріалізація схожості** — pre-compute `SIMILAR_USER` ребра між користувачами (Part 5), щоб пошук рекомендацій більше не йшов через фільм-супервузли взагалі
4. **Жанрові супервузли** — Drama і Comedy також є супервузлами. Для них рекомендується додати `movieCount` до Genre і виключати з "нішевих" жанрових запитів, або шардувати через проміжний вузол `GenreShard`

---

## Частина 5 — Алгоритми GDS

Файл: `queries/part5_gds.cypher`

### 5.1 PageRank на графі фільмів

PageRank призначає кожному вузлу оцінку на основі того, скільки інших "важливих" вузлів на нього посилаються.

У нашому графі два фільми пов'язані ребром `CO_RATED`, якщо ≥ 3 користувачів поставили обом 5★ (173 800 ребер). Тому **високий PageRank ≠ просто популярний фільм**. Це фільм-хаб, до якого веде смакова мережа: користувачі, які його люблять, також люблять безліч інших різних фільмів.

**Фактичні результати (топ-10):**

| # | Назва | Рік | PageRank |
|---|-------|-----|----------|
| 1 | Star Wars: Episode IV — A New Hope | 1977 | 13.55 |
| 2 | American Beauty | 1999 | 12.84 |
| 3 | Raiders of the Lost Ark | 1981 | 11.29 |
| 4 | The Matrix | 1999 | 10.37 |
| 5 | Star Wars: Episode V — The Empire Strikes Back | 1980 | 10.33 |
| 6 | Fargo | 1996 | 10.24 |
| 7 | Schindler's List | 1993 | 9.89 |
| 8 | The Godfather | 1972 | 9.86 |
| 9 | The Shawshank Redemption | 1994 | 9.45 |
| 10 | Saving Private Ryan | 1998 | 8.96 |

**Star Wars IV** (не American Beauty) має найвищий PageRank, хоча обидва мають ~3400 оцінок. Різниця в тому, що Star Wars IV co-rated з ширшим різноманіттям жанрів (Sci-Fi, Action, Adventure, Drama), тоді як American Beauty домінує в Drama/Romance. Широта жанрового охоплення = вищий хаб-score.

![Part 5 PageRank](screenshots/25_part5_pagerank.png)

### 5.2 Louvain — виявлення спільнот користувачів

**Фактичні результати:**
- Знайдено **5 066 спільнот**
- Modularity: **0.092** (низьке через 200K підмножину; з повним 1M датасетом очікується 0.3–0.5)
- Топ-4 спільноти за розміром: 337 / 253 / 197 / 191 користувачів

**Топ-3 жанри для великих спільнот:**

| Community | Розмір | Жанр 1 | Жанр 2 | Жанр 3 |
|-----------|--------|--------|--------|--------|
| 1134 | 337 | Action | Drama | Comedy |
| 1014 | 253 | Drama | Comedy | Romance |
| 677 | 197 | Comedy | Drama | Action |
| 1076 | 191 | Drama | Comedy | Thriller |

**Аналіз:** Спільноти 1134 (Action-орієнтована) і 1014 (Drama/Romance) дійсно мають різні смакові профілі — алгоритм відновив реальні групи. Modularity 0.09 вказує на слабку але статистично значущу кластеризацію, що для 200K-підмножини є очікуваним результатом. Малі спільноти розміром 1 (singleton) — це ізольовані користувачі, які не мають 5+ спільних фільмів з іншими в завантаженій підмножині.

![Part 5 Louvain Communities](screenshots/26_part5_louvain.png)

### 5.3 Dijkstra — найкоротший шлях між користувачами

> **Примітка про підмножину:** AuraDB free tier обмежує 400K зв'язків. Завантажено перші 200K оцінок, які покривають користувачів 1–1228. Для Dijkstra вибрано пари з цього діапазону.

**Фактичні результати:**

| Пара | Хопи | Шлях | Cost |
|------|------|------|------|
| user 1 → user 1000 | **2** | [1, 424, 1000] | 0.042 |
| user 1 → user 100 | **3** | [1, 424, 549, 100] | 0.081 |
| user 10 → user 800 | **2** | [10, 1120, 800] | 0.015 |
| user 1 → user 500 | **2** | [1, 1088, 500] | 0.051 |
| user 2 → user 500 | **3** | [2, 424, 1088, 500] | 0.047 |

**Висновок щодо "тісного світу":** Середня довжина шляху — **2–3 хопи**. Гіпотеза "шести рукостискань" не лише підтверджується, але й перевершується: навіть серед 1228 завантажених користувачів зв'язки надзвичайно короткі. User 424 є "хабом" — він/вона з'являється у 3 з 5 шляхів, підкреслюючи роль активних кіноглядачів як мостів між різними смаковими групами. На повному датасеті (6 040 користувачів) очікується аналогічно коротка середня відстань 2–4 хопи через ще більшу щільність зв'язків.

![Part 5 Dijkstra / Shortest Path](screenshots/21_q6_result.png)

> **AuraDB-специфіка для GDS:** На AuraDB `gds.graph.project` вимагає `{memory: '2GB'}` у конфігурації (мінімум), `relationshipProperties` — це список, а не рядок, і `gds.util.asNode` не доступний — замість нього використовується `nodes(path)` для отримання властивостей вузлів.

---

## Частина 6 — Аналіз

### 1. Граф vs SQL

**Запити, складні або неможливі в SQL:**

**Q5 (Collaborative filtering)** — в SQL це мінімум 3-рівневий self-join:
```sql
SELECT rec.title, COUNT(DISTINCT p.user_id) AS supporters
FROM ratings r1
JOIN ratings r2 ON r1.movie_id = r2.movie_id AND r1.rating >= 4 AND r2.rating >= 4
JOIN ratings rec_r ON rec_r.user_id = r2.user_id AND rec_r.rating >= 4
JOIN movies rec ON rec.movie_id = rec_r.movie_id
LEFT JOIN ratings seen ON seen.user_id = r1.user_id AND seen.movie_id = rec_r.movie_id
WHERE r1.user_id = 1 AND r2.user_id <> 1
  AND seen.movie_id IS NULL  -- not yet seen
GROUP BY r1.user_id, (shared movies count) HAVING ... -- cannot easily filter by >= 10 shared
ORDER BY supporters DESC LIMIT 20;
```
SQL-запит виходить громіздким, не використовує traversal-оптимізацію і сканує мільйон рядків без індексного переходу по ребрах.

**Q6 (Shortest path)** — потребує `WITH RECURSIVE` з обмеженням глибини та захистом від циклів. Стандартний SQL не має вбудованого shortest-path алгоритму; навіть з рекурсивними CTE код стає на 50+ рядків і не оптимізований під BFS.

### 2. Де граф програє реляційній моделі

- **Прості агрегації по всіх рядках**: `SELECT AVG(rating) FROM ratings GROUP BY movie_id` у PostgreSQL з індексом на `movie_id` виконується в рази швидше, ніж траверсал 1M RATED ребер у Neo4j. Стовпчиковий RDBMS (Redshift, BigQuery) ще ефективніший
- **Звіти та BI**: SQL інтегрується з Tableau, Power BI, Metabase нативно; Neo4j вимагає окремого ETL
- **Bulk export**: `COPY TO` у PostgreSQL на порядок швидший за `apoc.export.csv` у Neo4j

### 3. Покращення схеми для конкретних запитів

**Q1 (Thriller movies avg rating > 4.0):**
Зберігати `avgRating` і `ratingCount` як властивості вузла Movie та оновлювати їх при кожній новій оцінці (або батчем по cron). Тоді запит стає:
```cypher
MATCH (m:Movie)-[:HAS_GENRE]->(g:Genre {name: 'Thriller'})
WHERE m.avgRating > 4.0 AND m.ratingCount >= 10
RETURN m.title, m.avgRating, m.ratingCount ORDER BY m.avgRating DESC;
```
Прибираємо сканування 1M RATED ребер — складність з O(E) до O(movie_count_in_genre).

**Q5 (Collaborative filtering):**
Матеріалізувати `SIMILAR_USER` ребра як постійні (не тимчасові), оновлюючи їх щоночі. Тоді Step 1 зникає з runtime запиту — рекомендація стає двофазним traversal по вже збережених ребрах, а не дорогою re-computation.

**Q6 (Shortest path):**
Якщо потрібні часті запити shortest-path між довільними парами — зберігати `SIMILAR_USER` постійно і використовувати `gds.shortestPath.dijkstra` на постійній проєкції GDS замість `shortestPath([:RATED*])` по мільйону ребер.

---

## Структура репозиторію

```
.
├── docker-compose.yml          # локальний Neo4j (варіант A)
├── convert.py                  # конвертація .dat → .csv
├── import/
│   ├── movies.csv              # 3 883 рядки
│   ├── users.csv               # 6 040 рядки
│   └── ratings.csv             # 1 000 209 рядки
├── queries/
│   ├── part2_load.cypher       # індекси + завантаження даних
│   ├── part3.cypher            # 6 запитів
│   ├── part4_supernodes.cypher # виявлення та аналіз супервузлів
│   └── part5_gds.cypher        # PageRank, Louvain, Dijkstra
└── README.md
```

> Датасет `ml-1m/` не включено до репозиторію (`.gitignore`).
> Завантажити: https://grouplens.org/datasets/movielens/1m/
