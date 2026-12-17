import logging

from services.vector_service import build_embeddings, get_collection

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    n = build_embeddings()
    print(f"Embeddings dibuat untuk {n} film dan disimpan ke Chroma")
    print("Total film di vector store:", get_collection().count())
