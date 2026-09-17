from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
import uvicorn

from app.api.routes import chat, upload, sessions
from app.db.database import engine, Base

# Create DB tables (models are registered by the route imports above)
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # In production, replace with specific origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API Routers
app.include_router(chat.router, prefix="/api")
app.include_router(upload.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")

# Serve source PDFs so citations can deep-link to a specific page (#page=N)
app.mount("/documents", StaticFiles(directory=settings.raw_dir), name="documents")

# Figures cropped at ingest, served by content hash so a cited figure can be shown next to the answer
settings.figures_dir.mkdir(parents=True, exist_ok=True)
app.mount("/figures", StaticFiles(directory=settings.figures_dir), name="figures")

@app.get("/health")
async def health_check():
    return {"status": "healthy", "project": settings.PROJECT_NAME}

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
