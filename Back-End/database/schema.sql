-- schema notflix, aman dijalanin berkali-kali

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

-- kolom tmdb
ALTER TABLE movies ADD COLUMN IF NOT EXISTS tmdb_id      INT;
ALTER TABLE movies ADD COLUMN IF NOT EXISTS vote_average REAL;
ALTER TABLE movies ADD COLUMN IF NOT EXISTS popularity   REAL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_movies_tmdb_id ON movies(tmdb_id);
CREATE INDEX IF NOT EXISTS idx_movies_lower_title ON movies(lower(title));

-- embedding per film (title + genres + overview), ukuran harus sama kayak EMBEDDING_DIMENSIONS
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS movie_embeddings (
    movieid     INT PRIMARY KEY REFERENCES movies(movieid) ON DELETE CASCADE,
    embedding   vector(512) NOT NULL,
    embedded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_movie_embeddings_hnsw
    ON movie_embeddings USING hnsw (embedding vector_cosine_ops);

-- rls nyala tanpa policy biar tabel ga bisa diakses lewat REST API supabase (anon key)
-- backend konek sebagai postgres jadi ga kena rls
ALTER TABLE movies       ENABLE ROW LEVEL SECURITY;
ALTER TABLE genres       ENABLE ROW LEVEL SECURITY;
ALTER TABLE movie_genres ENABLE ROW LEVEL SECURITY;
ALTER TABLE users        ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_genres  ENABLE ROW LEVEL SECURITY;
ALTER TABLE feedback     ENABLE ROW LEVEL SECURITY;
ALTER TABLE movie_embeddings ENABLE ROW LEVEL SECURITY;
