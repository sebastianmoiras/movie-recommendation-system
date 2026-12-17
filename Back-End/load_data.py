"""
Create the database tables and fill movies / genres / movie_genres from data.csv.

Usage (from the Back-End folder, with DATABASE_URL set in .env):
    python load_data.py                 # uses ../data.csv
    python load_data.py path/to/data.csv
    python load_data.py --reset         # wipe movies + genres (and their feedback) first

User tables (users, user_genres, feedback) are created empty; they fill up as people sign up.
"""
import argparse
import csv
import io
import sys
from datetime import date
from pathlib import Path

from psycopg2.extras import execute_values

from database.connection import close_pool, get_connection

HERE = Path(__file__).resolve().parent
SCHEMA_FILE = HERE / "database" / "schema.sql"
DEFAULT_CSV = HERE.parent / "data.csv"


def _decode(raw: bytes) -> str:
    # The file mixes encodings: decode each line on its own, UTF-8 first.
    lines = []
    for line in raw.splitlines():
        for enc in ("utf-8", "cp1252", "latin-1"):
            try:
                lines.append(line.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    return "\n".join(lines)


def _parse_date(value: str):
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def read_movies(csv_path: Path):
    text = _decode(csv_path.read_bytes())
    # QUOTE_NONE: fields are separated by "|" and are never quoted, but some
    # titles start with a double quote, which would otherwise swallow the line.
    reader = csv.DictReader(io.StringIO(text), delimiter="|", quoting=csv.QUOTE_NONE)

    movies, skipped = [], 0
    for row in reader:
        title = (row.get("Title") or "").strip()
        if not title or None in row:  # missing title or too many columns
            skipped += 1
            continue
        genres = [g.strip() for g in (row.get("Genre") or "").split(",") if g.strip()]
        movies.append(
            {
                "title": title,
                "release_date": _parse_date(row.get("Release_Date") or ""),
                "overview": (row.get("Overview") or "").strip() or None,
                "original_language": (row.get("Original_Language") or "").strip() or None,
                "poster_url": (row.get("Poster_Url") or "").strip() or None,
                "genres": list(dict.fromkeys(genres)),  # drop duplicates, keep order
            }
        )
    return movies, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="?", default=str(DEFAULT_CSV))
    parser.add_argument("--reset", action="store_true", help="delete existing movies and genres first")
    args = parser.parse_args()

    movies, skipped = read_movies(Path(args.csv))
    print(f"Read {len(movies)} movies from {args.csv} ({skipped} bad rows skipped)")

    try:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
            print("Tables ready")

            if args.reset:
                cursor.execute("TRUNCATE movies, genres RESTART IDENTITY CASCADE")
                print("Old movies and genres removed")

            cursor.execute("SELECT COUNT(*) FROM movies")
            existing = cursor.fetchone()[0]
            if existing:
                print(f"movies already has {existing} rows, nothing imported. Use --reset to reload.")
                return

            genre_names = sorted({g for m in movies for g in m["genres"]})
            rows = execute_values(
                cursor,
                "INSERT INTO genres (name) VALUES %s "
                "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING genreid, name",
                [(g,) for g in genre_names],
                fetch=True,
            )
            genre_ids = {name: gid for gid, name in rows}

            movie_ids = execute_values(
                cursor,
                "INSERT INTO movies (title, release_date, overview, original_language, poster_url) "
                "VALUES %s RETURNING movieid",
                [
                    (m["title"], m["release_date"], m["overview"], m["original_language"], m["poster_url"])
                    for m in movies
                ],
                page_size=1000,
                fetch=True,
            )

            links = [
                (movieid, genre_ids[g])
                for (movieid,), m in zip(movie_ids, movies)
                for g in m["genres"]
            ]
            execute_values(
                cursor,
                "INSERT INTO movie_genres (movieid, genreid) VALUES %s ON CONFLICT DO NOTHING",
                links,
                page_size=2000,
            )

        print(f"Imported {len(movie_ids)} movies, {len(genre_ids)} genres, {len(links)} movie-genre links")
        print("Next: python init_vectors.py")
    finally:
        close_pool()


if __name__ == "__main__":
    sys.exit(main())
