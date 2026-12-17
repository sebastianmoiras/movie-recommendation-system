from fastapi import APIRouter

from schemas import LoginRequest
from services.auth_service import login_user

router = APIRouter(tags=["auth"])


@router.post("/login")
def login(body: LoginRequest):
    return login_user(body.email, body.password)
