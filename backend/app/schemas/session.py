import json
from datetime import datetime
from typing import List

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.chat import Citation


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    created_at: datetime
    citations: List[Citation] = []
    image: str | None = None  # stored upload filename; the UI loads it from /uploads

    @field_validator("citations", mode="before")
    @classmethod
    def parse_citations(cls, v):
        # Stored as a JSON string on the model; empty/NULL means no citations.
        if not v:
            return []
        if isinstance(v, str):
            return json.loads(v)
        return v


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime


class SessionCreateRequest(BaseModel):
    title: str = "New Chat"


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_key: str
    filename: str
    page_count: int | None = None
    chunk_count: int | None = None
    updated_at: datetime
