-- Optional performance indexes for the user-facing table integrations.
-- No schema migration is required for the new UI and MCP features.

CREATE INDEX IF NOT EXISTS saved_jobs_user_status_created_idx
ON saved_jobs (user_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS interview_notes_application_created_idx
ON interview_notes (application_id, created_at DESC);

CREATE INDEX IF NOT EXISTS contacts_user_updated_idx
ON contacts (user_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS application_materials_user_job_created_idx
ON application_materials (user_id, job_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ingestion_runs_started_idx
ON ingestion_runs (started_at DESC);

CREATE INDEX IF NOT EXISTS agent_traces_user_created_idx
ON agent_traces (user_id, created_at DESC);
