from database.connection import get_connection


def _to_card(row):
    return {"movieid": row[0], "title": row[1], "poster_url": row[2]}


def get_random_movies(limit: int = 10):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT movieid, title, poster_url FROM movies ORDER BY RANDOM() LIMIT %s",
            (limit,),
        )
        return [_to_card(r) for r in cursor.fetchall()]


def get_movie_detail(movieid: int):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT m.movieid, m.title, m.release_date, m.overview,
                   m.original_language, m.poster_url, m.vote_average, m.tmdb_id,
                   COALESCE(
                       ARRAY_AGG(g.name ORDER BY g.name) FILTER (WHERE g.name IS NOT NULL),
                       '{}'
                   ) AS genres
            FROM movies m
            LEFT JOIN movie_genres mg ON m.movieid = mg.movieid
            LEFT JOIN genres g ON mg.genreid = g.genreid
            WHERE m.movieid = %s
            GROUP BY m.movieid
            """,
            (movieid,),
        )
        row = cursor.fetchone()

    if not row:
        return None

    return {
        "movieid": row[0],
        "title": row[1],
        "release_date": row[2],
        "overview": row[3],
        "language": row[4],
        "poster_url": row[5],
        "vote_average": row[6],
        "tmdb_id": row[7],
        "genres": list(row[8]),
    }


def get_genres():
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT genreid, name FROM genres ORDER BY name")
        return [{"genreid": r[0], "name": r[1]} for r in cursor.fetchall()]
