CREATE TABLE IF NOT EXISTS job_embeddings (
    embedding_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES job_postings(job_id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text TEXT NOT NULL,
    embedding VECTOR(384) NOT NULL,
    model_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (job_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS job_embeddings_hnsw_idx
ON job_embeddings USING hnsw (embedding vector_cosine_ops);
