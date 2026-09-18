"""Groq chat models, with automatic fallback to the backup account.

Groq's rate limit is per key *and* per model, so the small rewrite model has its own budget and
never eats into the answering model's 8,000 tokens/min.
"""
from functools import cache

from langchain_groq import ChatGroq

from app.core.config import settings

ANSWER_MODEL = "qwen/qwen3.8-27b"  # vision-capable; qwen3.6 was retired
# Groq's on-demand tier allows 1,000 OUTPUT tokens/min per key, and rejects a request whose requested
# max_tokens exceeds what is left in the window. Asking for 1024 therefore failed as soon as any budget
# had been used. 700 fits more answers into a minute and still covers a long reply.
# Measured 2026-09-18: the two account keys have separate budgets, so the fallback doubles capacity.
ANSWER_MAX_TOKENS = 700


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
