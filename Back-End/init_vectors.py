"""
Embed movies into the movie_embeddings table (pgvector) with OpenAI.

    python init_vectors.py          # only movies without an embedding yet
    python init_vectors.py --all    # re-embed every movie (e.g. after changing the model)
"""
import argparse
import logging

from database.connection import close_pool
from services.vector_service import build_embeddings, count_embeddings

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="re-embed every movie")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    n = build_embeddings(only_missing=not args.all)
    print(f"Embedded {n} movies; {count_embeddings()} movies have an embedding")
    close_pool()
