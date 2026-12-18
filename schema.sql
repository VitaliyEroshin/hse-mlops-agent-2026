CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    document_id text,
    version int,
    chunk_id int,
    scope text,
    tenant text,
    kind text,
    body text,
    embedding vector(512),
    revision text,
    PRIMARY KEY (document_id, version, chunk_id)
);

CREATE TABLE IF NOT EXISTS facts (
    owner text,
    name text,
    version int,
    value text,
    deleted boolean,
    PRIMARY KEY (owner, name)
);

CREATE TABLE IF NOT EXISTS vectors (
    owner text,
    name text,
    version int,
    embedding vector(512),
    PRIMARY KEY (owner, name)
);

CREATE TABLE IF NOT EXISTS requests (
    owner text,
    key text,
    session text,
    question text,
    state text,
    answer text,
    trace jsonb,
    started timestamptz DEFAULT now(),
    PRIMARY KEY (owner, key)
);

CREATE TABLE IF NOT EXISTS proposals (
    id uuid PRIMARY KEY,
    owner text,
    session text,
    draft jsonb,
    valid boolean DEFAULT true,
    confirmation text,
    UNIQUE (owner, confirmation)
);

CREATE TABLE IF NOT EXISTS tickets (
    owner text,
    proposal uuid,
    ticket jsonb,
    PRIMARY KEY (owner, proposal)
);
