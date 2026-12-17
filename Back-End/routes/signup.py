from fastapi import APIRouter

from schemas import SignupRequest
from services.auth_service import signup_user

router = APIRouter(tags=["auth"])


@router.post("/signup")
def signup(body: SignupRequest):
    return signup_user(
        body.name,
        body.email,
        body.password,
        body.age,
        body.nationality,
        body.gender,
        body.preferred_genres,
    )
