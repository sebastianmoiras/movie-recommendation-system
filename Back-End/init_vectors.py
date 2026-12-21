"""
Embed film ke tabel movie_embeddings (pgvector).

    python init_vectors.py          # cuma film yang belum ada embedding
    python init_vectors.py --all    # embed ulang semua (misal abis ganti model)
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
