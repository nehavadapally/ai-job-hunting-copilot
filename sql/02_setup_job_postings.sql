CREATE TABLE IF NOT EXISTS job_postings (
    job_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source TEXT NOT NULL,
    country_code CHAR(2) NOT NULL DEFAULT 'gb',
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    category TEXT,
    is_remote BOOLEAN NOT NULL DEFAULT FALSE,
    employment_type TEXT,
    salary_min INTEGER,
    salary_max INTEGER,
    salary_currency CHAR(3),
    url TEXT NOT NULL,
    description TEXT NOT NULL,
    requirements TEXT,
    tags TEXT[] NOT NULL DEFAULT '{}',
    posted_at TIMESTAMPTZ,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw_payload JSONB NOT NULL,
    content_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (source, external_id)
);

-- Safe upgrades when this file is run against an earlier version of the table.
ALTER TABLE job_postings
    ADD COLUMN IF NOT EXISTS country_code CHAR(2) NOT NULL DEFAULT 'gb';
ALTER TABLE job_postings
    ADD COLUMN IF NOT EXISTS category TEXT;

CREATE INDEX IF NOT EXISTS job_postings_country_idx ON job_postings (country_code);
CREATE INDEX IF NOT EXISTS job_postings_location_idx ON job_postings (location);
CREATE INDEX IF NOT EXISTS job_postings_category_idx ON job_postings (category);
CREATE INDEX IF NOT EXISTS job_postings_posted_at_idx ON job_postings (posted_at DESC);
CREATE INDEX IF NOT EXISTS job_postings_tags_idx ON job_postings USING GIN (tags);
