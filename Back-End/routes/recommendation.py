from typing import Literal

from fastapi import APIRouter, Depends, Query

from services.dependencies import get_current_user
from services.recommender_service import add_feedback, get_liked_movies, get_rated_movies, get_recommendation

SortOrder = Literal["rating_desc", "rating_asc", "title_asc", "title_desc"]

router = APIRouter(tags=["recommendation"])


@router.post("/feedback")
def feedback(
    movieid: int,
    rating: int = Query(..., ge=1, le=5),
    current_user: dict = Depends(get_current_user),
):
    """Rate a movie from 1 to 5. Ratings of 4 or 5 count as liked."""
    return add_feedback(current_user["userid"], movieid, rating)


@router.get("/recommend")
def recommend(
    limit: int = Query(10, ge=1, le=50),
    strategy: Literal["hybrid", "collaborative", "content", "genre"] = Query(
        "hybrid",
        description="hybrid = collaborative + content-based (default), "
        "collaborative = similar users, content = similar to what you liked, "
        "genre = your preferred genres",
    ),
    current_user: dict = Depends(get_current_user),
):
    return get_recommendation(current_user["userid"], limit, strategy=strategy)


@router.get("/liked-movies")
def liked_movies(
    limit: int = Query(50, ge=1, le=500),
    sort: SortOrder = "rating_desc",
    current_user: dict = Depends(get_current_user),
):
    """Movies the user rated 4 or 5."""
    return {"movies": get_liked_movies(current_user["userid"], limit, sort=sort)}


@router.get("/rated-movies")
def rated_movies(
    limit: int = Query(200, ge=1, le=500),
    sort: SortOrder = "rating_desc",
    current_user: dict = Depends(get_current_user),
):
    """Every movie the user rated, with their rating."""
    return {"movies": get_rated_movies(current_user["userid"], limit, sort=sort)}
