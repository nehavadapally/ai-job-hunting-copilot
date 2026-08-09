# AI Job Hunting Copilot — Databricks Capstone

A profile-aware job discovery and application-tracking platform built with Spark, Remote OK, Lakebase, pgvector-compatible search, Databricks Apps and a FastMCP agent tool server.

## Requirement mapping

| Capstone requirement | Implementation |
|---|---|
| Spark data pipeline | `pipeline/01_remoteok_spark_pipeline.py` fetches raw API JSON, creates Bronze and Silver Delta tables, cleans/deduplicates jobs, and expands unstructured descriptions into chunks with Spark. |
| Third-party API | Remote OK JSON feed (`https://remoteok.com/api`). The original posting URL is retained and displayed. |
| Unstructured data | HTML job descriptions, tags, profile summaries and resume text are cleaned, chunked and embedded with `all-MiniLM-L6-v2` (384 dimensions). |
| Databricks App frontend | `frontend/app.py` is a Streamlit app for profiles, semantic search, saved jobs, pipeline stages, interview notes and stale applications. |
| AI agent with read/write tools | `mcp_server/server.py` exposes search, explanation, save, stage update, interview note and stale-application tools over Streamable HTTP. |
| Operational data | Lakebase tables include `users`, `profiles`, `skills`, `job_postings`, `applications`, `saved_jobs`, `interview_notes`, `contacts`, embeddings and traces. |
| Observability | Every MCP tool outcome is written to `agent_traces` with session, status, parameters, result and duration. |

## Architecture

```text
Remote OK API
     |
     v
Spark job on Databricks
  - Bronze raw JSON Delta table
  - Silver cleaned/deduplicated Delta table
  - Spark description chunking
  - sentence-transformer embeddings
     |
     v
Lakebase Postgres
  - operational tables
  - VECTOR(384) chunks
  - application pipeline
  - agent traces
     ^                         ^
     |                         |
Streamlit Databricks App   FastMCP Databricks App
(frontend/read-writes)     (agent read/write tools)
                                 ^
                                 |
                         Agent Bricks / AI Playground
```

The frontend and MCP server use the same shared service and repository code. `scripts/sync_shared_code.py` copies the source-of-truth `common/` package into each independently deployable app folder before deployment.

## Repository structure

```text
common/       Shared database, embedding, repository and service code
frontend/     Streamlit Databricks App
mcp_server/   FastMCP Streamable HTTP Databricks App
pipeline/     Spark ingestion, cleaning, chunking, embedding and Lakebase load
sql/          Lakebase schema
scripts/      Database initialisation and demo-user seed
agent/        Agent system prompt and demo prompts
```

## 1. Create Lakebase and enable search

1. Create or select a Lakebase Autoscaling project, branch, compute and database.
2. Enable **Lakebase Search** in project settings.
3. Add the database as a resource to both Databricks Apps.
4. Copy the compute resource name in this form:

```text
projects/<project-id>/branches/<branch-id>/endpoints/<endpoint-id>
```

Replace the `ENDPOINT_NAME` placeholder in both `app.yaml` files or define it in each app's environment settings.

## 2. Create the database schema

From the repository root, run:

```bash
python scripts/init_db.py
```

The connection helper supports:

- Databricks Apps OAuth rotation using `PGHOST`, `PGDATABASE`, `PGUSER`, `PGPORT`, `PGSSLMODE` and `ENDPOINT_NAME`.
- Local/native Postgres access using the same variables plus `PGPASSWORD`.
- A complete `DATABASE_URL` for local testing.

## 3. Run the Spark pipeline

Open `pipeline/01_remoteok_spark_pipeline.py` as a Databricks notebook or job.

Set the widgets if required:

- `bronze_table`: default `main.job_copilot.remoteok_bronze`
- `silver_table`: default `main.job_copilot.job_postings_silver`
- `max_jobs`: default `500`

Run all cells. The job:

1. Calls Remote OK on the driver with a clear educational User-Agent.
2. Stores raw payloads in a Bronze Delta table.
3. Uses Spark to clean, normalise and deduplicate records.
4. Uses a Spark UDF plus `posexplode` to chunk descriptions.
5. Embeds chunks in batches.
6. Upserts jobs and vectors into Lakebase with psycopg.

Remote OK asks aggregators to credit the source and link to original postings. The app preserves the source and application URL.

## 4. Deploy the Streamlit frontend

Run `python scripts/sync_shared_code.py`, then create a Databricks App and deploy the `frontend/` folder as its source path. Add the Lakebase database resource. The app service principal receives the PostgreSQL connection environment variables.

Start with a demo user or run:

```bash
python scripts/seed_demo_user.py --email your-email@example.com
```

## 5. Deploy the MCP server

1. Create a Databricks App whose name starts with `mcp-`, for example `mcp-job-copilot`.
2. Run the shared-code sync script, then deploy the `mcp_server/` folder as the app source path.
3. Add the same Lakebase database resource.
4. Verify the MCP endpoint:

```text
https://<app-url>/mcp
```

Main tools:

- `get_user_profile`
- `search_jobs`
- `explain_job_match`
- `save_job`
- `update_application_stage`
- `get_application_pipeline`
- `get_stale_applications`
- `add_interview_note`
- `store_application_material`

## 6. Configure the Agent Bricks agent

1. Open AI Playground.
2. Choose an available instruction-following model.
3. Add the deployed custom MCP server.
4. Paste `agent/system_prompt.md` into the system prompt.
5. Replace the demo user ID in `agent/test_prompts.md` with the UUID shown by the frontend.
6. Test read and write actions, then export the agent as a Databricks App for your final demonstration.

## Safety and scope

- The agent never submits external applications. It only saves and updates internal pipeline records.
- `rejected` and `withdrawn` changes require explicit confirmation.
- Tool failures return a clean service-unavailable message, not a stack trace.
- Raw exceptions and credentials are never returned to the user.
- Job and profile evidence is kept separate from model interpretation.

## Suggested capstone demonstration

1. Show the Spark job and Bronze/Silver tables.
2. Query `job_postings` and `job_embeddings` in Lakebase.
3. Create a profile in the Streamlit app.
4. Run a semantic request with an exclusion, such as avoiding deep Kubernetes requirements.
5. Ask the agent to explain a result.
6. Ask it to save the job and move it to `applied`.
7. Add interview notes and a follow-up date.
8. Show stale applications and the `agent_traces` table.

## Known limitations and sensible extensions

- Remote OK is focused on remote roles and salary fields are often absent. Add Adzuna later for broader UK coverage and richer filters.
- The current matching formula is intentionally understandable: semantic job-query score plus profile-vector score. A later version could learn ranking weights from user feedback.
- Application-material drafts are generated in conversation and can be stored only after user approval; they are never automatically sent anywhere.
- For larger volumes, avoid collecting chunks to the driver. Use distributed model inference or a Databricks embedding endpoint, then batch Lakebase writes.
- Add user-authorisation checks based on the authenticated app user before production use.
