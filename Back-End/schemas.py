from typing import List, Literal

from pydantic import BaseModel, Field, field_validator

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _check_bcrypt_length(password: str) -> str:
    # bcrypt only uses the first 72 bytes (newer versions raise an error instead)
    if len(password.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes")
    return password


class LoginRequest(BaseModel):
    email: str = Field(..., pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(..., min_length=1)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    _pw = field_validator("password")(_check_bcrypt_length)


class SignupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., pattern=EMAIL_PATTERN, max_length=254)
    password: str = Field(..., min_length=8)
    age: int = Field(..., ge=1, le=120)
    nationality: str = Field(..., min_length=1, max_length=100)
    gender: Literal["male", "female"]
    preferred_genres: List[int] = Field(..., min_length=3)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name must not be empty")
        return v

    @field_validator("nationality")
    @classmethod
    def normalize_nationality(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("Nationality must not be empty")
        return v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not any(c.isupper() for c in v) or not any(c.isdigit() for c in v):
            raise ValueError("Password must contain an uppercase letter and a number")
        return _check_bcrypt_length(v)

    @field_validator("preferred_genres")
    @classmethod
    def unique_genres(cls, v: List[int]) -> List[int]:
        v = list(dict.fromkeys(v))  # dedupe, keep order
        if len(v) < 3:
            raise ValueError("Pick at least 3 different genres")
        return v
