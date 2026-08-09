"""Focused tests for MCP profile-aware job search and match explanation."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SERVICES_PATH = ROOT / "mcp_server" / "services.py"


def load_services():
    fake_embeddings = types.ModuleType("embeddings")
    fake_embeddings.embed_text = lambda text: [1.0, 0.0]
    fake_embeddings.vector_literal = lambda vector: "[1,0]"

    def embed_texts(texts):
        values = list(texts)
        vectors = [[1.0, 0.0]]
        for value in values[1:]:
            if "data analyst" in value.lower():
                vectors.append([0.98, 0.02])
            else:
                vectors.append([0.0, 1.0])
        return vectors

    fake_embeddings.embed_texts = embed_texts

    fake_repositories = types.ModuleType("repositories")
    fake_repositories.ApplicationRepository = object
    fake_repositories.JobRepository = object
    fake_repositories.UserRepository = object

    sys.modules["embeddings"] = fake_embeddings
    sys.modules["repositories"] = fake_repositories

    spec = importlib.util.spec_from_file_location("mcp_services_under_test", SERVICES_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def profile():
    return {
        "headline": "Data Analyst",
        "target_roles": ["Data Analyst"],
        "skills": ["Python", "SQL", "Power BI"],
        "preferred_locations": ["London"],
        "remote_preference": "any",
        "salary_min": 40000,
        "salary_currency": "GBP",
        "years_experience": 3,
    }


def jobs():
    return [
        {
            "job_id": "job-1",
            "title": "Data Analyst",
            "company": "Example Analytics",
            "location": "London",
            "description": "Use Python, SQL and Power BI. Two years of experience required.",
            "requirements": ["Python", "SQL", "Power BI"],
            "tags": [],
            "category": "Analytics",
            "is_remote": False,
            "salary_min": 45000,
            "salary_max": 55000,
            "salary_currency": "GBP",
            "url": "https://example.com/job-1",
            "semantic_score": 0.90,
        },
        {
            "job_id": "job-2",
            "title": "Sales Manager",
            "company": "Example Sales",
            "location": "Manchester",
            "description": "Lead a field sales team.",
            "requirements": ["Sales management"],
            "tags": [],
            "category": "Sales",
            "is_remote": False,
            "salary_min": 25000,
            "salary_max": 30000,
            "salary_currency": "GBP",
            "url": "https://example.com/job-2",
            "semantic_score": 0.55,
        },
    ]


def test_search_filters_clear_profile_conflicts():
    services = load_services()

    class UserRepo:
        @staticmethod
        def get_profile(user_id):
            return profile()

    class JobRepo:
        @staticmethod
        def search(*args, **kwargs):
            return jobs()

    services.UserRepository = UserRepo
    services.JobRepository = JobRepo

    result = services.JobService.search_jobs(
        "user-1",
        "Find data analyst jobs",
        top_k=5,
    )

    assert result["candidate_count"] == 2
    assert result["filtered_out_count"] == 1
    assert result["profile_filter_applied"] is True
    assert result["count"] == 1
    assert result["jobs"][0]["job_id"] == "job-1"
    assert result["jobs"][0]["profile_match"]["passes_profile_filters"] is True


def test_explain_match_uses_profile_and_posting_evidence():
    services = load_services()

    class UserRepo:
        @staticmethod
        def get_profile(user_id):
            return profile()

    class JobRepo:
        @staticmethod
        def get(job_id):
            return jobs()[0]

    services.UserRepository = UserRepo
    services.JobRepository = JobRepo

    result = services.JobService.explain_match("user-1", "job-1")
    match = result["profile_match"]

    assert result["job"]["title"] == "Data Analyst"
    assert match["overall_score"] > 0
    assert "Python" in match["matched_skills"]
    assert match["criteria"]["location"]["status"] == "match"
    assert match["criteria"]["salary"]["status"] == "match"
    assert match["why_matches"]
