import logging
import os
from functools import lru_cache

import numpy as np
from psycopg2.extras import execute_values

from database.connection import get_connection

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
# harus sama kayak vector(512) di schema.sql
EMBEDDING_DIMENSIONS = int(os.getenv("EMBEDDING_DIMENSIONS", "512"))
BATCH_SIZE = 500  # per request ke openai


@lru_cache(maxsize=1)
def _client():
    from openai import OpenAI

    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAI(timeout=30, max_retries=2)


def _encode(texts):
    out = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = [t.replace("\n", " ")[:8000] or " " for t in texts[start : start + BATCH_SIZE]]
        resp = _client().embeddings.create(
            model=EMBEDDING_MODEL, input=batch, dimensions=EMBEDDING_DIMENSIONS
        )
        out.extend(item.embedding for item in sorted(resp.data, key=lambda d: d.index))
    return out


def _to_pgvector(vector) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in vector) + "]"


def count_embeddings() -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM movie_embeddings")
        return cur.fetchone()[0]


def build_embeddings(movieids=None, only_missing: bool = False):
    conditions, params = [], []
    if movieids is not None:
        conditions.append("m.movieid = ANY(%s)")
        params.append(list(movieids))
    if only_missing:
        conditions.append("NOT EXISTS (SELECT 1 FROM movie_embeddings e WHERE e.movieid = m.movieid)")
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT m.movieid,
                   m.title,
                   COALESCE(m.overview, '') AS overview,
                   COALESCE(STRING_AGG(g.name, ', ' ORDER BY g.name), '') AS genres
            FROM movies m
            LEFT JOIN movie_genres mg ON m.movieid = mg.movieid
            LEFT JOIN genres g ON mg.genreid = g.genreid
            {where}
            GROUP BY m.movieid, m.title, m.overview
            ORDER BY m.movieid
            """,
            params or None,
        )
        rows = cur.fetchall()

    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        vectors = _encode([f"{title}. {genres}. {overview}" for _, title, overview, genres in batch])
        with get_connection() as conn, conn.cursor() as cur:
            execute_values(
                cur,
                "INSERT INTO movie_embeddings (movieid, embedding) VALUES %s "
                "ON CONFLICT (movieid) DO UPDATE SET embedding = EXCLUDED.embedding, embedded_at = now()",
                [(row[0], _to_pgvector(vec)) for row, vec in zip(batch, vectors)],
                template="(%s, %s::vector)",
            )
        logger.info("Embedded %d/%d movies", min(start + BATCH_SIZE, len(rows)), len(rows))

    return len(rows)


def get_embeddings(movieids):
    if not movieids:
        return {}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT movieid, embedding::real[] FROM movie_embeddings WHERE movieid = ANY(%s)",
            ([int(m) for m in movieids],),
        )
        return {movieid: np.asarray(vec, dtype=float) for movieid, vec in cur.fetchall()}


def nearest_movies(vector, n_results: int = 10, exclude=()):
    exclude = sorted({int(m) for m in exclude})
    # lebihin dikit buat judul dobel
    limit = n_results * 2 + 10
    query_vec = _to_pgvector(vector)

    with get_connection() as conn, conn.cursor() as cur:
        # hnsw defaultnya cuma balikin 40 row
        cur.execute(f"SET LOCAL hnsw.ef_search = {max(40, min(limit, 1000))}")
        cur.execute(
            """
            SELECT e.movieid, m.title, m.poster_url, 1 - (e.embedding <=> %s::vector) AS similarity
            FROM movie_embeddings e
            JOIN movies m ON m.movieid = e.movieid
            WHERE e.movieid <> ALL(%s)
            ORDER BY e.embedding <=> %s::vector
            LIMIT %s
            """,
            (query_vec, exclude, query_vec, limit),
        )
        rows = cur.fetchall()
        excluded_titles = set()
        if exclude:
            cur.execute("SELECT title FROM movies WHERE movieid = ANY(%s)", (exclude,))
            excluded_titles = {r[0] for r in cur.fetchall()}

    if not rows:
        logger.warning("No movie embeddings found. Run `python init_vectors.py` first.")

    seen = set(excluded_titles)
    out = []
    for movieid, title, poster_url, similarity in rows:
        if title in seen:
            continue
        seen.add(title)
        out.append((movieid, title, poster_url or None, float(similarity)))
        if len(out) >= n_results:
            break
    return out


def similar_movies(movieid: int, n_results: int = 10):
    vector = get_embeddings([movieid]).get(int(movieid))
    if vector is None:
        return []
    return [
        {"movieid": m, "title": t, "poster_url": p}
        for m, t, p, _ in nearest_movies(vector, n_results, exclude=[movieid])
    ]


def search_by_embedding(query: str, n_results: int = 10):
    vector = _encode([query])[0]
    return [
        {"movieid": m, "title": t, "poster_url": p}
        for m, t, p, _ in nearest_movies(vector, n_results)
    ]
