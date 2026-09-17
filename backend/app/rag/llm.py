"""Groq chat models, with automatic fallback to the backup account.

Groq's rate limit is per key *and* per model, so the small rewrite model has its own budget and
never eats into the answering model's 8,000 tokens/min.
"""
from functools import cache

from langchain_groq import ChatGroq

from app.core.config import settings

ANSWER_MODEL = "qwen/qwen3.8-27b"  # vision-capable; qwen3.6 was retired
REWRITE_MODEL = "openai/gpt-oss-20b"  # small and fast: query rewriting is a mechanical task
ANSWER_MAX_TOKENS = 1024  # longest stored answer is ~900 tokens; the limiter counts requested tokens up front


def _groq(model: str, max_tokens: int, api_key: str, max_retries: int) -> ChatGroq:
    extra = {}
    # qwen emits chain-of-thought unless this is off; gpt-oss rejects "none" (low/medium/high only)
    if model.startswith("qwen/"):
        extra["reasoning_effort"] = "none"
    return ChatGroq(
        model=model,
        api_key=api_key,
        temperature=0,
        max_tokens=max_tokens,
        timeout=60,  # the SDK default is no timeout, which would pin a threadpool worker forever
        max_retries=max_retries,
        **extra,
    )


@cache
def chat_model(model: str, max_tokens: int):
    """A chat model that fails over to the second Groq account on any error (429s included)."""
    if settings.GROQ_API_KEY2:
        # Primary retries nothing, so a rate limit switches accounts immediately rather than backing off.
        return _groq(model, max_tokens, settings.GROQ_API_KEY, max_retries=0).with_fallbacks(
            [_groq(model, max_tokens, settings.GROQ_API_KEY2, max_retries=2)]
        )
    return _groq(model, max_tokens, settings.GROQ_API_KEY, max_retries=2)
