from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.db.database import Base


class Document(Base):
    """Registry of ingested files: the source of truth for what should be in the index.

    The Qdrant collection is derived data - it can always be rebuilt from data/raw + data/parsed.
    """
    __tablename__ = "documents"

    document_key = Column(String, primary_key=True, index=True)  # filename; a new version replaces its chunks
    filename = Column(String)
    content_sha256 = Column(String)  # unchanged hash + unchanged pipeline_version = nothing to do
    pipeline_version = Column(Integer)
    status = Column(String, default="queued")  # queued | parsing | indexing | indexed | failed
    page_count = Column(Integer)
    chunk_count = Column(Integer)
    error = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
