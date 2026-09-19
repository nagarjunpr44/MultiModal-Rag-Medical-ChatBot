"""Structured logging: one JSON line per event, with a request id threaded through it.

Answers a question the old print() statements couldn't: "this user got a bad answer at 14:02 — what did
retrieval return, how long did it take, which model answered?" Every line from one request carries the
same request_id, so the whole turn can be pulled out of the log.

Console-friendly colours in dev, JSON in production (LOG_JSON=true).
"""
import logging
import sys
import uuid
from contextvars import ContextVar

import structlog

from app.core.config import settings

# Follows the request through async code and into any function that logs, without passing it around
request_id: ContextVar[str] = ContextVar("request_id", default="")


def add_request_id(logger, method_name, event_dict):
    rid = request_id.get()
    if rid:
        event_dict["request_id"] = rid
    return event_dict


def configure() -> None:
    renderer = structlog.processors.JSONRenderer() if settings.LOG_JSON else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            add_request_id,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=True,
    )
    # uvicorn and libraries log through stdlib; send that to the same stream so nothing is lost
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=logging.INFO)
    # httpx logs every outbound call (Groq, Qdrant, Hugging Face); our own request line already
    # carries the timing, so those would only bury it
    logging.getLogger("httpx").setLevel(logging.WARNING)


def new_request_id() -> str:
    rid = uuid.uuid4().hex[:12]
    request_id.set(rid)
    return rid


get_logger = structlog.get_logger
