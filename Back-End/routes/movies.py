import logging

from fastapi import APIRouter, HTTPException, Query

from services import tmdb_service

from services.movie_service import get_genres, get_movie_detail, get_random_movies
from services.vector_service import search_by_embedding, similar_movies

logger = logging.getLogger(__name__)
router = APIRouter(tags=["movies"])


@router.get("/movies")
def get_movies(limit: int = Query(10, ge=1, le=50)):
    """Random movies for the home page."""
    return get_random_movies(limit)


@router.get("/search")
def search_movies(
    query: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(10, ge=1, le=50),
):
    """
    Semantic search over title, genres and overview (embeddings).

    With TMDB_API_KEY set, movies whose title matches the query are also looked up on
    TMDB, stored locally (so they can be rated and recommended) and listed first.
    """
    results = search_by_embedding(query, n_results=limit)
    if not tmdb_service.is_enabled():
        return results

    try:
        live = tmdb_service.search_and_import(query, limit=min(limit, 5))
    except Exception as e:  # TMDB being down must not break search
        logger.warning("TMDB search failed: %s", e)
        return results

    seen_ids, seen_titles, merged = set(), set(), []
    for movie in live + results:
        title = (movie.get("title") or "").lower()
        if movie["movieid"] in seen_ids or title in seen_titles:
            continue
        seen_ids.add(movie["movieid"])
        seen_titles.add(title)
        merged.append(movie)
    return merged[:limit]


@router.get("/genres")
def genres():
    return get_genres()


@router.get("/movies/{movieid}")
def movie_detail(movieid: int):
    movie = get_movie_detail(movieid)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found")
    return movie


@router.get("/movies/{movieid}/similar")
def movie_similar(movieid: int, limit: int = Query(10, ge=1, le=50)):
    """Content-based: movies with the closest title, genres and overview embeddings."""
    return similar_movies(movieid, n_results=limit)
