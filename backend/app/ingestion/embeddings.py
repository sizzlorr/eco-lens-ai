"""Gemini embedding client with mandatory Python L2 normalization (768-dim)."""

import asyncio
import math
from collections.abc import Sequence
from typing import Protocol

from google import genai
from google.genai import types as genai_types

from app.core.config import Settings

_EMBED_BATCH_SIZE = 32


def l2_normalize(vector: Sequence[float]) -> list[float]:
    """L2-normalize an embedding vector in Python prior to pgvector storage/query."""
    if not vector:
        raise ValueError("Cannot L2-normalize an empty embedding vector")
    norm = math.sqrt(sum(float(x) * float(x) for x in vector))
    if norm == 0.0:
        raise ValueError("Cannot L2-normalize a zero-norm embedding vector")
    return [float(x) / norm for x in vector]


class EmbeddingClient(Protocol):
    """Protocol for asymmetric document and query embedding providers."""

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed document chunks using RETRIEVAL_DOCUMENT task type."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """Embed a user search query using RETRIEVAL_QUERY task type."""
        ...


class GeminiEmbeddingClient:
    """Google Gemini `gemini-embedding-001` client (768-dim, L2-normalized)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self._settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is required to generate document embeddings")

        client = genai.Client(api_key=self._settings.gemini_api_key)
        config = genai_types.EmbedContentConfig(
            task_type="RETRIEVAL_DOCUMENT",
            output_dimensionality=self._settings.gemini_embedding_dim,
        )
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH_SIZE):
            batch = texts[start : start + _EMBED_BATCH_SIZE]
            batch_contents = [
                genai_types.Content(parts=[genai_types.Part.from_text(text=item)]) for item in batch
            ]
            response = await asyncio.wait_for(
                client.aio.models.embed_content(
                    model=self._settings.gemini_embedding_model,
                    contents=batch_contents,
                    config=config,
                ),
                timeout=self._settings.llm_timeout_seconds,
            )
            embeddings = getattr(response, "embeddings", None) or []
            for item in embeddings:
                vectors.append(l2_normalize(item.values))

        if len(vectors) != len(texts):
            raise RuntimeError(
                f"Embedding count mismatch: expected {len(texts)}, got {len(vectors)}"
            )
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        if not self._settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is required to generate query embeddings")

        client = genai.Client(api_key=self._settings.gemini_api_key)
        config = genai_types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=self._settings.gemini_embedding_dim,
        )
        response = await asyncio.wait_for(
            client.aio.models.embed_content(
                model=self._settings.gemini_embedding_model,
                contents=text,
                config=config,
            ),
            timeout=self._settings.llm_timeout_seconds,
        )
        embeddings = getattr(response, "embeddings", None) or []
        if not embeddings:
            raise RuntimeError("Gemini embedding API returned no vector for query")
        return l2_normalize(embeddings[0].values)
