import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database.connection import close_pool
from routes import login, movies, recommendation, signup
from services.vector_service import get_collection, get_model

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("notflix")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the embedding model once at startup so the first search request is not slow
    if os.getenv("PRELOAD_MODEL", "true").lower() == "true":
        get_model()
        count = get_collection().count()
        if count == 0:
            logger.warning("Vector store is empty: run `python init_vectors.py` to enable search")
        else:
            logger.info("Vector store ready with %d movies", count)
    yield
    close_pool()


app = FastAPI(
    title="Notflix API",
    swagger_ui_parameters={"persistAuthorization": True},
    lifespan=lifespan,
)

# Comma-separated list, e.g. "http://localhost:8501,https://notflix.streamlit.app"
_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    # Auth uses a Bearer header, not cookies. Wildcard origins with credentials are invalid anyway.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(signup.router)
app.include_router(login.router)
app.include_router(movies.router)
app.include_router(recommendation.router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
