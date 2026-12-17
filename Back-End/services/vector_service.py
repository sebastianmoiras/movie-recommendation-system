import logging
import os
from functools import lru_cache

import chromadb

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


def build_embeddings():
    """(Re)build the vector store from the movies table. Safe to run again."""
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT m.movieid,
                   m.title,
                   COALESCE(m.overview, '') AS overview,
                   COALESCE(STRING_AGG(g.name, ', ' ORDER BY g.name), '') AS genres,
                   COALESCE(m.poster_url, '') AS poster_url
            FROM movies m
            LEFT JOIN movie_genres mg ON m.movieid = mg.movieid
            LEFT JOIN genres g ON mg.genreid = g.genreid
            GROUP BY m.movieid, m.title, m.overview, m.poster_url
            """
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
