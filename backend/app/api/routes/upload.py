from pathlib import Path
import shutil

from fastapi import APIRouter, UploadFile, File, HTTPException

from app.core.config import settings
from app.services.document_processor import document_processor

router = APIRouter()

@router.post("/upload")
def upload_document(file: UploadFile = File(...)):
    """
    Accepts a medical PDF file, saves it to the raw documents dir, and processes it into the Vector DB.
    Sync on purpose: ingestion blocks, so it runs in FastAPI's threadpool.
    """
    if not file.filename.endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are currently supported.")

    # .name strips any client-supplied directories (e.g. "../../x.pdf")
    file_path = settings.raw_dir / Path(file.filename).name

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        document_processor.process_pdf(str(file_path))

        return {"status": "success", "message": f"Successfully processed and ingested {file.filename}"}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
