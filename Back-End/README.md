# Notflix API

FastAPI backend of [Notflix](https://github.com/sebastianmoiras/movie-recommendation-system),
a movie recommender (collaborative, content-based and hybrid filtering, semantic search).

Deployed on Vercel (this folder is the project root, region `fra1` next to the database).
Environment variables: `DATABASE_URL` (Supabase transaction pooler, port 6543), `SECRET_KEY`,
`OPENAI_API_KEY`, `TMDB_API_KEY` (optional), `DB_POOL_MIN=0`, `DB_POOL_MAX=3`.
Movie embeddings live in the `movie_embeddings` table (pgvector); fill it once with `python init_vectors.py`.

Interactive API docs: `/docs`.
