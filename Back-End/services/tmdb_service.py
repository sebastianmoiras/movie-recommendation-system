"""
TMDB (The Movie Database) client and importer.

Movies from TMDB are stored in our own tables (keyed by movies.tmdb_id) and embedded
into Chroma, so the recommenders keep working on stable local ids.
Needs TMDB_API_KEY: a v3 API key or a v4 "API Read Access Token" (starts with "eyJ").
"""
import logging
import os
import re
import time
from datetime import date
from functools import lru_cache

import requests
from psycopg2.extras import execute_values

from database.connection import get_connection

logger = logging.getLogger(__name__)

API_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = os.getenv("TMDB_IMAGE_BASE", "https://image.tmdb.org/t/p/w500")
LANGUAGE = os.getenv("TMDB_LANGUAGE", "en-US")
TIMEOUT = 10
MAX_RETRIES = 3

LISTS = {
    "popular": "/movie/popular",
    "now_playing": "/movie/now_playing",
    "top_rated": "/movie/top_rated",
    "upcoming": "/movie/upcoming",
    "trending": "/trending/movie/week",
}

ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."


class TMDBError(Exception):
    pass


def _api_key() -> str:
    return os.getenv("TMDB_API_KEY", "").strip()


def is_enabled() -> bool:
    return bool(_api_key())


@lru_cache(maxsize=1)
def _session() -> requests.Session:
    session = requests.Session()
    session.headers["Accept"] = "application/json"
    return session


def _get(path: str, **params):
    key = _api_key()
    if not key:
        raise TMDBError("TMDB_API_KEY is not set")

    headers = {}
    if key.startswith("eyJ"):  # v4 read access token
        headers["Authorization"] = f"Bearer {key}"
    else:  # v3 API key
        params["api_key"] = key
    params.setdefault("language", LANGUAGE)

    for attempt in range(MAX_RETRIES):
        try:
            res = _session().get(f"{API_BASE}{path}", params=params, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as e:
            # Not str(e): it can contain the full URL, including the api_key
            raise TMDBError(f"TMDB request {path} failed ({type(e).__name__})") from None

        if res.status_code == 429 and attempt < MAX_RETRIES - 1:
            time.sleep(float(res.headers.get("Retry-After", 1)))
            continue
        if res.status_code == 401:
            raise TMDBError("TMDB rejected the API key (401): check TMDB_API_KEY")
        if not res.ok:
            raise TMDBError(f"TMDB request {path} returned status {res.status_code}")
        return res.json()

    raise TMDBError(f"TMDB request {path} kept hitting the rate limit")


@lru_cache(maxsize=1)
def genre_names() -> dict:
    """TMDB genre id -> name (the names match the genres imported from data.csv)."""
    return {g["id"]: g["name"] for g in _get("/genre/movie/list")["genres"]}


def _parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _to_movie(item: dict):
    """A TMDB movie result as a row for our tables, or None if it should be skipped."""
    title = (item.get("title") or "").strip()
    if item.get("adult") or not title or not item.get("id"):
        return None
    names = genre_names()
    poster = item.get("poster_path")
    return {
        "tmdb_id": int(item["id"]),
        "title": title,
        "release_date": _parse_date(item.get("release_date")),
        "overview": (item.get("overview") or "").strip() or None,
        "original_language": item.get("original_language") or None,
        "poster_url": f"{IMAGE_BASE}{poster}" if poster else None,
        "vote_average": item.get("vote_average"),
        "popularity": item.get("popularity"),
        "genres": [names[g] for g in item.get("genre_ids") or [] if g in names],
    }


def fetch_list(name: str, pages: int = 1):
    """Movies from one TMDB list (popular, now_playing, top_rated, upcoming, trending)."""
    path = LISTS[name]
    movies = []
    for page in range(1, pages + 1):
        data = _get(path, page=page)
        movies += [m for m in map(_to_movie, data.get("results", [])) if m]
        if page >= data.get("total_pages", 1):
            break
    return movies


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def search_titles(query: str, limit: int = 5):
    """TMDB title search, keeping only results whose title really matches the query."""
    q = _normalize(query)
    if not q:
        return []
    data = _get("/search/movie", query=query, include_adult="false")
    out = []
    for movie in filter(None, map(_to_movie, data.get("results", []))):
        t = _normalize(movie["title"])
        if movie["overview"] and (q in t or t in q):
            out.append(movie)
        if len(out) >= limit:
            break
    return out


def import_movies(movies, embed: bool = True):
    """
    Insert or update TMDB movies in our tables and return {tmdb_id: movieid}.

    Movies that came from data.csv (no tmdb_id yet) are matched by title + release
    date and updated in place, so they are not duplicated and keep their feedback.
    """
    unique = {}
    for m in movies:
        unique.setdefault(m["tmdb_id"], m)
    movies = list(unique.values())
    if not movies:
        return {}

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT tmdb_id, movieid FROM movies WHERE tmdb_id = ANY(%s)",
            ([m["tmdb_id"] for m in movies],),
        )
        by_tmdb = dict(cur.fetchall())

        pending = [m for m in movies if m["tmdb_id"] not in by_tmdb and m["release_date"]]
        if pending:
            cur.execute(
                "SELECT movieid, lower(title), release_date FROM movies "
                "WHERE tmdb_id IS NULL AND lower(title) = ANY(%s)",
                ([m["title"].lower() for m in pending],),
            )
            by_key = {}
            for movieid, title, released in cur.fetchall():
                by_key.setdefault((title, released), movieid)
            for m in pending:
                movieid = by_key.pop((m["title"].lower(), m["release_date"]), None)
                if movieid:
                    by_tmdb[m["tmdb_id"]] = movieid

        def values(m):
            return (m["tmdb_id"], m["title"], m["release_date"], m["overview"],
                    m["original_language"], m["poster_url"], m["vote_average"], m["popularity"])

        updates = [(by_tmdb[m["tmdb_id"]], *values(m)) for m in movies if m["tmdb_id"] in by_tmdb]
        if updates:
            execute_values(
                cur,
                """
                UPDATE movies AS m SET
                    tmdb_id = v.tmdb_id,
                    title = v.title,
                    release_date = COALESCE(v.release_date, m.release_date),
                    overview = COALESCE(v.overview, m.overview),
                    original_language = COALESCE(v.original_language, m.original_language),
                    poster_url = COALESCE(v.poster_url, m.poster_url),
                    vote_average = v.vote_average,
                    popularity = v.popularity
                FROM (VALUES %s) AS v(movieid, tmdb_id, title, release_date, overview,
                                      original_language, poster_url, vote_average, popularity)
                WHERE m.movieid = v.movieid
                """,
                updates,
                template="(%s::int, %s::int, %s::text, %s::date, %s::text, %s::text, %s::text, %s::real, %s::real)",
            )

        inserts = [values(m) for m in movies if m["tmdb_id"] not in by_tmdb]
        if inserts:
            rows = execute_values(
                cur,
                "INSERT INTO movies (tmdb_id, title, release_date, overview, original_language, "
                "poster_url, vote_average, popularity) VALUES %s "
                "ON CONFLICT (tmdb_id) DO NOTHING RETURNING tmdb_id, movieid",
                inserts,
                fetch=True,
            )
            by_tmdb.update(dict(rows))
            missing = [v[0] for v in inserts if v[0] not in by_tmdb]
            if missing:  # inserted at the same moment by another request
                cur.execute("SELECT tmdb_id, movieid FROM movies WHERE tmdb_id = ANY(%s)", (missing,))
                by_tmdb.update(dict(cur.fetchall()))

        # Genres: make sure every name exists, then replace each movie's genre links
        names = sorted({g for m in movies for g in m["genres"]})
        genre_ids = {}
        if names:
            rows = execute_values(
                cur,
                "INSERT INTO genres (name) VALUES %s ON CONFLICT (name) "
                "DO UPDATE SET name = EXCLUDED.name RETURNING name, genreid",
                [(n,) for n in names],
                fetch=True,
            )
            genre_ids = dict(rows)

        movieids = [by_tmdb[m["tmdb_id"]] for m in movies if m["tmdb_id"] in by_tmdb]
        with_genres = [m for m in movies if m["genres"] and m["tmdb_id"] in by_tmdb]
        if with_genres:
            cur.execute(
                "DELETE FROM movie_genres WHERE movieid = ANY(%s)",
                ([by_tmdb[m["tmdb_id"]] for m in with_genres],),
            )
            execute_values(
                cur,
                "INSERT INTO movie_genres (movieid, genreid) VALUES %s ON CONFLICT DO NOTHING",
                [(by_tmdb[m["tmdb_id"]], genre_ids[g]) for m in with_genres for g in m["genres"]],
            )

    if embed and movieids:
        # Imported here: vector_service loads chromadb, which the sync script may not need
        from services.vector_service import build_embeddings

        build_embeddings(movieids)

    logger.info("TMDB import: %d updated, %d new", len(updates), len(movieids) - len(updates))
    return {t: by_tmdb[t] for t in unique if t in by_tmdb}


def search_and_import(query: str, limit: int = 5):
    """Find movies on TMDB by title, store them locally, and return them as cards."""
    movies = search_titles(query, limit)
    ids = import_movies(movies)
    return [
        {"movieid": ids[m["tmdb_id"]], "title": m["title"], "poster_url": m["poster_url"]}
        for m in movies
        if m["tmdb_id"] in ids
    ]
