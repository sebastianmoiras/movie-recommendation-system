from fastapi import APIRouter, HTTPException, Query

from services.movie_service import get_genres, get_movie_detail, get_random_movies
from services.vector_service import search_by_embedding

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
    return search_by_embedding(query, n_results=limit)


@router.get("/genres")
def genres():
    return get_genres()


@router.get("/movies/{movieid}")
def movie_detail(movieid: int):
    movie = get_movie_detail(movieid)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found")
    return movie
