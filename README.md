# Project Description

Notflix is a full-stack movie recommendation platform inspired by Netflix.  
It combines **collaborative filtering, content-based retrieval, and semantic search using embeddings** to provide personalized movie recommendations.  
Built as a portfolio project to showcase **machine learning, backend, and full-stack development** skills.

## Features
- User authentication (sign up, login, genre preferences)
- Movie recommendations:
  - Collaborative filtering
  - Content-based filtering
  - Semantic search with embeddings
- Interactive frontend for browsing movies
- API backend built with FastAPI
- PostGreSQL database

## Tech Stack
- **Backend**: FastAPI, Python, Docker
- **Frontend**: Streamlit
- **Database**: Azure SQL / Supabase PostgreSQL
- **ML/NLP**: HuggingFace Sentence-Transformers (MiniLM embeddings), Pandas, Numpy
- **Deployment**: Docker Hub, Streamlit Cloud, Azure VM (Virtual Machine)

## Running locally

### Backend
```bash
cd Back-End
cp example.env .env            # fill in DATABASE_URL and SECRET_KEY
pip install -r requirements.txt
python init_vectors.py         # one time: builds the semantic-search index (.chroma_db/)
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
docker compose exec backend python init_vectors.py   # first run only, stored in a volume
```

## API
| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/signup` | - | JSON body: name, email, password, age, nationality, gender, preferred_genres (min 3) |
| POST | `/login` | - | JSON body: email, password → JWT token |
| GET | `/movies` | - | Random movies (`limit`, default 10) |
| GET | `/movies/{id}` | - | Movie detail with genres |
| GET | `/genres` | - | All genres |
| GET | `/search?query=` | - | Semantic search (MiniLM embeddings + Chroma) |
| POST | `/feedback` | Bearer | `movieid`, `rating` (1-5), `liked` |
| GET | `/recommend` | Bearer | Personalized recommendations |
| GET | `/liked-movies` | Bearer | Movies the user liked |
| GET | `/health` | - | Health check |

## How recommendations work
1. Each feedback becomes a score: rating ±1 for like/dislike (clipped to 1-5).
2. Cosine similarity is computed between the user and every user who rated at least one movie in common.
3. Similar users get a small bonus for the same gender, nationality, and age (±5 years).
4. The top 20 neighbours above the similarity threshold are combined: each unseen movie gets a similarity-weighted predicted score, and only movies predicted ≥ 3.5 are recommended.
5. If there are not enough results, the list is filled with random movies from the user's preferred genres that they have not rated yet.






