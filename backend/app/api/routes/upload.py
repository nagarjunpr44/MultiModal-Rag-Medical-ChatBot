from pathlib import Path
import shutil

from fastapi import APIRouter, UploadFile, File, HTTPException

from app.core.config import settings
from app.core.logging import get_logger

router = APIRouter()
log = get_logger()


@router.post("/upload")
def upload_document(file: UploadFile = File(...)):
    """Accept a PDF and index it.

    Off by default: anyone who can upload can put text into the knowledge base, and that text reaches
    the prompt. Until Phase 5 adds auth + an admin role, ingest with `python -m scripts.ingest_data`.
    Sync on purpose: ingestion blocks, so FastAPI runs it in its threadpool.
    """
    if not settings.ALLOW_UPLOADS:
        raise HTTPException(status_code=403, detail="Uploads are disabled. Ingest with scripts.ingest_data.")

    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are currently supported.")

    # Imported here, not at module load: Docling is the heaviest import in the app, and the API only
    # needs it when uploads are actually enabled.
    from app.rag.ingest import ingest_file

    # .name strips any client-supplied directories (e.g. "../../x.pdf")
    file_path = settings.raw_dir / Path(file.filename).name

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        result = ingest_file(file_path)  # same incremental path as the CLI: unchanged files are skipped
        return {"status": "success", **result}

    except Exception:
        # Details go to the log; the client gets a generic message rather than a stack trace fragment
        log.exception("upload_failed", filename=file.filename)
        raise HTTPException(status_code=500, detail="Ingestion failed. Check the server log.")
