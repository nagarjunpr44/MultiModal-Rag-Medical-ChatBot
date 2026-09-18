import json

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.chat import ChatMessage
from app.rag import images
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
    # Validate and store an attached image before anything else touches it (EXIF is stripped here)
    stored_image = None
    if request.image:
        try:
            stored_image = images.store_data_url(request.image)
        except images.ImageRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    history = []
    if request.session_id:
        history = [
            (m.role, m.content)
            for m in db.query(ChatMessage)
            .filter(ChatMessage.session_id == request.session_id)
            .order_by(ChatMessage.created_at)
        ]
        db.add(ChatMessage(session_id=request.session_id, role="user", content=request.query, image=stored_image))
        db.commit()

    def event_stream():
        answer, citations = [], []
        try:
            # Citations are known only once the answer is written: they come from its [n] markers
            # Send the re-encoded copy, never the bytes the client supplied
            image = images.as_data_url(stored_image) if stored_image else None
            for kind, payload in rag_service.stream_answer(question=request.query, history=history, image=image):
                if kind == "content":
                    answer.append(payload)
                    yield f"data: {json.dumps({'content': payload})}\n\n"
                else:
                    citations = payload
                    yield f"data: {json.dumps({'citations': citations})}\n\n"
        except Exception as exc:
            # The response is already a 200 by now, so failures have to travel as an event
            print(f"stream failed: {exc}")
            yield f"data: {json.dumps({'error': 'Generation failed. Please try again.'})}\n\n"
            return  # leave the turn unsaved rather than storing half an answer

        if request.session_id:
            db.add(ChatMessage(session_id=request.session_id, role="assistant", content="".join(answer), citations=json.dumps(citations)))
            db.commit()

    return StreamingResponse(event_stream(), media_type="text/event-stream")
