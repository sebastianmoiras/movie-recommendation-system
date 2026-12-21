import html
import os

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
REQUEST_TIMEOUT = 30  # seconds (search can be slow on a cold start)
COLS_PER_ROW = 5

st.set_page_config(page_title="Notflix", page_icon="🎬", layout="wide")

# Used only if the backend /genres endpoint is unavailable
FALLBACK_GENRES = [
    (1, "Action"), (2, "Adventure"), (3, "Animation"), (4, "Comedy"),
    (5, "Crime"), (6, "Documentary"), (7, "Drama"), (8, "Family"),
    (9, "Fantasy"), (10, "History"), (11, "Horror"), (12, "Music"),
    (13, "Mystery"), (14, "Romance"), (15, "Science Fiction"),
    (16, "Thriller"), (17, "TV Movie"), (18, "War"), (19, "Western"),
]

# Recommendation strategies offered by the backend /recommend endpoint
STRATEGIES = {
    "hybrid": "✨ Hybrid (similar users + similar movies)",
    "collaborative": "👥 Collaborative (users like you)",
    "content": "🎞️ Content-based (like what you rated)",
    "genre": "🎭 Your favourite genres",
}

DEFAULT_STATE = {
    "token": None,
    "user_name": "User",
    "userid": None,
    "page": "login",
    "selected_movie": None,
    "movies_cache": [],
    "search_results": None,
    "search_query": "",
    "recommendations": None,
    "rec_strategy": "hybrid",
    "rated_movies": None,
    "flash": None,
}
for key, value in DEFAULT_STATE.items():
    st.session_state.setdefault(key, value)


# === API HELPERS ===
@st.cache_resource
def _http():
    # One shared session re-uses TCP/TLS connections to the backend
    return requests.Session()


class ApiError(Exception):
    pass


def _error_message(res):
    try:
        data = res.json()
    except ValueError:
        return f"Server error (status {res.status_code})"
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, list):  # FastAPI validation errors
        return "; ".join(
            str(d.get("msg", d)).removeprefix("Value error, ") for d in detail
        )
    return detail or data.get("message") or f"Request failed (status {res.status_code})"


def api(method, path, auth=False, **kwargs):
    """Call the backend and return the parsed JSON, or raise ApiError with a readable message."""
    headers = kwargs.pop("headers", {})
    if auth:
        headers["Authorization"] = f"Bearer {st.session_state['token']}"
    try:
        res = _http().request(
            method, f"{BASE_URL}{path}", headers=headers, timeout=REQUEST_TIMEOUT, **kwargs
        )
    except requests.RequestException as e:
        raise ApiError(f"Cannot reach the server: {e}")

    if res.status_code == 401 and auth:
        # Token expired or invalid: send the user back to login
        logout("Your session has expired, please login again.")
    if not res.ok:
        raise ApiError(_error_message(res))
    return res.json()


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_movie_detail(movie_id):
    # Movie details are public and rarely change, so cache them for everyone
    return api("GET", f"/movies/{movie_id}")


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_similar(movie_id):
    return api("GET", f"/movies/{movie_id}/similar", params={"limit": 5})


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_genres():
    try:
        return [(g["genreid"], g["name"]) for g in api("GET", "/genres")]
    except ApiError:
        return FALLBACK_GENRES


def invalidate_user_data():
    st.session_state["recommendations"] = None
    st.session_state["rated_movies"] = None


def go(page, **state):
    st.session_state.update(state)
    st.session_state["page"] = page
    st.rerun()


def logout(message=None):
    st.session_state.clear()
    for key, value in DEFAULT_STATE.items():
        st.session_state[key] = value
    st.session_state["flash"] = ("warning", message) if message else None
    st.rerun()


def show_flash():
    flash = st.session_state.get("flash")
    if flash:
        kind, message = flash
        getattr(st, kind)(message)
        st.session_state["flash"] = None


# === UI COMPONENTS ===
def movie_grid(movies, key_prefix):
    for i in range(0, len(movies), COLS_PER_ROW):
        cols = st.columns(COLS_PER_ROW, gap="medium")
        for j, (col, m) in enumerate(zip(cols, movies[i : i + COLS_PER_ROW])):
            movie_id = m.get("movieid")
            with col:
                if m.get("poster_url"):
                    st.image(m["poster_url"], width="stretch")
                title = html.escape(m.get("title") or "Untitled")
                st.markdown(
                    f"<div title='{title}' style='text-align:center; font-size:14px; font-weight:bold; "
                    f"white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{title}</div>",
                    unsafe_allow_html=True,
                )
                if m.get("rating"):
                    st.caption(f"⭐ {int(m['rating'])}/5")
                if movie_id:
                    if st.button("Detail", key=f"{key_prefix}_{i + j}_{movie_id}", width="stretch"):
                        current = st.session_state["page"]
                        # From "More like this", Back should still return to the list page
                        back = st.session_state.get("previous_page", "home") if current == "movie_detail" else current
                        go("movie_detail", selected_movie=movie_id, previous_page=back)
                else:
                    st.caption("⚠️ ID unavailable")
                st.write("")


# === SIDEBAR MENU ===
def sidebar_menu():
    st.sidebar.title("📌 Menu")
    st.sidebar.caption(f"Logged in as **{st.session_state.get('user_name', 'User')}**")
    if st.sidebar.button("🏠 Home", width="stretch"):
        go("home")
    if st.sidebar.button("⭐ My Recommendations", width="stretch"):
        go("recommend")
    if st.sidebar.button("🎬 My Rated Movies", width="stretch"):
        go("rated_movies")
    if st.sidebar.button("❤️ My Liked Movies", width="stretch"):
        go("liked_movies")
    if st.sidebar.button("🚪 Logout", width="stretch"):
        logout()
    st.sidebar.divider()
    st.sidebar.caption(
        "Movie data and posters from [TMDB](https://www.themoviedb.org). "
        "This product uses the TMDB API but is not endorsed or certified by TMDB."
    )


# === LOGIN PAGE ===
def login_page():
    st.title("🔐 Login to Notflix")
    show_flash()

    with st.form("login_form"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login", type="primary")

    if submitted:
        if not email or not password:
            st.error("Please fill in email and password")
        else:
            try:
                with st.spinner("Logging in..."):
                    data = api("POST", "/login", json={"email": email, "password": password})
                if data.get("success"):
                    go(
                        "home",
                        token=data["token"],
                        user_name=data.get("name", "User"),
                        userid=data.get("userid"),
                    )
                else:
                    st.error(data.get("message", "Login failed"))
            except ApiError as e:
                st.error(f"Login error: {e}")

    st.markdown("No account?")
    if st.button("Sign Up"):
        go("signup")


# === SIGNUP PAGE ===
def signup_page():
    st.title("📝 Create Account")

    with st.form("signup_form"):
        name = st.text_input("Name")
        email = st.text_input("Email")
        password = st.text_input(
            "Password", type="password",
            help="At least 8 characters, with an uppercase letter and a number",
        )
        age = st.number_input("Age", min_value=1, max_value=120, value=18)
        nationality = st.text_input("Nationality")
        gender = st.radio("Gender", ["male", "female"], horizontal=True)
        genres = st.multiselect(
            "Preferred Genres (min 3)", options=fetch_genres(), format_func=lambda x: x[1]
        )
        submitted = st.form_submit_button("Sign Up", type="primary")

    if submitted:
        if not name.strip() or not nationality.strip():
            st.error("Name and nationality are required")
        elif "@" not in email:
            st.error("Email must contain @")
        elif len(password) < 8 or not any(c.isupper() for c in password) or not any(c.isdigit() for c in password):
            st.error("Password must be at least 8 characters long, contain an uppercase letter, and a number!!")
        elif len(genres) < 3:
            st.error("Pick at least 3 genres")
        else:
            try:
                data = api(
                    "POST", "/signup",
                    json={
                        "name": name,
                        "email": email,
                        "password": password,
                        "age": int(age),
                        "nationality": nationality,
                        "gender": gender,
                        "preferred_genres": [g[0] for g in genres],
                    },
                )
                if data.get("success"):
                    # Shown on the login page after the rerun
                    go("login", flash=("success", "Signup successful, please login!"))
                else:
                    st.error(data.get("message", "Signup failed"))
            except ApiError as e:
                st.error(f"Signup error: {e}")

    if st.button("Back to Login"):
        go("login")


# === HOME PAGE ===
def clear_search():
    # Runs as a button callback, i.e. before the widgets are drawn, so the box may be reset
    st.session_state["search_results"] = None
    st.session_state["search_query"] = ""
    st.session_state["search_box"] = ""


def home_page():
    sidebar_menu()
    st.markdown(f"### 👋 Hello, {html.escape(st.session_state.get('user_name', 'User'))}")

    st.subheader("🔎 Search Movies")
    # Keyed widget (not value=...): a changing value= recreates the widget, which
    # replaced newly typed text with the previous query. Restored when coming back
    # to this page, because Streamlit drops widget state on other pages.
    if "search_box" not in st.session_state:
        st.session_state["search_box"] = st.session_state["search_query"]
    with st.form("search_form", border=False):
        c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
        query = c1.text_input("Type what you want to search:", key="search_box")
        submitted = c2.form_submit_button("Search", width="stretch")

    if submitted:
        if query.strip():
            try:
                with st.spinner("Searching..."):
                    st.session_state["search_results"] = api(
                        "GET", "/search", auth=True, params={"query": query.strip()}
                    )
                st.session_state["search_query"] = query
            except ApiError as e:
                st.error(f"Search failed: {e}")
        else:
            st.session_state["search_results"] = None
            st.session_state["search_query"] = ""

    if not st.session_state["movies_cache"]:
        try:
            st.session_state["movies_cache"] = api("GET", "/movies", auth=True)
        except ApiError as e:
            st.error(f"Failed to fetch movies: {e}")
            return

    if st.session_state["search_results"] is not None:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.subheader(f"🎬 Results for “{st.session_state['search_query']}”")
        c2.button("✖ Clear search", width="stretch", on_click=clear_search)
        movies = st.session_state["search_results"]
        if not movies:
            st.info("No movies found.")
    else:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.subheader("🎬 Movie List")
        if c2.button("🔄 Shuffle", width="stretch"):
            st.session_state["movies_cache"] = []
            st.rerun()
        movies = st.session_state["movies_cache"]

    movie_grid(movies, "home")


# === MOVIE DETAIL PAGE ===
def movie_detail_page():
    sidebar_menu()
    back_page = st.session_state.get("previous_page", "home")
    movie_id = st.session_state["selected_movie"]

    if st.button("⬅️ Back"):
        go(back_page)

    if not movie_id:
        st.error("⚠️ Movie ID is invalid.")
        return

    try:
        m = fetch_movie_detail(movie_id)
    except ApiError as e:
        st.error(f"Movie details not found: {e}")
        return

    col1, col2 = st.columns([1, 2])
    with col1:
        if m.get("poster_url"):
            st.image(m["poster_url"], width="stretch")
    with col2:
        st.markdown(f"## {m.get('title') or 'Untitled'}")
        st.write(f"📅 Release Date: {m.get('release_date') or '-'}")
        st.write(f"🌐 Language: {m.get('language') or '-'}")
        st.write(f"🎭 Genres: {', '.join(m.get('genres') or []) or '-'}")
        if m.get("vote_average"):
            st.write(f"⭐ TMDB rating: {m['vote_average']:.1f} / 10")
        if m.get("tmdb_id"):
            st.markdown(f"[View on TMDB ↗](https://www.themoviedb.org/movie/{int(m['tmdb_id'])})")
        st.write("**Overview:**")
        st.write(m.get("overview") or "No description")

        st.subheader("⭐ Your Rating")
        with st.form(f"feedback_{movie_id}"):
            rating = st.slider(
                "Rating (1-5)", 1, 5, 3,
                help="1 = hated it, 3 = it was okay, 5 = loved it. A 4 or 5 adds it to your liked movies.",
            )
            submitted = st.form_submit_button("Submit Rating", type="primary")

        if submitted:
            try:
                data = api(
                    "POST", "/feedback", auth=True,
                    params={"movieid": movie_id, "rating": rating},
                )
                if data.get("success"):
                    invalidate_user_data()  # recommendations / liked list depend on feedback
                    st.success("Rating saved!")
                else:
                    st.error(data.get("message", "Failed to save feedback"))
            except ApiError as e:
                st.error(f"Error feedback: {e}")

    st.divider()
    st.subheader("🎞️ More like this")
    try:
        similar = fetch_similar(movie_id)
    except ApiError as e:
        st.caption(f"Could not load similar movies: {e}")
    else:
        if similar:
            movie_grid(similar, f"similar_{movie_id}")
        else:
            st.caption("No similar movies found.")


# === RECOMMENDATION PAGE ===
def recommend_page():
    sidebar_menu()
    c1, c2 = st.columns([5, 1], vertical_alignment="center")
    c1.title("⭐ Recommended For You")
    if c2.button("🔄 Refresh", width="stretch"):
        st.session_state["recommendations"] = None

    # The widget keeps its own state under a key. Passing a changing index= instead makes
    # Streamlit treat it as a new widget on every change, which swallows the next click.
    # Streamlit drops widget state when the page is left, so restore it from rec_strategy.
    if "rec_strategy_widget" not in st.session_state:
        st.session_state["rec_strategy_widget"] = st.session_state["rec_strategy"]
    strategy = st.radio(
        "Recommendation method",
        options=list(STRATEGIES),
        format_func=STRATEGIES.get,
        horizontal=True,
        key="rec_strategy_widget",
    )
    st.session_state["rec_strategy"] = strategy

    cached = st.session_state["recommendations"]
    if cached is None or cached.get("strategy") != strategy:
        try:
            with st.spinner("Finding movies for you..."):
                st.session_state["recommendations"] = api(
                    "GET", "/recommend", auth=True, params={"limit": 10, "strategy": strategy}
                )
        except ApiError as e:
            st.error(f"Failed to get recommendations: {e}")
            return

    data = st.session_state["recommendations"]
    st.caption(f"Used: {data.get('method', '-')}")
    movies = data.get("movies", [])
    if strategy in ("collaborative", "content") and "preferred-genres" in data.get("method", ""):
        st.info("Rate and like a few movies to get more personal picks: "
                "for now the list is filled from your favourite genres.")
    if not movies:
        st.info("No recommendation for now.")
    else:
        movie_grid(movies, "rec")


# === RATED / LIKED MOVIES PAGES ===
SORT_OPTIONS = {
    "Rating: high to low": (lambda m: (-m["rating"], m["title"].casefold())),
    "Rating: low to high": (lambda m: (m["rating"], m["title"].casefold())),
    "Title: A to Z": (lambda m: (m["title"].casefold(), -m["rating"])),
    "Title: Z to A": None,  # reverse of A to Z, handled below
}


def load_rated_movies():
    """All movies the user rated, fetched once and kept until the next rating."""
    if st.session_state["rated_movies"] is None:
        data = api("GET", "/rated-movies", auth=True, params={"limit": 500})
        st.session_state["rated_movies"] = data.get("movies", [])
    return st.session_state["rated_movies"]


def sorted_movies(movies, key):
    choice = st.selectbox("Sort by", list(SORT_OPTIONS), key=key)
    if choice == "Title: Z to A":
        return sorted(movies, key=lambda m: (m["title"].casefold(), m["rating"]), reverse=True)
    return sorted(movies, key=SORT_OPTIONS[choice])


def rated_movies_page():
    sidebar_menu()
    st.title("🎬 My Rated Movies")
    try:
        movies = load_rated_movies()
    except ApiError as e:
        st.error(f"Failed to get your rated movies: {e}")
        return
    if not movies:
        st.info("You haven't rated any movies yet. Open a movie and give it 1 to 5 stars.")
        return
    st.caption(f"{len(movies)} movies rated.")
    movie_grid(sorted_movies(movies, "sort_rated"), "rated")


def liked_movies_page():
    sidebar_menu()
    st.title("❤️ My Liked Movies")
    try:
        movies = [m for m in load_rated_movies() if m["rating"] >= 4]
    except ApiError as e:
        st.error(f"Failed to get liked movies: {e}")
        return
    if not movies:
        st.info("No liked movies yet. Rate a movie 4 or 5 to add it here.")
        return
    st.caption(f"{len(movies)} movies you rated 4 or 5.")
    movie_grid(sorted_movies(movies, "sort_liked"), "liked")


# === ROUTING ===
PUBLIC_PAGES = {"login": login_page, "signup": signup_page}
PRIVATE_PAGES = {
    "home": home_page,
    "movie_detail": movie_detail_page,
    "recommend": recommend_page,
    "rated_movies": rated_movies_page,
    "liked_movies": liked_movies_page,
}

page = st.session_state["page"]
if page in PUBLIC_PAGES:
    PUBLIC_PAGES[page]()
elif page in PRIVATE_PAGES and st.session_state["token"]:
    PRIVATE_PAGES[page]()
else:
    go("login")
