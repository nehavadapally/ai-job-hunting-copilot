# Databricks notebook source
# MAGIC %md
# MAGIC # Ingest Adzuna Jobs -> Spark Bronze/Silver -> Lakebase Vectors
# MAGIC
# MAGIC This pipeline:
# MAGIC 1. Searches Adzuna for configurable roles and locations.
# MAGIC 2. Stores raw API records in a Bronze Delta table.
# MAGIC 3. Cleans, normalises and deduplicates jobs with Spark into Silver.
# MAGIC 4. Chunks the unstructured description text.
# MAGIC 5. Embeds each chunk and writes jobs plus pgvector rows to Lakebase.

# COMMAND ----------

# MAGIC %pip install -q requests beautifulsoup4 "sentence-transformers==3.4.1" "psycopg[binary]==3.2.9" "databricks-sdk>=0.118.0"

# COMMAND ----------

from __future__ import annotations

import base64
import hashlib
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

import psycopg
import requests
from bs4 import BeautifulSoup
from databricks.sdk import WorkspaceClient
from psycopg.rows import dict_row
from pyspark.sql import functions as F
from pyspark.sql import types as T
from sentence_transformers import SentenceTransformer

_w = WorkspaceClient()


def _decode_secret(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return base64.b64decode(raw).decode("utf-8")


def _secret(scope: str, key: str) -> str:
    return _decode_secret(_w.secrets.get_secret(scope=scope, key=key).value)


def _lakebase_url() -> str:
    return _secret("database", "lakebase-url")


@contextmanager
def connection():
    with psycopg.connect(_lakebase_url(), row_factory=dict_row) as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"

# COMMAND ----------

try:
    dbutils.widgets.text("bronze_table", "main.job_copilot.adzuna_bronze")
    dbutils.widgets.text("silver_table", "main.job_copilot.job_postings_silver")
    dbutils.widgets.text("country", "gb")
    dbutils.widgets.text(
        "search_terms",
        "data analyst,data engineer,software engineer,project manager",
    )
    dbutils.widgets.text("locations", "London")
    dbutils.widgets.text("pages_per_query", "2")
    dbutils.widgets.text("results_per_page", "50")
    dbutils.widgets.text("max_jobs", "500")
    dbutils.widgets.text("sort_by", "date")
    dbutils.widgets.text("what_exclude", "")
    dbutils.widgets.text("salary_min", "")
    dbutils.widgets.text("adzuna_secret_scope", "adzuna")
    dbutils.widgets.text("adzuna_app_id_secret_key", "app-id")
    dbutils.widgets.text("adzuna_app_key_secret_key", "app-key")

    BRONZE_TABLE = dbutils.widgets.get("bronze_table")
    SILVER_TABLE = dbutils.widgets.get("silver_table")
    COUNTRY = dbutils.widgets.get("country").strip().lower()
    SEARCH_TERMS = [
        value.strip()
        for value in dbutils.widgets.get("search_terms").split(",")
        if value.strip()
    ]
    LOCATIONS = [
        value.strip()
        for value in dbutils.widgets.get("locations").split(",")
        if value.strip()
    ] or [""]
    PAGES_PER_QUERY = max(1, int(dbutils.widgets.get("pages_per_query")))
    RESULTS_PER_PAGE = max(1, min(int(dbutils.widgets.get("results_per_page")), 50))
    MAX_JOBS = max(1, int(dbutils.widgets.get("max_jobs")))
    SORT_BY = dbutils.widgets.get("sort_by").strip() or "date"
    WHAT_EXCLUDE = dbutils.widgets.get("what_exclude").strip()
    SALARY_MIN_RAW = dbutils.widgets.get("salary_min").strip()
    SALARY_MIN = int(SALARY_MIN_RAW) if SALARY_MIN_RAW else None
    ADZUNA_SECRET_SCOPE = dbutils.widgets.get("adzuna_secret_scope").strip()
    ADZUNA_APP_ID_SECRET_KEY = dbutils.widgets.get("adzuna_app_id_secret_key").strip()
    ADZUNA_APP_KEY_SECRET_KEY = dbutils.widgets.get("adzuna_app_key_secret_key").strip()
except NameError:
    BRONZE_TABLE = "main.job_copilot.adzuna_bronze"
    SILVER_TABLE = "main.job_copilot.job_postings_silver"
    COUNTRY = "gb"
    SEARCH_TERMS = ["data analyst", "data engineer", "software engineer", "project manager"]
    LOCATIONS = ["London"]
    PAGES_PER_QUERY = 2
    RESULTS_PER_PAGE = 50
    MAX_JOBS = 500
    SORT_BY = "date"
    WHAT_EXCLUDE = ""
    SALARY_MIN = None
    ADZUNA_SECRET_SCOPE = "adzuna"
    ADZUNA_APP_ID_SECRET_KEY = "app-id"
    ADZUNA_APP_KEY_SECRET_KEY = "app-key"

ADZUNA_API_BASE_URL = "https://api.adzuna.com/v1/api"
USER_AGENT = "Databricks-Job-Hunting-Copilot/1.0 (educational capstone)"
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200

if len(COUNTRY) != 2 or not COUNTRY.isalpha():
    raise ValueError("country must be a two-letter Adzuna country code, for example 'gb'.")
if not SEARCH_TERMS:
    raise ValueError("At least one search term is required.")

print(
    "Adzuna configuration:",
    {
        "country": COUNTRY,
        "search_terms": SEARCH_TERMS,
        "locations": LOCATIONS,
        "pages_per_query": PAGES_PER_QUERY,
        "results_per_page": RESULTS_PER_PAGE,
        "max_jobs": MAX_JOBS,
    },
)

# COMMAND ----------

ADZUNA_APP_ID = _secret(ADZUNA_SECRET_SCOPE, ADZUNA_APP_ID_SECRET_KEY)
ADZUNA_APP_KEY = _secret(ADZUNA_SECRET_SCOPE, ADZUNA_APP_KEY_SECRET_KEY)

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})


def fetch_adzuna_page(
    *,
    search_term: str,
    location: str,
    page: int,
) -> dict[str, Any]:
    """Fetch one Adzuna search page."""
    params: dict[str, Any] = {
        "app_id": ADZUNA_APP_ID,
        "app_key": ADZUNA_APP_KEY,
        "results_per_page": RESULTS_PER_PAGE,
        "what": search_term,
        "sort_by": SORT_BY,
        "content-type": "application/json",
    }
    if location:
        params["where"] = location
    if WHAT_EXCLUDE:
        params["what_exclude"] = WHAT_EXCLUDE
    if SALARY_MIN is not None:
        params["salary_min"] = SALARY_MIN

    url = f"{ADZUNA_API_BASE_URL}/jobs/{COUNTRY}/search/{page}"
    response = session.get(url, params=params, timeout=45)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
        raise ValueError("Adzuna returned an unexpected response structure.")
    return payload


def fetch_adzuna_jobs() -> list[dict[str, Any]]:
    """Fetch and deduplicate jobs across configured searches."""
    unique: dict[str, dict[str, Any]] = {}
    for search_term in SEARCH_TERMS:
        for location in LOCATIONS:
            for page in range(1, PAGES_PER_QUERY + 1):
                payload = fetch_adzuna_page(
                    search_term=search_term,
                    location=location,
                    page=page,
                )
                results = payload.get("results") or []
                print(
                    f"Fetched {len(results)} Adzuna jobs for "
                    f"what={search_term!r}, where={location or 'all'}, page={page}"
                )
                for item in results:
                    if not isinstance(item, dict) or not item.get("id") or not item.get("title"):
                        continue
                    external_id = str(item["id"])
                    if external_id not in unique:
                        enriched = dict(item)
                        enriched["_search_term"] = search_term
                        enriched["_search_location"] = location
                        enriched["_search_page"] = page
                        unique[external_id] = enriched
                    if len(unique) >= MAX_JOBS:
                        return list(unique.values())
                time.sleep(0.2)
    return list(unique.values())


raw_jobs = fetch_adzuna_jobs()
print(f"Fetched {len(raw_jobs)} unique jobs from Adzuna")
if not raw_jobs:
    raise RuntimeError("No Adzuna jobs were returned. Check credentials and search parameters.")

# COMMAND ----------

# Persist the raw API response records as Bronze Delta data for provenance.
bronze_rows = [
    {
        "source": "adzuna",
        "country_code": COUNTRY,
        "external_id": str(item["id"]),
        "search_term": item.get("_search_term", ""),
        "search_location": item.get("_search_location", ""),
        "search_page": int(item.get("_search_page", 1)),
        "payload_json": json.dumps(
            {key: value for key, value in item.items() if not key.startswith("_")}
        ),
        "ingested_at": datetime.now(timezone.utc),
    }
    for item in raw_jobs
]

bronze_schema = T.StructType(
    [
        T.StructField("source", T.StringType(), False),
        T.StructField("country_code", T.StringType(), False),
        T.StructField("external_id", T.StringType(), False),
        T.StructField("search_term", T.StringType(), False),
        T.StructField("search_location", T.StringType(), False),
        T.StructField("search_page", T.IntegerType(), False),
        T.StructField("payload_json", T.StringType(), False),
        T.StructField("ingested_at", T.TimestampType(), False),
    ]
)
bronze_df = spark.createDataFrame(bronze_rows, schema=bronze_schema)
(
    bronze_df.write.format("delta")
    .mode("append")
    .option("mergeSchema", "true")
    .saveAsTable(BRONZE_TABLE)
)

# COMMAND ----------


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(BeautifulSoup(value, "html.parser").get_text(" ").split())


def parse_created(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def currency_for_country(country: str) -> str | None:
    return {
        "gb": "GBP",
        "us": "USD",
        "ca": "CAD",
        "au": "AUD",
        "nz": "NZD",
        "de": "EUR",
        "fr": "EUR",
        "nl": "EUR",
        "at": "EUR",
    }.get(country)


def nested_display_name(item: dict[str, Any], field: str, fallback: str) -> str:
    value = item.get(field)
    if isinstance(value, dict):
        return str(value.get("display_name") or value.get("label") or fallback).strip()
    return fallback


def content_hash(item: dict[str, Any]) -> str:
    material = "|".join(
        str(value or "")
        for value in (
            item.get("title"),
            nested_display_name(item, "company", ""),
            nested_display_name(item, "location", ""),
            item.get("description"),
            item.get("redirect_url"),
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


normalised = []
for item in raw_jobs:
    clean_item = {key: value for key, value in item.items() if not key.startswith("_")}
    title = strip_html(str(item.get("title") or "Untitled role"))
    company = nested_display_name(item, "company", "Unknown company")
    location = nested_display_name(item, "location", COUNTRY.upper())
    description = strip_html(str(item.get("description") or ""))
    category = nested_display_name(item, "category", "")
    category_tag = ""
    if isinstance(item.get("category"), dict):
        category_tag = str(item["category"].get("tag") or "").strip()
    contract_type = str(item.get("contract_type") or "").strip()
    contract_time = str(item.get("contract_time") or "").strip()
    employment_type = "/".join(value for value in (contract_time, contract_type) if value) or None
    salary_min = item.get("salary_min")
    salary_max = item.get("salary_max")
    url = str(item.get("redirect_url") or "").strip()

    tags = sorted(
        {
            value
            for value in (category, category_tag, contract_type, contract_time)
            if value
        }
    )
    searchable_text = "\n".join(
        value
        for value in (
            title,
            company,
            location,
            category,
            employment_type or "",
            description,
        )
        if value
    )
    lower_searchable = searchable_text.lower()
    is_remote = any(
        phrase in lower_searchable
        for phrase in ("remote", "work from home", "home-based", "home based")
    )

    normalised.append(
        {
            "source": "adzuna",
            "country_code": COUNTRY,
            "external_id": str(item["id"]),
            "title": title,
            "company": company,
            "location": location,
            "category": category or None,
            "is_remote": is_remote,
            "employment_type": employment_type,
            "salary_min": int(float(salary_min)) if salary_min is not None else None,
            "salary_max": int(float(salary_max)) if salary_max is not None else None,
            "salary_currency": currency_for_country(COUNTRY) if salary_min is not None or salary_max is not None else None,
            "url": url,
            "description": description,
            "requirements": None,
            "tags": tags,
            "posted_at": parse_created(item.get("created")),
            "fetched_at": datetime.now(timezone.utc),
            "raw_payload": json.dumps(clean_item),
            "content_hash": content_hash(item),
            "searchable_text": searchable_text,
        }
    )

schema = T.StructType(
    [
        T.StructField("source", T.StringType(), False),
        T.StructField("country_code", T.StringType(), False),
        T.StructField("external_id", T.StringType(), False),
        T.StructField("title", T.StringType(), False),
        T.StructField("company", T.StringType(), False),
        T.StructField("location", T.StringType(), False),
        T.StructField("category", T.StringType(), True),
        T.StructField("is_remote", T.BooleanType(), False),
        T.StructField("employment_type", T.StringType(), True),
        T.StructField("salary_min", T.IntegerType(), True),
        T.StructField("salary_max", T.IntegerType(), True),
        T.StructField("salary_currency", T.StringType(), True),
        T.StructField("url", T.StringType(), False),
        T.StructField("description", T.StringType(), False),
        T.StructField("requirements", T.StringType(), True),
        T.StructField("tags", T.ArrayType(T.StringType()), False),
        T.StructField("posted_at", T.TimestampType(), True),
        T.StructField("fetched_at", T.TimestampType(), False),
        T.StructField("raw_payload", T.StringType(), False),
        T.StructField("content_hash", T.StringType(), False),
        T.StructField("searchable_text", T.StringType(), False),
    ]
)

jobs_df = spark.createDataFrame(normalised, schema=schema)

silver_df = (
    jobs_df
    .filter(F.length("description") > 20)
    .filter(F.length("url") > 0)
    .withColumn("title", F.trim(F.regexp_replace("title", r"\s+", " ")))
    .withColumn("company", F.trim(F.regexp_replace("company", r"\s+", " ")))
    .withColumn("location", F.trim(F.regexp_replace("location", r"\s+", " ")))
    .dropDuplicates(["source", "external_id"])
)

(
    silver_df.write.format("delta")
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable(SILVER_TABLE)
)

print(f"Silver rows: {silver_df.count()}")

# COMMAND ----------


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = " ".join((text or "").split())
    if not text:
        return []
    if len(text) <= size:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks


chunk_udf = F.udf(chunk_text, T.ArrayType(T.StringType()))
chunked_df = (
    silver_df
    .withColumn("chunks", chunk_udf("searchable_text"))
    .select("source", "external_id", F.posexplode("chunks").alias("chunk_index", "chunk_text"))
)

# Spark performs cleaning, deduplication and chunk expansion. The relatively small
# capstone batch is collected for model inference, then written with psycopg because
# vector inserts are more reliable than Spark JDBC writes against this Lakebase setup.
job_rows = [row.asDict(recursive=True) for row in silver_df.collect()]
chunk_rows = [row.asDict(recursive=True) for row in chunked_df.collect()]

# COMMAND ----------

with connection() as conn, conn.cursor() as cur:
    cur.execute(
        """
        INSERT INTO ingestion_runs (source, status, records_fetched)
        VALUES (%s, 'running', %s)
        RETURNING ingestion_run_id
        """,
        (f"adzuna:{COUNTRY}", len(raw_jobs)),
    )
    run_id = cur.fetchone()["ingestion_run_id"]

try:
    with connection() as conn, conn.cursor() as cur:
        for row in job_rows:
            cur.execute(
                """
                INSERT INTO job_postings (
                    source, country_code, external_id, title, company, location,
                    category, is_remote, employment_type, salary_min, salary_max,
                    salary_currency, url, description, requirements, tags,
                    posted_at, fetched_at, raw_payload, content_hash, is_active
                ) VALUES (
                    %(source)s, %(country_code)s, %(external_id)s, %(title)s,
                    %(company)s, %(location)s, %(category)s, %(is_remote)s,
                    %(employment_type)s, %(salary_min)s, %(salary_max)s,
                    %(salary_currency)s, %(url)s, %(description)s, %(requirements)s,
                    %(tags)s, %(posted_at)s, %(fetched_at)s, %(raw_payload)s::jsonb,
                    %(content_hash)s, TRUE
                )
                ON CONFLICT (source, external_id) DO UPDATE SET
                    country_code = EXCLUDED.country_code,
                    title = EXCLUDED.title,
                    company = EXCLUDED.company,
                    location = EXCLUDED.location,
                    category = EXCLUDED.category,
                    is_remote = EXCLUDED.is_remote,
                    employment_type = EXCLUDED.employment_type,
                    salary_min = EXCLUDED.salary_min,
                    salary_max = EXCLUDED.salary_max,
                    salary_currency = EXCLUDED.salary_currency,
                    url = EXCLUDED.url,
                    description = EXCLUDED.description,
                    requirements = EXCLUDED.requirements,
                    tags = EXCLUDED.tags,
                    posted_at = EXCLUDED.posted_at,
                    fetched_at = EXCLUDED.fetched_at,
                    raw_payload = EXCLUDED.raw_payload,
                    content_hash = EXCLUDED.content_hash,
                    is_active = TRUE
                """,
                row,
            )

    model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    texts = [row["chunk_text"] for row in chunk_rows]
    vectors = model.encode(
        texts,
        batch_size=32,
        normalize_embeddings=True,
        show_progress_bar=True,
    )

    with connection() as conn, conn.cursor() as cur:
        for row, vector in zip(chunk_rows, vectors):
            cur.execute(
                """
                INSERT INTO job_embeddings (
                    job_id, chunk_index, chunk_text, embedding, model_name
                )
                SELECT j.job_id, %s, %s, %s::vector, %s
                FROM job_postings j
                WHERE j.source = %s AND j.external_id = %s
                ON CONFLICT (job_id, chunk_index) DO UPDATE SET
                    chunk_text = EXCLUDED.chunk_text,
                    embedding = EXCLUDED.embedding,
                    model_name = EXCLUDED.model_name,
                    created_at = now()
                """,
                (
                    row["chunk_index"],
                    row["chunk_text"],
                    vector_literal(vector.tolist()),
                    EMBEDDING_MODEL_NAME,
                    row["source"],
                    row["external_id"],
                ),
            )

        cur.execute(
            """
            UPDATE ingestion_runs
            SET completed_at = now(), status = 'success',
                records_upserted = %s, chunks_embedded = %s
            WHERE ingestion_run_id = %s
            """,
            (len(job_rows), len(chunk_rows), run_id),
        )
    print(f"Upserted {len(job_rows)} jobs and {len(chunk_rows)} embedding chunks")
except Exception as exc:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ingestion_runs
            SET completed_at = now(), status = 'error', error_message = %s
            WHERE ingestion_run_id = %s
            """,
            (str(exc)[:2000], run_id),
        )
    raise
