from pydantic import BaseModel, Field

from typing import Optional

class Citation(BaseModel):
    source: str = Field(..., description="Filename of the source PDF.")
    page: int = Field(..., description="1-indexed page number the answer was drawn from.")
    image: Optional[str] = Field(None, description="Figure filename, served from /figures, when the source is a figure.")

class ChatRequest(BaseModel):
    query: str = Field(..., description="The medical question or prompt from the user.")
    session_id: Optional[str] = Field(None, description="The chat session ID")
    image: Optional[str] = Field(None, description="Base64 data URL of an image (e.g. an X-ray) attached to this turn for the vision LLM to analyze.")

class FeedbackRequest(BaseModel):
    run_id: str = Field(..., description="Trace id returned with the answer's citations event.")
    helpful: bool = Field(..., description="Thumbs up or thumbs down.")
    comment: Optional[str] = Field(None, description="Optional free text from the user.")
