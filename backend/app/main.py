import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.routes import chat, documents, sessions, upload
from app.core.config import settings
from app.core.limits import limiter
from app.core.logging import configure as configure_logging, get_logger, new_request_id
from app.db.database import Base, engine, ensure_columns

# Create DB tables (models are registered by the route imports above), then add any column a model
# gained since this database was created
Base.metadata.create_all(bind=engine)
ensure_columns()

configure_logging()
log = get_logger()

app = FastAPI(title=settings.PROJECT_NAME, openapi_url=f"{settings.API_V1_STR}/openapi.json")

# Per-IP limits (app/core/limits.py). Groq's budget is the real ceiling; this stops one client burning it.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Behind the nginx proxy the SPA is same-origin and this is unused; it stays for `npm run dev` on :5173.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """One line per request, carrying an id that every log line from this turn shares."""
    rid = new_request_id()
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("request_failed", method=request.method, path=request.url.path,
                      ms=round((time.perf_counter() - started) * 1000))
        return JSONResponse({"detail": "Internal error", "request_id": rid}, status_code=500)
    log.info("request", method=request.method, path=request.url.path, status=response.status_code,
             ms=round((time.perf_counter() - started) * 1000))
    response.headers["X-Request-ID"] = rid  # so a user can quote it when something looks wrong
    return response


app.include_router(chat.router, prefix="/api")
app.include_router(upload.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")
app.include_router(documents.router, prefix="/api")

# Serve source PDFs so citations can deep-link to a specific page (#page=N)
app.mount("/documents", StaticFiles(directory=settings.raw_dir), name="documents")

# Figures cropped at ingest, served by content hash so a cited figure can be shown next to the answer
settings.figures_dir.mkdir(parents=True, exist_ok=True)
app.mount("/figures", StaticFiles(directory=settings.figures_dir), name="figures")

# Images users attached to a question, so reloading a conversation shows them again
settings.uploads_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.uploads_dir), name="uploads")


@app.get("/api/config")
async def client_config():
    """What the UI needs to know before it renders: which optional features this deployment turned on."""
    return {"uploads_enabled": settings.ALLOW_UPLOADS, "feedback_enabled": bool(settings.LANGSMITH_API_KEY)}


@app.get("/health")
async def health_check():
    """Liveness: the process is up. Cheap enough for a load balancer to poll."""
    return {"status": "healthy", "project": settings.PROJECT_NAME}


@app.get("/ready")
def readiness_check():
    """Readiness: can this instance actually answer? Checks the things an answer depends on.

    Sync def on purpose: both checks block, so FastAPI runs this in its threadpool.
    """
    from sqlalchemy import text

    from app.rag import index

    checks = {}
    try:
        count = index.client().count(index.COLLECTION).count
        checks["index"] = {"ok": count > 0, "chunks": count}
    except Exception as exc:
        checks["index"] = {"ok": False, "error": str(exc)[:200]}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = {"ok": True}
    except Exception as exc:
        checks["database"] = {"ok": False, "error": str(exc)[:200]}

    ready = all(c["ok"] for c in checks.values())
    return JSONResponse({"ready": ready, "checks": checks}, status_code=200 if ready else 503)


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
