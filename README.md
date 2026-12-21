# Project Description

Notflix is a full-stack movie recommendation platform inspired by Netflix.  
It combines **collaborative filtering, content-based retrieval, and semantic search using embeddings** to provide personalized movie recommendations.  
Built as a portfolio project to showcase **machine learning, backend, and full-stack development** skills.

## Features
- User authentication (sign up, login, genre preferences)
- Movie recommendations, selectable in the app:
  - **Hybrid** (default): collaborative + content-based, blended
  - **Collaborative filtering**: users with similar taste (+ demographic bonus)
  - **Content-based filtering**: movies closest to your taste profile (embeddings)
  - **Preferred genres**: cold-start fallback for new users
- Semantic search with embeddings, plus live title search on TMDB
- "More like this" on every movie page
- Live catalogue from the [TMDB API](https://developer.themoviedb.org/) (trending, now playing, upcoming...)
- Interactive frontend for browsing movies
- API backend built with FastAPI
- PostGreSQL database

## Tech Stack
- **Backend**: FastAPI, Python, Docker
- **Frontend**: Streamlit
- **Database**: Azure SQL / Supabase PostgreSQL
- **ML/NLP**: OpenAI embeddings (`text-embedding-3-small`) + pgvector, Pandas, Numpy
- **Deployment**: Vercel (backend), Streamlit Cloud (frontend), GitHub Actions (monthly TMDB sync); Docker Compose for local runs

## Running locally

### Backend
```bash
cd Back-End
cp example.env .env            # fill in DATABASE_URL, SECRET_KEY and OPENAI_API_KEY
pip install -r requirements.txt
python load_data.py            # one time: creates the tables and imports ../data.csv
python init_vectors.py         # one time: embeds every movie into pgvector (movie_embeddings)
python sync_tmdb.py            # optional, needs TMDB_API_KEY: adds the latest movies from TMDB
uvicorn main:app --reload      # http://127.0.0.1:8000/docs
```

### Frontend
```bash
cd Front-End
cp example.env .env            # BASE_URL of the backend
pip install -r requirements.txt
streamlit run app.py
```

### Docker
```bash
cp Back-End/example.env Back-End/.env   # fill in the values
docker compose up -d --build
docker compose exec backend python init_vectors.py   # first run only, stored in the database
```

## API
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/signup` | - | JSON body: name, email, password, age, nationality, gender, preferred_genres (min 3) |
| POST | `/login` | - | JSON body: email, password → JWT token |
| GET | `/movies` | - | Random movies (`limit`, default 10) |
| GET | `/movies/{id}` | - | Movie detail with genres and TMDB rating |
| GET | `/movies/{id}/similar` | - | Content-based "more like this" |
| GET | `/genres` | - | All genres |
| GET | `/search?query=` | - | Semantic search (OpenAI embeddings + pgvector), plus TMDB title matches |
| POST | `/feedback` | Bearer | `movieid`, `rating` (1-5) |
| GET | `/recommend?strategy=` | Bearer | Personalized recommendations: `hybrid` (default), `collaborative`, `content`, `genre` |
| GET | `/rated-movies` | Bearer | Every movie the user rated, with the rating (`sort`: `rating_desc`, `rating_asc`, `title_asc`, `title_desc`) |
| GET | `/liked-movies` | Bearer | Movies the user rated 4 or 5 (same `sort`) |
| GET | `/health` | - | Health check |

## How recommendations work
Each rating (1-5) is the score; 3 is neutral, and a 4 or 5 counts as liked.

**Collaborative filtering (user-based)**
1. Cosine similarity is computed between the user and every user who rated at least one movie in common.
2. Similar users get a small bonus for the same gender, nationality, and age (±5 years).
3. The top 20 neighbours above the similarity threshold are combined: each unseen movie gets a similarity-weighted predicted score, and only movies predicted ≥ 3.5 are recommended.

**Content-based filtering**
1. Every movie is embedded once (title + genres + overview, OpenAI `text-embedding-3-small`, 512 dimensions) and stored in Postgres with pgvector.
2. The user's taste profile is the weighted sum of the embeddings of the movies they rated (Rocchio):
   weight = score − 3, so loved movies pull the profile closer and disliked ones push it away.
3. The movies nearest to that profile (cosine similarity) that the user has not rated are recommended.

**Hybrid (default)**
Both candidate lists are normalised to 0-1 and blended:
`score = w · collaborative + (1 − w) · content`, where `w` grows from 0.3 to 0.7 as more similar users are found.
New users lean on content, and the collaborative part takes over as the community grows.

**Cold start**: whatever the strategy, empty slots are filled with unseen movies from the user's preferred genres.

## Movie data: data.csv + TMDB
- `data.csv` (≈9.6k movies, originally from TMDB) seeds the catalogue via `load_data.py`.
- `sync_tmdb.py` pulls popular, trending, now playing, top rated and upcoming movies from TMDB:
  new movies are inserted, known ones (also those from `data.csv`, matched by title + release date) are
  updated with the latest overview, poster, rating and popularity, and only those movies are re-embedded.
  It runs on the 1st of every month as a GitHub Action (`.github/workflows/sync-tmdb.yml`).
- With `TMDB_API_KEY` set, `/search` also looks the title up on TMDB and imports matches on the fly,
  so any movie can be found, rated and recommended.

This product uses the TMDB API but is not endorsed or certified by TMDB.






