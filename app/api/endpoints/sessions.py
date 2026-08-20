import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import desc
from typing import List
from pydantic import BaseModel, field_validator
from datetime import datetime

from app.data.database import get_db
from app.models.db_models import ChatSession, ChatMessage
from app.models.chat import Citation

router = APIRouter()

# Pydantic models for responses
class MessageResponse(BaseModel):
    id: str
    role: str
    content: str
    created_at: datetime
    citations: List[Citation] = []

    @field_validator("citations", mode="before")
    @classmethod
    def parse_citations(cls, v):
        # Stored as a JSON string on the model; empty/NULL means no citations.
        if not v:
            return []
        if isinstance(v, str):
            return json.loads(v)
        return v

    class Config:
        from_attributes = True

class SessionResponse(BaseModel):
    id: str
    title: str
    created_at: datetime
    class Config:
        from_attributes = True

class SessionCreateRequest(BaseModel):
    title: str = "New Chat"

@router.post("/sessions", response_model=SessionResponse)
def create_session(request: SessionCreateRequest, db: Session = Depends(get_db)):
    new_session = ChatSession(title=request.title)
    db.add(new_session)
    db.commit()
    db.refresh(new_session)
    return new_session

@router.get("/sessions", response_model=List[SessionResponse])
def get_sessions(db: Session = Depends(get_db)):
    sessions = db.query(ChatSession).order_by(desc(ChatSession.created_at)).all()
    return sessions

@router.get("/sessions/{session_id}/messages", response_model=List[MessageResponse])
def get_session_messages(session_id: str, db: Session = Depends(get_db)):
    db_session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    return db_session.messages

@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)):
    db_session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    db.delete(db_session)
    db.commit()
    return {"status": "success"}
