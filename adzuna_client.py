"""Thin client for the Adzuna Jobs Search API."""
from __future__ import annotations

import base64
import os
import re
from typing import Any

import requests
from databricks.sdk import WorkspaceClient

_COUNTRY_RE = re.compile(r"^[a-z]{2}$")


def _decode_secret(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return base64.b64decode(raw).decode("utf-8")


def _workspace_secret(scope: str, key: str) -> str:
    secret = WorkspaceClient().secrets.get_secret(scope=scope, key=key)
    return _decode_secret(secret.value)


class AdzunaClient:
    """Call Adzuna with credentials from arguments, environment or secrets."""

    def __init__(
        self,
        *,
        app_id: str | None = None,
        app_key: str | None = None,
        country: str | None = None,
        base_url: str | None = None,
    ) -> None:
        scope = os.getenv("ADZUNA_SECRET_SCOPE", "adzuna")
        app_id_key = os.getenv("ADZUNA_APP_ID_SECRET_KEY", "app-id")
        app_key_key = os.getenv("ADZUNA_APP_KEY_SECRET_KEY", "app-key")

        self.app_id = app_id or os.getenv("ADZUNA_APP_ID")
        self.app_key = app_key or os.getenv("ADZUNA_APP_KEY")
        if not self.app_id:
            self.app_id = _workspace_secret(scope, app_id_key)
        if not self.app_key:
            self.app_key = _workspace_secret(scope, app_key_key)

        self.country = (country or os.getenv("ADZUNA_COUNTRY", "gb")).strip().lower()
        if not _COUNTRY_RE.fullmatch(self.country):
            raise ValueError("Adzuna country must be a two-letter code such as 'gb'.")

        self.base_url = (
            base_url or os.getenv("ADZUNA_API_BASE_URL", "https://api.adzuna.com/v1/api")
        ).rstrip("/")
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Databricks-Job-Hunting-Copilot/1.0 (educational capstone)",
                "Accept": "application/json",
            }
        )

    def search_jobs(
        self,
        *,
        what: str,
        where: str = "",
        page: int = 1,
        results_per_page: int = 20,
        sort_by: str = "date",
        salary_min: int | None = None,
        salary_max: int | None = None,
        what_exclude: str = "",
        full_time: bool | None = None,
        permanent: bool | None = None,
    ) -> dict[str, Any]:
        """Return one page of Adzuna job-search results and response metadata."""
        what = what.strip()
        if not what:
            raise ValueError("A non-empty Adzuna 'what' search term is required.")

        page = max(1, int(page))
        results_per_page = max(1, min(int(results_per_page), 50))
        params: dict[str, Any] = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "results_per_page": results_per_page,
            "what": what,
            "sort_by": sort_by,
            "content-type": "application/json",
        }
        if where.strip():
            params["where"] = where.strip()
        if what_exclude.strip():
            params["what_exclude"] = what_exclude.strip()
        if salary_min is not None:
            params["salary_min"] = int(salary_min)
        if salary_max is not None:
            params["salary_max"] = int(salary_max)
        if full_time is not None:
            params["full_time"] = int(bool(full_time))
        if permanent is not None:
            params["permanent"] = int(bool(permanent))

        url = f"{self.base_url}/jobs/{self.country}/search/{page}"
        response = self.session.get(url, params=params, timeout=45)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Adzuna returned an unexpected response structure.")
        results = payload.get("results") or []
        if not isinstance(results, list):
            raise ValueError("Adzuna response field 'results' is not a list.")
        return {
            "count": int(payload.get("count") or 0),
            "mean": payload.get("mean"),
            "results": [item for item in results if isinstance(item, dict)],
        }
