import logging

import numpy as np
import pandas as pd

from database.connection import get_connection
from services.vector_service import get_embeddings, nearest_movies

logger = logging.getLogger(__name__)

# setting collaborative filtering
SIMILARITY_THRESHOLD = 0.5  # minimal similarity biar dianggap mirip
TOP_K_NEIGHBORS = 20  # jumlah user mirip yang dipake
MIN_PREDICTED_SCORE = 3.5  # cuma rekomendasiin yang prediksinya >= 3.5
DEMOGRAPHIC_BONUS = 0.1  # bonus kalo gender / negara / umur (+-5 thn) sama

# content-based / hybrid
NEUTRAL_SCORE = 3.0  # rating di atas 3 narik profil, di bawah 3 ngedorong
CF_MIN_WEIGHT = 0.3  # bobot CF minimal di hybrid
CF_MAX_WEIGHT = 0.7  # bobot CF maksimal
CF_FULL_NEIGHBOURS = 10  # butuh segini user mirip buat bobot maksimal
CANDIDATE_FACTOR = 3  # kandidat per metode = limit x ini

STRATEGIES = ("hybrid", "collaborative", "content", "genre")


# 1. Tambah / Update Feedback
LIKED_MIN_RATING = 4  # rating 4-5 = liked


def add_feedback(userid: int, movieid: int, rating: int):
    if rating < 1 or rating > 5:
        return {"success": False, "message": "Rating must be between 1 and 5"}
    # kolom liked ikut rating biar konsisten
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


# 2. Skor = rating (1-5)
def compute_scores(df: pd.DataFrame) -> pd.Series:
    return df["rating"].astype(float)


def _cards(rows):
    return [{"movieid": r[0], "title": r[1], "poster_url": r[2]} for r in rows]


# 3. Rekomendasi
def get_recommendation(
    userid: int,
    limit: int = 10,
    strategy: str = "hybrid",
    threshold: float = SIMILARITY_THRESHOLD,
):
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
            ranked = cf_scores  # udah urut dari prediksi tertinggi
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
    # ada beberapa film dobel (judul sama, id beda)
    seen, out = set(), []
    for m in movies:
        key = (m.get("title") or "").strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out


# 4. Hybrid (CF + content-based)
def _blend(cf_scores: pd.Series, cb_scores: pd.Series, n_neighbours: int):
    if cf_scores.empty and cb_scores.empty:
        return pd.Series(dtype=float), []
    if cf_scores.empty:
        return cb_scores.sort_values(ascending=False), ["content-based"]
    if cb_scores.empty:
        return cf_scores, ["collaborative"]

    w_cf = CF_MIN_WEIGHT + (CF_MAX_WEIGHT - CF_MIN_WEIGHT) * min(1.0, n_neighbours / CF_FULL_NEIGHBOURS)
    cf_norm = ((cf_scores - 1) / 4).clip(0, 1)  # 1-5 jadi 0-1
    # similarity kandidat mepet (0.45-0.6), di-stretch ke 0-1 biar adil sama CF
    span = cb_scores.max() - cb_scores.min()
    cb_norm = (cb_scores - cb_scores.min()) / span if span > 0 else cb_scores * 0 + 1
    combined = pd.concat([cf_norm.rename("cf"), cb_norm.rename("cb")], axis=1).fillna(0)
    score = w_cf * combined["cf"] + (1 - w_cf) * combined["cb"]
    return score.sort_values(ascending=False, kind="stable"), ["hybrid(collaborative+content-based)"]


# 5. Content-Based (profil dari embedding film yang dirating)
def _content_scores(feedback: pd.Series, n: int) -> pd.Series:
    weights = feedback - NEUTRAL_SCORE
    if not (weights > 0).any():
        return pd.Series(dtype=float)  # belum ada yang disukain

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


# 6. Collaborative Filtering (User-Based)
def _collaborative_scores(cursor, userid, threshold=SIMILARITY_THRESHOLD):
    empty = pd.Series(dtype=float), 0

    # ambil user yang pernah rating film yang sama aja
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

    # cosine similarity antar user
    values = matrix.to_numpy(dtype=float)
    target = matrix.loc[userid].to_numpy(dtype=float)
    norms = np.linalg.norm(values, axis=1) * np.linalg.norm(target)
    sims = np.divide(values @ target, norms, out=np.zeros(len(values)), where=norms > 0)
    sim = pd.Series(sims, index=matrix.index).drop(userid)

    # adjust similarity pakai metadata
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
        # bonus cuma buat yang emang udah mirip
        sim = sim + bonus.where(sim > 0, 0)

    neighbours = sim[sim >= threshold].nlargest(TOP_K_NEIGHBORS)
    if neighbours.empty:
        return empty

    # prediksi skor = rata-rata rating user mirip (dibobot similarity)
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


# 7. Fallback ke Preferred Genres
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
    return get_rated_movies(userid, limit, min_rating=LIKED_MIN_RATING, sort=sort)
