import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

PDF = "application/pdf"
DOC = "application/vnd.google-apps.document"
TXT = "text/plain"
LIMIT = 15 * 1024 * 1024


@dataclass(frozen=True)
class Document:
    doc_id: str
    file_name: str
    mime: str
    version: str
    source: str


def local_file(name: str, raw: bytes, source: str = "upload") -> Document:
    name = Path(name).name.strip()
    mime = {".pdf": PDF, ".txt": TXT}.get(Path(name).suffix.lower())
    if not mime:
        raise ValueError("Choose a PDF or TXT file.")
    return Document(f"{source}:{name}", name, mime, hashlib.sha256(raw).hexdigest(), source)


def chunks(raw: bytes, mime: str, size=1100, overlap=160):
    """Yield (one-based PDF page or None, text), keeping nearby sentences together."""
    if len(raw) > LIMIT:
        raise ValueError("File exceeds the 15 MB limit.")
    if mime == PDF:
        reader = PdfReader(io.BytesIO(raw))
        pages = ((i, p.extract_text() or "") for i, p in enumerate(reader.pages, 1))
    else:
        pages = [(None, raw.decode("utf-8-sig"))]
    for page, text in pages:
        text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"[^\S\n]+", " ", text.replace("\x00", ""))
        text = re.sub(r" *\n(?: *\n)+ *", "\n\n", text).strip()
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                for sep in ("\n\n", "\n", ". ", "? ", "! ", " "):
                    cut = text.rfind(sep, start + size // 2, end)
                    if cut >= 0:
                        end = cut + len(sep)
                        break
            part = text[start:end].strip()
            if part:
                yield page, part
            if end == len(text):
                break
            start = end - overlap
            boundary = text.find(" ", start, end)
            if boundary >= 0:
                start = boundary + 1
