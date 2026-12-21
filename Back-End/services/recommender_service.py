import logging

import numpy as np
import pandas as pd

from database.connection import get_connection
from services.vector_service import get_embeddings, nearest_movies

logger = logging.getLogger(__name__)

# Tuning knobs for user-based collaborative filtering
SIMILARITY_THRESHOLD = 0.5   # minimum (adjusted) similarity for a neighbour to count
TOP_K_NEIGHBORS = 20         # how many similar users are combined
MIN_PREDICTED_SCORE = 3.5    # only recommend movies neighbours actually liked (1-5 scale)
DEMOGRAPHIC_BONUS = 0.1      # added per matching gender / nationality / age (+-5 years)

# Content-based / hybrid
NEUTRAL_SCORE = 3.0          # feedback scores above this pull the taste profile closer, below push it away
CF_MIN_WEIGHT = 0.3          # collaborative share of the hybrid score with a single neighbour...
CF_MAX_WEIGHT = 0.7          # ...growing to this once there are enough neighbours
CF_FULL_NEIGHBOURS = 10      # neighbours needed to reach CF_MAX_WEIGHT
CANDIDATE_FACTOR = 3         # each method proposes limit * this candidates before blending

STRATEGIES = ("hybrid", "collaborative", "content", "genre")


# 1. Add / update feedback
LIKED_MIN_RATING = 4  # a rating of 4 or 5 counts as liked


def add_feedback(userid: int, movieid: int, rating: int):
    if rating < 1 or rating > 5:
        return {"success": False, "message": "Rating must be between 1 and 5"}
    # Kept in sync with the rating so the column stays meaningful for old queries
    liked = rating >= LIKED_MIN_RATING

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


# 2. The score of a movie is simply the user's rating (1-5)
def compute_scores(df: pd.DataFrame) -> pd.Series:
    return df["rating"].astype(float)


def _cards(rows):
    return [{"movieid": r[0], "title": r[1], "poster_url": r[2]} for r in rows]


# 3. Recommendation entry point
def get_recommendation(
    userid: int,
    limit: int = 10,
    strategy: str = "hybrid",
    threshold: float = SIMILARITY_THRESHOLD,
):
    """
    strategy:
      hybrid        collaborative + content-based, blended (default)
      collaborative user-based CF with demographic bonus
      content       movies closest to the user's taste profile (embeddings)
      genre         random unseen movies from the preferred genres
    Any strategy fills up remaining slots from the preferred genres.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy {strategy!r}, use one of {STRATEGIES}")

    with get_connection() as conn, conn.cursor() as cursor:
        feedback = _user_feedback(cursor, userid)
        seen = set(feedback.index)
        n_candidates = limit * CANDIDATE_FACTOR

        cf_scores, n_neighbours = pd.Series(dtype=float), 0
        cb_scores = pd.Series(dtype=float)
        if strategy in ("hybrid", "collaborative") and not feedback.empty:
            cf_scores, n_neighbours = _collaborative_scores(cursor, userid, threshold)
        if strategy in ("hybrid", "content") and not feedback.empty:
            cb_scores = _content_scores(feedback, n_candidates)

        if strategy == "collaborative":
            ranked = cf_scores  # already ranked by predicted score, then support
            used = ["collaborative"] if not ranked.empty else []
        elif strategy == "content":
            ranked = cb_scores.sort_values(ascending=False)
            used = ["content-based"] if not ranked.empty else []
        elif strategy == "hybrid":
            ranked, used = _blend(cf_scores, cb_scores, n_neighbours)
        else:
            ranked, used = pd.Series(dtype=float), []

        ranked_ids = [int(m) for m in ranked.index if m not in seen][:limit]
        movies = _cards_in_order(cursor, ranked_ids)

        method = "+".join(used)
        if len(movies) < limit:
            extra = _fallback_preferred_genres(
                cursor, userid, limit - len(movies), exclude=[m["movieid"] for m in movies]
            )
            if extra["movies"]:
                movies += extra["movies"]
                method = f"{method}+{extra['method']}" if method else extra["method"]

    return {"strategy": strategy, "method": method or "none", "movies": _unique_titles(movies)}


def _user_feedback(cursor, userid):
    """This user's feedback scores, indexed by movieid."""
    cursor.execute("SELECT movieid, rating, liked FROM feedback WHERE userid = %s", (userid,))
    df = pd.DataFrame.from_records(cursor.fetchall(), columns=["movieid", "rating", "liked"])
    if df.empty:
        return pd.Series(dtype=float)
    return pd.Series(compute_scores(df).to_numpy(), index=df["movieid"].astype(int))


def _cards_in_order(cursor, movieids):
    if not movieids:
        return []
    cursor.execute(
        "SELECT movieid, title, poster_url FROM movies WHERE movieid = ANY(%s)", (movieids,)
    )
    rank = {mid: i for i, mid in enumerate(movieids)}
    return sorted(_cards(cursor.fetchall()), key=lambda m: rank.get(m["movieid"], len(rank)))


def _unique_titles(movies):
    # The catalogue has a few movies listed twice (same title, different ids)
    seen, out = set(), []
    for m in movies:
        key = (m.get("title") or "").strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out


# 4. Hybrid: blend both normalised scores, trusting CF more as it finds more neighbours
def _blend(cf_scores: pd.Series, cb_scores: pd.Series, n_neighbours: int):
    if cf_scores.empty and cb_scores.empty:
        return pd.Series(dtype=float), []
    if cf_scores.empty:
        return cb_scores.sort_values(ascending=False), ["content-based"]
    if cb_scores.empty:
        return cf_scores, ["collaborative"]

    w_cf = CF_MIN_WEIGHT + (CF_MAX_WEIGHT - CF_MIN_WEIGHT) * min(1.0, n_neighbours / CF_FULL_NEIGHBOURS)
    cf_norm = ((cf_scores - 1) / 4).clip(0, 1)   # predicted 1-5 -> 0-1
    # Cosine similarities of the candidates sit in a narrow band (e.g. 0.45-0.6):
    # stretch them to 0-1 so they compare fairly with the CF scores.
    span = cb_scores.max() - cb_scores.min()
    cb_norm = (cb_scores - cb_scores.min()) / span if span > 0 else cb_scores * 0 + 1
    combined = pd.concat([cf_norm.rename("cf"), cb_norm.rename("cb")], axis=1).fillna(0)
    score = w_cf * combined["cf"] + (1 - w_cf) * combined["cb"]
    return score.sort_values(ascending=False, kind="stable"), ["hybrid(collaborative+content-based)"]


# 5. Content-based: weighted average of the embeddings of rated movies (Rocchio-style)
def _content_scores(feedback: pd.Series, n: int) -> pd.Series:
    """
    Similarity of candidate movies to the user's taste profile, indexed by movieid.

    Movies scored above NEUTRAL_SCORE pull the profile towards them, those below push it away.
    """
    weights = feedback - NEUTRAL_SCORE
    if not (weights > 0).any():
        return pd.Series(dtype=float)  # nothing liked yet: no direction to go in

    try:
        embeddings = get_embeddings(weights[weights != 0].index.tolist())
    except Exception:
        logger.exception("Could not read embeddings for the taste profile")
        return pd.Series(dtype=float)
    if not embeddings:
        return pd.Series(dtype=float)

    profile = sum(weights[m] * vec for m, vec in embeddings.items())
    norm = np.linalg.norm(profile)
    if norm == 0:
        return pd.Series(dtype=float)

    neighbours = nearest_movies(profile / norm, n_results=n, exclude=feedback.index)
    return pd.Series({m: sim for m, _, _, sim in neighbours}, dtype=float)


# 6. Collaborative: user-based CF (+ demographic bonus)
def _collaborative_scores(cursor, userid, threshold=SIMILARITY_THRESHOLD):
    """Predicted scores (1-5) of unseen movies, indexed by movieid, and the neighbour count."""
    empty = pd.Series(dtype=float), 0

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
    if not rows:
        return empty

    df = pd.DataFrame.from_records(rows, columns=["userid", "movieid", "rating", "liked"])
    df["score"] = compute_scores(df)
    matrix = df.pivot_table(index="userid", columns="movieid", values="score", aggfunc="mean").fillna(0)

    if userid not in matrix.index or len(matrix.index) < 2:
        return empty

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
        return empty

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

    return candidates["pred"].rename(index=int), len(neighbours)


# 7. Fallback: preferred genres (excluding movies already rated)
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


RATED_SORTS = {
    "rating_desc": "f.rating DESC, lower(m.title)",
    "rating_asc": "f.rating ASC, lower(m.title)",
    "title_asc": "lower(m.title) ASC, f.rating DESC",
    "title_desc": "lower(m.title) DESC, f.rating DESC",
}


def get_rated_movies(userid: int, limit: int = 200, min_rating: int = 1, sort: str = "rating_desc"):
    """Movies the user rated (at least min_rating), each with the user's rating."""
    order_by = RATED_SORTS.get(sort, RATED_SORTS["rating_desc"])
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT m.movieid, m.title, m.poster_url, f.rating
            FROM feedback f
            JOIN movies m ON f.movieid = m.movieid
            WHERE f.userid = %s AND f.rating >= %s
            ORDER BY {order_by}
            LIMIT %s
            """,
            (userid, min_rating, limit),
        )
        return [
            {"movieid": r[0], "title": r[1], "poster_url": r[2], "rating": r[3]}
            for r in cursor.fetchall()
        ]


def get_liked_movies(userid: int, limit: int = 50, sort: str = "rating_desc"):
    """Movies the user rated 4 or 5."""
    return get_rated_movies(userid, limit, min_rating=LIKED_MIN_RATING, sort=sort)
