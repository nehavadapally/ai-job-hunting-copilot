from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    embedding_model: str = os.getenv(
        "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    )
    embedding_dimension: int = int(os.getenv("EMBEDDING_DIMENSION", "384"))
    stale_application_days: int = int(os.getenv("STALE_APPLICATION_DAYS", "14"))


settings = Settings()
