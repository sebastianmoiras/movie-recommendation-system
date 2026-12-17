import logging
import os
from functools import lru_cache

import chromadb
import numpy as np

from database.connection import get_connection

logger = logging.getLogger(__name__)

MODEL_NAME = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
CHROMA_PATH = os.getenv("CHROMA_PATH", "./.chroma_db")
COLLECTION_NAME = "movies"
BATCH_SIZE = 256


@lru_cache(maxsize=1)
def get_model():
    # Imported here so that importing this module stays fast (torch is heavy)
    from sentence_transformers import SentenceTransformer

    logger.info("Loading embedding model %s", MODEL_NAME)
    return SentenceTransformer(MODEL_NAME)


@lru_cache(maxsize=1)
def get_collection():
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    # Cosine distance fits sentence embeddings (only applies when the collection is first created)
    return client.get_or_create_collection(
        name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"}
    )


def _encode(texts):
    return get_model().encode(
        texts, batch_size=64, normalize_embeddings=True, show_progress_bar=False
    ).tolist()


def build_embeddings(movieids=None):
    """
    (Re)build the vector store from the movies table. Safe to run again.

    With movieids, only those movies are (re)embedded, e.g. after a TMDB sync.
    """
    where = "WHERE m.movieid = ANY(%s)" if movieids is not None else ""
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT m.movieid,
                   m.title,
                   COALESCE(m.overview, '') AS overview,
                   COALESCE(STRING_AGG(g.name, ', ' ORDER BY g.name), '') AS genres,
                   COALESCE(m.poster_url, '') AS poster_url
            FROM movies m
            LEFT JOIN movie_genres mg ON m.movieid = mg.movieid
            LEFT JOIN genres g ON mg.genreid = g.genreid
            {where}
            GROUP BY m.movieid, m.title, m.overview, m.poster_url
            """,
            (list(movieids),) if movieids is not None else None,
        )
        rows = cursor.fetchall()

    collection = get_collection()
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        ids, documents, metadatas = [], [], []
        for movieid, title, overview, genres, poster_url in batch:
            ids.append(str(movieid))
            documents.append(f"{title}. {genres}. {overview}")
            metadatas.append({"title": title or "", "poster_url": poster_url})

        collection.upsert(
            ids=ids, embeddings=_encode(documents), documents=documents, metadatas=metadatas
        )
        logger.info("Embedded %d/%d movies", min(start + BATCH_SIZE, len(rows)), len(rows))

    return len(rows)


def get_embeddings(movieids):
    """Stored embeddings for the given movies, as {movieid: np.ndarray} (missing ids are skipped)."""
    if not movieids:
        return {}
    got = get_collection().get(ids=[str(m) for m in movieids], include=["embeddings"])
    return {int(i): np.asarray(e, dtype=float) for i, e in zip(got["ids"], got["embeddings"])}


def nearest_movies(vector, n_results: int = 10, exclude=()):
    """
    Movies closest to a vector, as [(movieid, title, poster_url, similarity)], best first.

    Movies in exclude, and duplicate titles (also of excluded movies), are skipped.
    """
    collection = get_collection()
    total = collection.count()
    if total == 0:
        logger.warning("Vector store is empty. Run `python init_vectors.py` first.")
        return []

    exclude = {int(m) for m in exclude}
    results = collection.query(
        query_embeddings=[np.asarray(vector, dtype=float).tolist()],
        # Extra room for excluded movies and duplicate titles
        n_results=min(n_results * 2 + len(exclude), total),
        include=["metadatas", "distances"],
    )

    excluded_titles = set()
    if exclude:
        got = collection.get(ids=[str(m) for m in exclude], include=["metadatas"])
        excluded_titles = {(md or {}).get("title", "") for md in got["metadatas"]}

    seen = set(excluded_titles)
    out = []
    for movieid, md, dist in zip(
        results["ids"][0], results["metadatas"][0], results["distances"][0]
    ):
        movieid = int(movieid)
        title = (md or {}).get("title", "")
        if movieid in exclude or title in seen:
            continue
        seen.add(title)
        # Cosine distance -> similarity
        out.append((movieid, title, (md or {}).get("poster_url") or None, 1.0 - float(dist)))
        if len(out) >= n_results:
            break
    return out


def similar_movies(movieid: int, n_results: int = 10):
    """Movies whose title, genres and overview are closest to one movie."""
    vector = get_embeddings([movieid]).get(int(movieid))
    if vector is None:
        return []
    return [
        {"movieid": m, "title": t, "poster_url": p}
        for m, t, p, _ in nearest_movies(vector, n_results, exclude=[movieid])
    ]


def search_by_embedding(query: str, n_results: int = 10):
    collection = get_collection()
    total = collection.count()
    if total == 0:
        logger.warning("Vector store is empty. Run `python init_vectors.py` first.")
        return []

    # Ask for extra results because duplicate titles are removed below
    results = collection.query(
        query_embeddings=_encode([query]),
        n_results=min(n_results * 2, total),
        include=["metadatas"],
    )

    seen = set()
    unique = []
    for movieid, md in zip(results["ids"][0], results["metadatas"][0]):
        title = md.get("title", "")
        if title in seen:
            continue
        seen.add(title)
        unique.append(
            {"movieid": int(movieid), "title": title, "poster_url": md.get("poster_url") or None}
        )
        if len(unique) >= n_results:
            break

    return unique
