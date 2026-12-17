"""
Pull fresh movies from TMDB into the database and the vector store.

Usage (from the Back-End folder, with DATABASE_URL and TMDB_API_KEY in .env):
    python sync_tmdb.py                                  # all lists, 5 pages (100 movies) each
    python sync_tmdb.py --lists trending now_playing --pages 2
    python sync_tmdb.py --no-embed                       # database only, embed later

New movies are inserted, known ones (also those from data.csv) are updated with the
latest overview, poster, rating and popularity. Run it daily, e.g. with cron or a
scheduled GitHub Action, to keep the catalogue current.
"""
import argparse
import logging
import sys
from pathlib import Path

from database.connection import close_pool, get_connection
from services import tmdb_service

SCHEMA_FILE = Path(__file__).resolve().parent / "database" / "schema.sql"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lists", nargs="+", choices=sorted(tmdb_service.LISTS), default=list(tmdb_service.LISTS))
    parser.add_argument("--pages", type=int, default=5, help="pages per list, 20 movies each (default 5)")
    parser.add_argument("--no-embed", action="store_true", help="skip updating the Chroma vector store")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if not tmdb_service.is_enabled():
        print("TMDB_API_KEY is not set in .env (free key: https://www.themoviedb.org/settings/api)")
        return 1

    try:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute(SCHEMA_FILE.read_text(encoding="utf-8"))  # adds the TMDB columns if missing

        movies = []
        for name in args.lists:
            batch = tmdb_service.fetch_list(name, pages=args.pages)
            print(f"{name}: {len(batch)} movies")
            movies += batch

        ids = tmdb_service.import_movies(movies, embed=not args.no_embed)
        print(f"Synced {len(ids)} unique movies from TMDB"
              + ("" if args.no_embed else " (database + vector store)"))
        print(tmdb_service.ATTRIBUTION)
        return 0
    except tmdb_service.TMDBError as e:
        print(f"TMDB error: {e}")
        return 1
    finally:
        close_pool()


if __name__ == "__main__":
    sys.exit(main())
