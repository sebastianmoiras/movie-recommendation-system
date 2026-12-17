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
