from __future__ import annotations

import os
from dotenv import load_dotenv
from openai import AsyncOpenAI
import tiktoken

load_dotenv()

EMBEDDING_MODEL = "text-embedding-3-small"
MAX_EMBEDDING_TOKENS = 1500

_openai_client: AsyncOpenAI | None = None
_encoding = tiktoken.get_encoding("cl100k_base")


def _get_client() -> AsyncOpenAI:
    global _openai_client
    if _openai_client is None:
        _openai_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    return _openai_client


async def close_embedding_client() -> None:
    global _openai_client
    if _openai_client is not None:
        await _openai_client.close()
        _openai_client = None


def _validate_token_length(text: str) -> None:
    tokens = _encoding.encode(text)
    if len(tokens) > MAX_EMBEDDING_TOKENS:
        raise ValueError(f"Text is too long ({len(tokens)} tokens). Maximum length is {MAX_EMBEDDING_TOKENS} tokens.")


async def embed_text(text: str) -> list[float]:
    """Generate a 1536-dim dense embedding asynchronously via OpenAI."""
    _validate_token_length(text)
    response = await _get_client().embeddings.create(
        input=text,
        model=EMBEDDING_MODEL,
    )
    return list(response.data[0].embedding)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Batch-generate dense embeddings in a single async OpenAI request."""
    if not texts:
        return []
    for item in texts:
        _validate_token_length(item)
    response = await _get_client().embeddings.create(
        input=texts,
        model=EMBEDDING_MODEL,
    )
    return [list(item.embedding) for item in response.data]
