from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.document import Document
from app.schemas.session import DocumentResponse

router = APIRouter()


@router.get("/documents", response_model=list[DocumentResponse])
def list_documents(db: Session = Depends(get_db)):
    """What the assistant can answer from. Shown in the UI so nobody asks about a book that isn't indexed."""
    return db.query(Document).filter(Document.status == "indexed").order_by(Document.filename).all()
