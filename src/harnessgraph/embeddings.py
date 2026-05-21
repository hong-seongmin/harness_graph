from __future__ import annotations

import os
from typing import Protocol


class EmbeddingProvider(Protocol):
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        ...

    def embed_query(self, text: str) -> list[float]:
        ...


class EmbeddingProviderUnavailableError(RuntimeError):
    pass


class OpenAIEmbeddingProvider:
    def __init__(self, *, model: str = "text-embedding-3-small", dimension: int = 1536, api_key: str | None = None) -> None:
        if not (api_key or os.environ.get("OPENAI_API_KEY")):
            raise EmbeddingProviderUnavailableError("OPENAI_API_KEY is required for OpenAI embeddings.")
        from langchain_openai import OpenAIEmbeddings

        self.dimension = dimension
        self.provider_name = "openai"
        self.model = model
        if api_key:
            from pydantic import SecretStr

            self._embeddings = OpenAIEmbeddings(model=model, api_key=SecretStr(api_key))
        else:
            self._embeddings = OpenAIEmbeddings(model=model)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embeddings.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embeddings.embed_query(text)


def create_embedding_provider(
    provider_name: str | None = None,
    *,
    dimension: int | None = None,
    openai_model: str | None = None,
) -> EmbeddingProvider:
    provider = (provider_name or os.environ.get("HARNESSGRAPH_EMBEDDING_PROVIDER") or "").strip().lower()
    if not provider:
        provider = "openai"

    if provider == "openai":
        return OpenAIEmbeddingProvider(
            model=openai_model or os.environ.get("HARNESSGRAPH_OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
            dimension=dimension or int(os.environ.get("HARNESSGRAPH_OPENAI_EMBEDDING_DIM", "1536")),
        )
    raise ValueError(f"Unsupported embedding provider: {provider_name}")
