"""FastAPI entry point for the university research-paper RAG system.

Run in development:
    uvicorn backend.main:app --reload --port 8000

Interactive docs:
    http://localhost:8000/docs
"""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.config import settings
from backend.app.deps import require_admin
from backend.app.routers import auth, chat, documents, histories, ingestion, users

app = FastAPI(
    title="University RAG API",
    version="0.2.0",
    description="RAG system over the university's research papers.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(histories.router)
app.include_router(documents.router)
app.include_router(users.router)
app.include_router(ingestion.router, dependencies=[Depends(require_admin)])


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}
