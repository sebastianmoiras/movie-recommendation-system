import bcrypt
from psycopg2 import errors

from database.connection import get_connection
from services.jwt_service import create_token

# dipake kalo email ga ada, biar waktu login sama aja (ga bisa ditebak dari timing)
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode("utf-8")


def signup_user(name, email, password, age, nationality, gender, preferred_genres):
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    try:
        with get_connection() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT 1 FROM users WHERE email = %s", (email,))
            if cursor.fetchone():
                return {"success": False, "message": "Email already existed"}

            cursor.execute("SELECT genreid FROM genres WHERE genreid = ANY(%s)", (preferred_genres,))
            valid_genres = {r[0] for r in cursor.fetchall()}
            invalid = [g for g in preferred_genres if g not in valid_genres]
            if invalid:
                return {"success": False, "message": f"Unknown genre id(s): {invalid}"}

            cursor.execute(
                """
                INSERT INTO users (name, email, password_hash, age, nationality, gender)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING userid
                """,
                (name, email, password_hash, age, nationality, gender),
            )
            userid = cursor.fetchone()[0]

            cursor.executemany(
                "INSERT INTO user_genres (userid, genreid) VALUES (%s, %s)",
                [(userid, gid) for gid in preferred_genres],
            )
    except errors.UniqueViolation:
        # 2 signup barengan pake email yang sama
        return {"success": False, "message": "Email already existed"}

    return {"success": True, "message": "User created!"}


def login_user(email: str, password: str):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT userid, name, password_hash FROM users WHERE email = %s", (email,)
        )
        row = cursor.fetchone()

    password_hash = row[2] if row else _DUMMY_HASH
    password_ok = bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))

    # pesan sama biar ga ketauan email mana yang terdaftar
    if not row or not password_ok:
        return {"success": False, "message": "Invalid email or password"}

    userid, name, _ = row
    token = create_token(userid, name)
    return {"success": True, "token": token, "userid": userid, "name": name}
