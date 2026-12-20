---
title: Notflix API
emoji: 🎬
colorFrom: red
colorTo: gray
sdk: docker
app_port: 8000
pinned: false
---

# Notflix API

FastAPI backend of [Notflix](https://github.com/sebastianmoiras/movie-recommendation-system),
a movie recommender (collaborative, content-based and hybrid filtering, semantic search).

The header above is the configuration for deploying this folder as a Hugging Face Space (Docker).
Set `DATABASE_URL`, `SECRET_KEY` and optionally `TMDB_API_KEY` as Space secrets.
The semantic-search index is rebuilt from the database on startup when it is empty.

Interactive API docs: `/docs`.
