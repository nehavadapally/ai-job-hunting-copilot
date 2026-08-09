from __future__ import annotations

from functools import lru_cache
from typing import Iterable

import numpy as np
from sentence_transformers import SentenceTransformer

from config import settings


@lru_cache(maxsize=1)
def get_model() -> SentenceTransformer:
    return SentenceTransformer(settings.embedding_model)


def embed_texts(texts: Iterable[str]) -> list[list[float]]:
    values = [text.strip() for text in texts]
    if not values:
        return []
    vectors = get_model().encode(
        values,
        normalize_embeddings=True,
        show_progress_bar=False,
        convert_to_numpy=True,
    )
    return np.asarray(vectors, dtype=np.float32).tolist()


def embed_text(text: str) -> list[float]:
    if not text or not text.strip():
        raise ValueError("Text must not be empty.")
    return embed_texts([text])[0]


def vector_literal(vector: list[float]) -> str:
    """Return a pgvector-compatible literal."""
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"
