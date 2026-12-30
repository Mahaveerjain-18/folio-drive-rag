import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, ConfigDict, Field
from requests.exceptions import RequestException

from connectors import drive
from embedding.ollama import ModelError, Ollama
from processing.documents import LIMIT
from search.library import Library

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "api" / "static"
load_dotenv(ROOT / ".env")
app = FastAPI(title="Folio", version="1.0", description="Local document Q&A")
library = Library(os.getenv("DATA_DIR", ROOT / "data"), Ollama())


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=1, max_length=1500)
    top_k: int = Field(default=4, ge=1, le=8)
    doc_ids: list[str] = Field(default_factory=list, max_length=500)
    source: Literal["gdrive", "sample", "upload"] | None = None


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and origin != str(request.base_url).rstrip("/"):
        return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
    return await call_next(request)


@app.exception_handler(ModelError)
async def unavailable(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "drive_configured": drive.configured(),
        "chat_model": library.model.chat,
        "embedding_model": library.model.model,
    }


@app.get("/documents")
def documents():
    return library.documents()


@app.post("/sync-drive")
def sync_drive():
    """Mirror direct children of the configured folder, preserving uploads and samples."""
    if not drive.configured():
        raise HTTPException(
            503, "Set GOOGLE_APPLICATION_CREDENTIALS and DRIVE_FOLDER_ID in .env and restart."
        )
    try:
        with drive.connect() as client:
            return library.sync(client.list_files, client.download, mirror=True)
    except (RequestException, GoogleAuthError, OSError, ValueError) as e:
        raise HTTPException(
            502, "Drive sync failed. Check the key, folder ID and sharing permissions."
        ) from e


@app.post("/samples")
def samples():
    return library.local(
        [(p.name, p.read_bytes()) for p in sorted((ROOT / "samples").glob("*.txt"))], "sample"
    )


@app.post("/upload")
def upload(file: UploadFile):
    try:
        return library.local([(file.filename or "", file.file.read(LIMIT + 1))])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.delete("/documents")
def remove(doc_id: str):
    if not library.remove(doc_id):
        raise HTTPException(404, "Document not found.")
    return {"removed": doc_id}


@app.post("/ask")
def ask(body: Question):
    return library.ask(body.query, body.top_k, body.doc_ids, body.source)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
