-- Database schema for the movie recommendation backend.
-- Safe to run more than once (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS movies (
    movieid           SERIAL PRIMARY KEY,
    title             TEXT NOT NULL,
    release_date      DATE,
    overview          TEXT,
    original_language TEXT,
    poster_url        TEXT
);

CREATE TABLE IF NOT EXISTS genres (
    genreid SERIAL PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS movie_genres (
    movieid INT NOT NULL REFERENCES movies(movieid) ON DELETE CASCADE,
    genreid INT NOT NULL REFERENCES genres(genreid) ON DELETE CASCADE,
    PRIMARY KEY (movieid, genreid)
);
CREATE INDEX IF NOT EXISTS idx_movie_genres_genreid ON movie_genres(genreid);

CREATE TABLE IF NOT EXISTS users (
    userid        SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    age           INT,
    nationality   TEXT,
    gender        TEXT
);

CREATE TABLE IF NOT EXISTS user_genres (
    userid  INT NOT NULL REFERENCES users(userid) ON DELETE CASCADE,
    genreid INT NOT NULL REFERENCES genres(genreid) ON DELETE CASCADE,
    PRIMARY KEY (userid, genreid)
);

CREATE TABLE IF NOT EXISTS feedback (
    userid  INT NOT NULL REFERENCES users(userid) ON DELETE CASCADE,
    movieid INT NOT NULL REFERENCES movies(movieid) ON DELETE CASCADE,
    rating  SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    liked   BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (userid, movieid)
);
CREATE INDEX IF NOT EXISTS idx_feedback_movieid ON feedback(movieid);

-- TMDB integration (sync_tmdb.py / on-demand search): added to existing databases too
ALTER TABLE movies ADD COLUMN IF NOT EXISTS tmdb_id      INT;
ALTER TABLE movies ADD COLUMN IF NOT EXISTS vote_average REAL;
ALTER TABLE movies ADD COLUMN IF NOT EXISTS popularity   REAL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_movies_tmdb_id ON movies(tmdb_id);
CREATE INDEX IF NOT EXISTS idx_movies_lower_title ON movies(lower(title));

-- Semantic search: one OpenAI embedding per movie (title + genres + overview).
-- The vector size must match EMBEDDING_DIMENSIONS (default 512).
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS movie_embeddings (
    movieid     INT PRIMARY KEY REFERENCES movies(movieid) ON DELETE CASCADE,
    embedding   vector(512) NOT NULL,
    embedded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_movie_embeddings_hnsw
    ON movie_embeddings USING hnsw (embedding vector_cosine_ops);

-- Supabase exposes the public schema through its REST API with the (public) anon key.
-- RLS without policies blocks that API entirely; the backend connects as the table
-- owner (postgres), which is not affected by RLS.
ALTER TABLE movies       ENABLE ROW LEVEL SECURITY;
ALTER TABLE genres       ENABLE ROW LEVEL SECURITY;
ALTER TABLE movie_genres ENABLE ROW LEVEL SECURITY;
ALTER TABLE users        ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_genres  ENABLE ROW LEVEL SECURITY;
ALTER TABLE feedback     ENABLE ROW LEVEL SECURITY;
ALTER TABLE movie_embeddings ENABLE ROW LEVEL SECURITY;
