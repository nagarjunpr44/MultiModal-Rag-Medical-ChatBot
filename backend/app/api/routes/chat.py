import json

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.chat import ChatMessage
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.rag_service import rag_service

router = APIRouter()

# Sync handlers on purpose: retrieval and the LLM call block, so FastAPI runs them in its threadpool
# instead of stalling the event loop.

@router.post("/chat", response_model=ChatResponse)
def chat_endpoint(request: ChatRequest):
    """
    Receives a medical query, passes it to the LangChain RAG service,
    and returns the grounded answer.
    """
    try:
        answer, citations = rag_service.get_answer(question=request.query)
        return ChatResponse(response=answer, citations=citations)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/chat/stream")
def chat_stream_endpoint(request: ChatRequest, db: Session = Depends(get_db)):
    """
    Receives a medical query and returns a Server-Sent Events (SSE) stream: one
    `{"content"}` event per token, then exactly one `{"citations"}` event.
    User and assistant messages are persisted to the session when one is given.
    """
    history = []
    if request.session_id:
        history = [
            (m.role, m.content)
            for m in db.query(ChatMessage)
            .filter(ChatMessage.session_id == request.session_id)
            .order_by(ChatMessage.created_at)
        ]
        db.add(ChatMessage(session_id=request.session_id, role="user", content=request.query))
        db.commit()

    try:
        tokens, citations = rag_service.stream_answer(question=request.query, history=history, image=request.image)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    def event_stream():
        answer = []
        for token in tokens:
            answer.append(token)
            yield f"data: {json.dumps({'content': token})}\n\n"
        yield f"data: {json.dumps({'citations': citations})}\n\n"

        if request.session_id:
            db.add(ChatMessage(session_id=request.session_id, role="assistant", content="".join(answer), citations=json.dumps(citations)))
            db.commit()

    return StreamingResponse(event_stream(), media_type="text/event-stream")
