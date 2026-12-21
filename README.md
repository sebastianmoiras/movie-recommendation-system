# Project Description

Notflix is a full-stack movie recommendation platform inspired by Netflix.  
It combines **collaborative filtering, content-based retrieval, and semantic search using embeddings** to provide personalized movie recommendations.  
Built as a portfolio project to showcase **machine learning, backend, and full-stack development** skills.

Live demo: https://notflix-sebastianmoiras.streamlit.app

## Features
- User authentication (sign up, login, genre preferences)
- Movie recommendations:
  - Hybrid (collaborative + content-based)
  - Collaborative filtering
  - Content-based filtering
  - Preferred genres (for new users)
- Semantic search with embeddings + title search on TMDB
- "More like this" on every movie page
- Rate movies 1-5, see your rated and liked movies (sort by rating or title)
- Movie list updated monthly from TMDB
- Interactive frontend for browsing movies
- API backend built with FastAPI
- PostGreSQL database

## Tech Stack
- **Backend**: FastAPI, Python, Docker
- **Frontend**: Streamlit
- **Database**: Supabase PostgreSQL + pgvector
- **ML/NLP**: OpenAI embeddings (text-embedding-3-small), Pandas, Numpy
- **Deployment**: Vercel (backend), Streamlit Cloud (frontend), GitHub Actions (monthly TMDB sync)

## Run locally

### Backend
```bash
cd Back-End
cp example.env .env            # isi DATABASE_URL, SECRET_KEY, OPENAI_API_KEY
pip install -r requirements.txt
python load_data.py            # sekali aja: bikin tabel + import ../data.csv
python init_vectors.py         # sekali aja: embed semua film ke pgvector
python sync_tmdb.py            # optional, butuh TMDB_API_KEY
uvicorn main:app --reload      # http://127.0.0.1:8000/docs
```

### Frontend
```bash
cd Front-End
cp example.env .env            # BASE_URL backend
pip install -r requirements.txt
streamlit run app.py
```

### Docker
```bash
cp Back-End/example.env Back-End/.env
docker compose up -d --build
docker compose exec backend python init_vectors.py   # sekali aja
```

## API
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/signup` | - | name, email, password, age, nationality, gender, preferred_genres (min 3) |
| POST | `/login` | - | email, password → JWT token |
| GET | `/movies` | - | Random movies |
| GET | `/movies/{id}` | - | Movie detail |
| GET | `/movies/{id}/similar` | - | More like this |
| GET | `/genres` | - | All genres |
| GET | `/search?query=` | - | Semantic search + TMDB title search |
| POST | `/feedback` | Bearer | `movieid`, `rating` (1-5) |
| GET | `/recommend?strategy=` | Bearer | `hybrid` (default), `collaborative`, `content`, `genre` |
| GET | `/rated-movies` | Bearer | Rated movies (`sort`: `rating_desc`, `rating_asc`, `title_asc`, `title_desc`) |
| GET | `/liked-movies` | Bearer | Movies rated 4-5 |
| GET | `/health` | - | Health check |

## How the recommendation works
Rating 1-5 is the score. 3 is neutral, 4-5 counts as liked.

**Collaborative filtering (user-based)**
1. Cosine similarity between you and every user who rated at least one same movie.
2. Small bonus for same gender, nationality, and age (±5 years).
3. Take the top 20 similar users, predict a score for movies you haven't rated, only recommend predictions ≥ 3.5.

**Content-based filtering**
1. Every movie is embedded once (title + genres + overview) and stored in pgvector.
2. Your taste profile = weighted sum of the embeddings of movies you rated (weight = rating − 3).
3. Recommend the closest movies you haven't rated.

**Hybrid (default)**
Both scores are scaled to 0-1 and blended: `w · collaborative + (1 − w) · content`.
`w` goes from 0.3 to 0.7 as more similar users are found, so new users get mostly content-based.

**Cold start**: empty slots are filled with movies from your preferred genres.

## Movie data
- `data.csv` (~9.6k movies from TMDB) is the starting catalogue (`load_data.py`).
- `sync_tmdb.py` adds popular / trending / now playing / top rated / upcoming movies from TMDB and embeds the new ones. Runs every 1st of the month (`.github/workflows/sync-tmdb.yml`).
- Searching a title that isn't in the database imports it from TMDB on the spot.

This product uses the TMDB API but is not endorsed or certified by TMDB.
