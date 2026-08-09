from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_reference_style_structure():
    expected = [
        "adzuna_client.py",
        "dashboard/app.py",
        "dashboard/app.yaml",
        "dashboard/lakebase.py",
        "mcp_server/job_mcp_server.py",
        "mcp_server/job_broker.py",
        "mcp_server/app.yaml",
        "mcp_server/lakebase.py",
        "notebooks/ingest_job_postings_embeddings.py",
        "resources/ingest_job_postings_embeddings_job.yml",
        "databricks.yml",
        "setup_secrets.py",
    ]
    for relative in expected:
        assert (ROOT / relative).exists(), relative


def test_notebook_contains_required_pipeline_steps():
    text = (ROOT / "notebooks/ingest_job_postings_embeddings.py").read_text()
    assert "spark.createDataFrame" in text
    assert "posexplode" in text
    assert "SentenceTransformer" in text
    assert "Adzuna" in text
    assert "app_id" in text
    assert "app_key" in text
    assert "job_embeddings" in text
    assert "adzuna_bronze" in text


def test_secrets_are_referenced_not_hardcoded():
    text = (ROOT / "setup_secrets.py").read_text()
    assert 'ADZUNA_SCOPE = "adzuna"' in text
    assert 'ADZUNA_APP_ID_KEY = "app-id"' in text
    assert 'ADZUNA_APP_KEY_KEY = "app-key"' in text
    assert "getpass.getpass" in text
