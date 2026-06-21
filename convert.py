#!/usr/bin/env python3
"""Convert MovieLens 1M .dat files (:: separator, latin-1) to UTF-8 CSV."""

import csv
import os

SRC = os.path.join(os.path.dirname(__file__), "ml-1m")
OUT = os.path.join(os.path.dirname(__file__), "import")
os.makedirs(OUT, exist_ok=True)

# movies.dat: MovieID::Title::Genres
with (
    open(os.path.join(SRC, "movies.dat"), encoding="latin-1") as fin,
    open(os.path.join(OUT, "movies.csv"), "w", newline="", encoding="utf-8") as fout,
):
    writer = csv.writer(fout)
    writer.writerow(["movieId", "title", "genres"])
    for line in fin:
        parts = line.rstrip("\n").split("::")
        writer.writerow(parts)

# users.dat: UserID::Gender::Age::Occupation::Zip
with (
    open(os.path.join(SRC, "users.dat"), encoding="latin-1") as fin,
    open(os.path.join(OUT, "users.csv"), "w", newline="", encoding="utf-8") as fout,
):
    writer = csv.writer(fout)
    writer.writerow(["userId", "gender", "age", "occupation"])
    for line in fin:
        parts = line.rstrip("\n").split("::")
        writer.writerow(parts[:4])  # skip zipcode

# ratings.dat: UserID::MovieID::Rating::Timestamp
with (
    open(os.path.join(SRC, "ratings.dat"), encoding="latin-1") as fin,
    open(os.path.join(OUT, "ratings.csv"), "w", newline="", encoding="utf-8") as fout,
):
    writer = csv.writer(fout)
    writer.writerow(["userId", "movieId", "rating", "timestamp"])
    for line in fin:
        parts = line.rstrip("\n").split("::")
        writer.writerow(parts)

print(f"Done. CSV files written to {OUT}/")
print(f"  movies.csv  — {sum(1 for _ in open(os.path.join(OUT, 'movies.csv'))) - 1} rows")
print(f"  users.csv   — {sum(1 for _ in open(os.path.join(OUT, 'users.csv'))) - 1} rows")
print(f"  ratings.csv — {sum(1 for _ in open(os.path.join(OUT, 'ratings.csv'))) - 1} rows")
