import numpy as np
import pandas as pd

from database.connection import get_connection

# Tuning knobs for user-based collaborative filtering
SIMILARITY_THRESHOLD = 0.5   # minimum (adjusted) similarity for a neighbour to count
TOP_K_NEIGHBORS = 20         # how many similar users are combined
MIN_PREDICTED_SCORE = 3.5    # only recommend movies neighbours actually liked (1-5 scale)
DEMOGRAPHIC_BONUS = 0.1      # added per matching gender / nationality / age (+-5 years)


# 1. Add / update feedback
def add_feedback(userid: int, movieid: int, rating: int, liked: bool):
    if rating < 1 or rating > 5:
        return {"success": False, "message": "Rating harus antara 1 sampai 5"}

    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT 1 FROM movies WHERE movieid = %s", (movieid,))
        if not cursor.fetchone():
            return {"success": False, "message": "Movie not found"}

        cursor.execute(
            """
            UPDATE feedback
            SET rating = %s, liked = %s
            WHERE userid = %s AND movieid = %s
            """,
            (rating, bool(liked), userid, movieid),
        )
        if cursor.rowcount == 0:
            cursor.execute(
                """
                INSERT INTO feedback (userid, movieid, rating, liked)
                VALUES (%s, %s, %s, %s)
                """,
                (userid, movieid, rating, bool(liked)),
            )

    return {"success": True, "message": "Feedback saved!"}


# 2. Combined score from rating + like (vectorised version of the old per-row function)
def compute_scores(df: pd.DataFrame) -> pd.Series:
    adjust = df["liked"].map({True: 1, False: -1}).fillna(0)
    return (df["rating"].astype(float) + adjust).clip(1, 5)


def _cards(rows):
    return [{"movieid": r[0], "title": r[1], "poster_url": r[2]} for r in rows]


# 3. User-based recommendation (+ demographic bonus)
def get_recommendation(userid: int, limit: int = 10, threshold: float = SIMILARITY_THRESHOLD):
    with get_connection() as conn, conn.cursor() as cursor:
        # Only load feedback from users who rated at least one movie in common with
        # this user: everyone else has cosine similarity 0 anyway.
        cursor.execute(
            """
            SELECT f.userid, f.movieid, f.rating, f.liked
            FROM feedback f
            WHERE f.userid IN (
                SELECT DISTINCT f2.userid
                FROM feedback f2
                JOIN feedback mine ON mine.movieid = f2.movieid AND mine.userid = %s
            )
            """,
            (userid,),
        )
        rows = cursor.fetchall()

        recommended_ids = []
        if rows:
            df = pd.DataFrame.from_records(rows, columns=["userid", "movieid", "rating", "liked"])
            recommended_ids = _collaborative_ids(cursor, df, userid, limit, threshold)

        if not recommended_ids:
            return _fallback_preferred_genres(cursor, userid, limit)

        cursor.execute(
            "SELECT movieid, title, poster_url FROM movies WHERE movieid = ANY(%s)",
            (recommended_ids,),
        )
        # Keep the ranking order from the recommender
        rank = {mid: i for i, mid in enumerate(recommended_ids)}
        movies = sorted(_cards(cursor.fetchall()), key=lambda m: rank.get(m["movieid"], len(rank)))

        # Fill up with preferred genres if CF found fewer movies than requested
        if len(movies) < limit:
            extra = _fallback_preferred_genres(
                cursor, userid, limit - len(movies), exclude=[m["movieid"] for m in movies]
            )
            if extra["movies"]:
                movies += extra["movies"]
                return {"method": f"user+demographic+{extra['method']}", "movies": movies}

    return {"method": "user+demographic", "movies": movies}


def _collaborative_ids(cursor, df, userid, limit, threshold):
    df["score"] = compute_scores(df)
    matrix = df.pivot_table(index="userid", columns="movieid", values="score", aggfunc="mean").fillna(0)

    if userid not in matrix.index or len(matrix.index) < 2:
        return []

    # Cosine similarity of the target user against everyone (one row, not the full N x N matrix)
    values = matrix.to_numpy(dtype=float)
    target = matrix.loc[userid].to_numpy(dtype=float)
    norms = np.linalg.norm(values, axis=1) * np.linalg.norm(target)
    sims = np.divide(values @ target, norms, out=np.zeros(len(values)), where=norms > 0)
    sim = pd.Series(sims, index=matrix.index).drop(userid)

    # Demographic bonus, vectorised
    cursor.execute(
        "SELECT userid, gender, age, nationality FROM users WHERE userid = ANY(%s)",
        (matrix.index.tolist(),),
    )
    meta = pd.DataFrame.from_records(
        cursor.fetchall(), columns=["userid", "gender", "age", "nationality"]
    ).set_index("userid")

    if userid in meta.index:
        me = meta.loc[userid]
        others = meta.reindex(sim.index)
        bonus = (
            (others["gender"] == me["gender"]).astype(float)
            + (others["nationality"] == me["nationality"]).astype(float)
            + ((others["age"] - me["age"]).abs() <= 5).astype(float)
        ) * DEMOGRAPHIC_BONUS
        # Bonus only for users who already share some taste
        sim = sim + bonus.where(sim > 0, 0)

    neighbours = sim[sim >= threshold].nlargest(TOP_K_NEIGHBORS)
    if neighbours.empty:
        return []

    # Predicted score = similarity-weighted average of neighbour scores,
    # only over movies the target user has not rated yet.
    seen = matrix.columns[matrix.loc[userid] > 0]
    neigh_scores = matrix.loc[neighbours.index].drop(columns=seen)
    rated_mask = (neigh_scores > 0).astype(float)

    weights = neighbours.to_numpy()[:, None]
    weighted_sum = (neigh_scores.to_numpy() * weights).sum(axis=0)
    weight_total = (rated_mask.to_numpy() * weights).sum(axis=0)
    support = rated_mask.sum(axis=0).to_numpy()

    predicted = pd.Series(
        np.divide(weighted_sum, weight_total, out=np.zeros_like(weighted_sum), where=weight_total > 0),
        index=neigh_scores.columns,
    )
    candidates = pd.DataFrame({"pred": predicted, "support": support})
    candidates = candidates[candidates["pred"] >= MIN_PREDICTED_SCORE]
    candidates = candidates.sort_values(["pred", "support"], ascending=False)

    return [int(m) for m in candidates.index[:limit]]


# 4. Fallback: preferred genres (excluding movies already rated)
def _fallback_preferred_genres(cursor, userid: int, limit: int = 10, exclude=None):
    exclude = list(exclude or [])

    cursor.execute("SELECT genreid FROM user_genres WHERE userid = %s", (userid,))
    genres = [row[0] for row in cursor.fetchall()]

    not_rated = """
        NOT EXISTS (SELECT 1 FROM feedback f WHERE f.userid = %s AND f.movieid = m.movieid)
        AND NOT (m.movieid = ANY(%s))
    """

    if genres:
        cursor.execute(
            f"""
            SELECT m.movieid, m.title, m.poster_url
            FROM movies m
            WHERE EXISTS (
                SELECT 1 FROM movie_genres mg
                WHERE mg.movieid = m.movieid AND mg.genreid = ANY(%s)
            )
            AND {not_rated}
            ORDER BY RANDOM()
            LIMIT %s
            """,
            (genres, userid, exclude, limit),
        )
        rows = cursor.fetchall()
        if rows:
            return {"method": "preferred-genres", "movies": _cards(rows)}

    cursor.execute(
        f"""
        SELECT m.movieid, m.title, m.poster_url
        FROM movies m
        WHERE {not_rated}
        ORDER BY RANDOM()
        LIMIT %s
        """,
        (userid, exclude, limit),
    )
    return {"method": "random", "movies": _cards(cursor.fetchall())}


def get_liked_movies(userid: int, limit: int = 50):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT m.movieid, m.title, m.poster_url
            FROM feedback f
            JOIN movies m ON f.movieid = m.movieid
            WHERE f.userid = %s AND f.liked = TRUE
            ORDER BY f.rating DESC, m.title
            LIMIT %s
            """,
            (userid, limit),
        )
        return _cards(cursor.fetchall())
