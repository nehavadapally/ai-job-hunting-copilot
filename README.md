# AI Job Hunting Copilot - Databricks Capstone

A profile-aware job discovery and application-tracking platform built with a
Spark data pipeline, the Adzuna Jobs API, Lakebase vector search, a Databricks
App frontend and a FastMCP agent tool server.

APP: https://custom-app-7474643699530427.aws.databricksapps.com/

Agent Chat: https://agent-job-hunt-7474643699530427.aws.databricksapps.com/

GitHUB: https://github.com/nehavadapally/ai-job-hunting-copilot 

Images: \evidence

## Why the repository is structured this way

This project follows the three bootcamp repositories:

- **Day 1 pattern:** small app modules, `app.py`, `app.yaml`, `lakebase.py`, an
  external API client and `setup_secrets.py`.
- **Day 2 pattern:** a Databricks notebook under `notebooks/`, numbered SQL
  setup files, a workflow definition under `resources/`, and `databricks.yml`.
- **Day 3 pattern:** separately deployable `dashboard/` and `mcp_server/`
  folders. Each app has its own entrypoint, `app.yaml`, requirements and local
  Lakebase/business modules.

The duplicated support modules in `dashboard/` and `mcp_server/` are
intentional because each folder is deployed as an independent Databricks App.

## Requirement mapping

| Capstone requirement | Implementation |
|---|---|
| Spark pipeline | `notebooks/ingest_job_postings_embeddings.py` creates Bronze/Silver Delta tables, cleans and deduplicates jobs, chunks text with Spark and loads vectors into Lakebase. |
| Third-party API | Adzuna Jobs Search API, wrapped by `adzuna_client.py` and called by the notebook. |
| Unstructured data | Adzuna job-description snippets and the user's resume/profile text are cleaned, chunked and embedded. |
| Databricks App frontend | `dashboard/` is a Flask app for profiles, semantic job search and application tracking. |
| AI agent with actions | `mcp_server/job_mcp_server.py` exposes read/write tools for search, saved jobs, stage changes, interview notes and approved application materials. |
| Lakebase | Numbered scripts in `sql/` create operational and pgvector tables. |
| Observability | MCP tool outcomes are written to `agent_traces`. |

## Repository structure

```text
.
├── .env.example
├── README.md
├── adzuna_client.py
├── databricks.yml
├── setup_secrets.py
├── dashboard/
│   ├── app.py
│   ├── app.yaml
│   ├── lakebase.py
│   ├── config.py
│   ├── embeddings.py
│   ├── repositories.py
│   ├── services.py
│   ├── requirements.txt
│   └── templates/index.html
├── mcp_server/
│   ├── job_mcp_server.py
│   ├── job_broker.py
│   ├── app.yaml
│   ├── lakebase.py
│   ├── config.py
│   ├── embeddings.py
│   ├── repositories.py
│   ├── services.py
│   └── requirements.txt
├── notebooks/
│   └── ingest_job_postings_embeddings.py
├── resources/
│   └── ingest_job_postings_embeddings_job.yml
├── sql/
│   ├── 01_setup_profiles.sql
│   ├── 02_setup_job_postings.sql
│   ├── 03_setup_job_embeddings.sql
│   ├── 04_setup_application_tables.sql
│   ├── 05_setup_ingestion_and_traces.sql
│   └── README.md
├── agent/
│   ├── system_prompt.md
│   └── test_prompts.md
└── tests/test_structure.py
```

## 1. Adzuna credentials

Adzuna provides two credential values:

- **Application ID**, sent to the API as `app_id`
- **Application Key**, sent to the API as `app_key`

Do not put either value in Python, Git, notebooks or `app.yaml`.

Run:

```bash
python setup_secrets.py
```

The script prompts securely and creates:

```text
database/lakebase-url
adzuna/app-id
adzuna/app-key
```

The notebook reads the Adzuna values directly from the `adzuna` secret scope.
The dashboard and MCP apps need only the `database/lakebase-url` resource,
because they search the data already ingested into Lakebase.

For local testing only, copy `.env.example` to `.env` and set local environment
variables without committing the file.

## 2. Create the Lakebase schema

Run the files in `sql/` in numerical order:

1. `01_setup_profiles.sql`
2. `02_setup_job_postings.sql`
3. `03_setup_job_embeddings.sql`
4. `04_setup_application_tables.sql`
5. `05_setup_ingestion_and_traces.sql`

`02_setup_job_postings.sql` includes Adzuna-friendly fields such as
`country_code`, `category`, contract/employment information, salary range,
location, source URL and raw JSON provenance.

## 3. Test the Adzuna client

A simple local or notebook test is:

```python
from adzuna_client import AdzunaClient

client = AdzunaClient(country="gb")
response = client.search_jobs(
    what="data engineer",
    where="London",
    page=1,
    results_per_page=10,
)
print(response["results"][0])
```

The client reads credentials from environment variables first and then falls
back to the Databricks `adzuna/app-id` and `adzuna/app-key` secrets.

## 4. Run the Spark pipeline

Open `notebooks/ingest_job_postings_embeddings.py` in Databricks and run all
cells. The notebook:

1. Searches the country-specific Adzuna endpoint for configurable roles and
   locations.
2. Appends raw JSON and search provenance to a Bronze Delta table.
3. Normalises and deduplicates records with Spark into a Silver Delta table.
4. Converts category and contract metadata into searchable tags.
5. Detects obvious remote wording from the available text.
6. Uses Spark `posexplode` to create overlapping chunks from unstructured job
   text.
7. Embeds chunks with `sentence-transformers/all-MiniLM-L6-v2`.
8. Writes `job_postings` and `job_embeddings` to Lakebase with psycopg.

Default tables:

```text
data_expert.job_copilot.adzuna_bronze
data_expert.job_copilot.job_postings_silver
```

Default search configuration:

```text
country: gb
search terms: data analyst, data engineer, software engineer, project manager
location: London
pages per query: 2
results per page: 50
maximum unique jobs: 500
sort: date
```

All values are Databricks widgets and can be changed without editing the
notebook. To search the whole country, set `locations` to an empty value. To
search several locations, use a comma-separated list.

## 5. Schedule ingestion

The workflow is defined in:

```text
resources/ingest_job_postings_embeddings_job.yml
```

Deploy and test it with:

```bash
databricks bundle deploy -t dev
databricks bundle run ingest_job_postings_embeddings_job -t dev
```

The schedule begins as `PAUSED`. Enable it only after a successful manual run.

## 6. Deploy the dashboard

Create a Databricks App and use `dashboard/` as the source. Add the
`database/lakebase-url` secret resource and deploy. The app starts with:

```text
python app.py
```

The frontend supports profile creation, semantic job search, saving jobs,
application stages, follow-up dates and interview notes. Technical exceptions
are logged internally; users receive a clean service-unavailable message.

## 7. Deploy the MCP server

Create a second Databricks App named, for example:

```text
mcp-job-copilot
```

Use `mcp_server/` as its source and add the same Lakebase secret. Main tools:

- `get_user_profile`
- `search_jobs`
- `explain_job_match`
- `save_job`
- `update_application_stage`
- `get_application_pipeline`
- `get_stale_applications`
- `add_interview_note`
- `store_application_material`

Register the deployed `/mcp` endpoint in AI Playground and paste
`agent/system_prompt.md` as the agent system prompt.

## Suggested demonstration

1. Show the Adzuna secrets by name only, never their values.
2. Run the notebook and show API counts plus Bronze/Silver tables.
3. Show `job_postings`, including Adzuna salary/category/location fields.
4. Show `job_embeddings` and a pgvector similarity query.
5. Create a candidate profile in the dashboard.
6. Search: “Data engineering roles in London using Python and Spark, avoiding
   roles that clearly require deep Kubernetes experience.”
7. Ask the agent to explain and save the strongest match.
8. Move it to `applied`, add an interview note and show stale applications.
9. Query `agent_traces` to demonstrate observability.

## Known limitations

- The standard Adzuna search response provides a description snippet rather
  than the complete advertisement text. The vector search is therefore based
  on the available snippet and metadata.
- Remote detection is inferred from wording in the title, location and
  description. Treat it as a convenience flag, not a guaranteed work policy.
- The notebook collects embedding input to the driver. At larger scale, use a
  distributed inference or model-serving approach.
- The frontend is an educational app. Production use requires stricter
  authorisation, retention controls and audit policies.

## Adzuna documentation

- Overview: https://developer.adzuna.com/overview
- Search endpoint: https://developer.adzuna.com/docs/search
- Interactive API documentation: https://developer.adzuna.com/activedocs/
