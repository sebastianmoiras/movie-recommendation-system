# Notflix API

Backend [Notflix](https://github.com/sebastianmoiras/movie-recommendation-system), deploy di Vercel (region `fra1`).

Env: `DATABASE_URL` (supabase transaction pooler, 6543), `SECRET_KEY`, `OPENAI_API_KEY`, `TMDB_API_KEY`, `DB_POOL_MIN=0`, `DB_POOL_MAX=3`.

Embedding film ada di tabel `movie_embeddings`, isi sekali pake `python init_vectors.py`.

Docs: `/docs`
