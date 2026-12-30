from contextlib import nullcontext
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient
from requests.exceptions import HTTPError

from api import main
from connectors.drive import Drive
from embedding.ollama import UNKNOWN, ModelError, Ollama
from processing.documents import DOC, PDF, TXT, Document, chunks
from search.library import Library


class FakeModel:
    model = "test"
    chat = "test"
    calls = 0

    def embed(self, texts, query=False):
        return np.array(
            [[1, 0] if "refund" in s.lower() else [0, 1] for s in texts], dtype="float32"
        )

    def answer(self, query, hits):
        self.calls += 1
        return hits[0]["chunk_text"], hits[:1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "library", Library(tmp_path, FakeModel()))
    monkeypatch.delenv("DRIVE_FOLDER_ID", raising=False)
    return TestClient(main.app)


def test_chunk_boundaries_and_normalization():
    raw = b"hello\x00   world\r\n\r\n" + b"word " * 700 + b"end"
    parts = list(chunks(raw, TXT))
    assert parts[0][1].startswith("hello world\n\n")
    assert parts[-1][1].endswith("end")
    assert len(parts) > 3 and all(len(t) <= 1100 for _, t in parts)
    assert list(chunks(b"  ", TXT)) == []


def test_drive_paging_and_downloads():
    session = Mock()

    def response(body):
        r = MagicMock()
        r.json.return_value = body
        return r

    def item(i, mime):
        return {"id": str(i), "name": str(i), "version": "1", "mimeType": mime}

    media = response({})
    media.__enter__.return_value.iter_content.return_value = [b"foo", b"bar"]
    session.get.side_effect = [
        response({"mimeType": "application/vnd.google-apps.folder"}),
        response({"files": [item(1, DOC)], "nextPageToken": "next"}),
        response({"files": [item(2, PDF), item(3, TXT)]}),
        media,
        media,
        media,
    ]
    drive = Drive(session, "folder")
    files = list(drive.list_files())
    assert [d.mime for d in files] == [DOC, PDF, TXT]
    assert all(drive.download(d) == b"foobar" for d in files)
    calls = session.get.call_args_list
    assert calls[2].kwargs["params"]["pageToken"] == "next"
    assert calls[3].args[0].endswith("/1/export")
    assert calls[3].kwargs["params"]["mimeType"] == TXT
    assert calls[4].kwargs["params"]["alt"] == "media"


def test_sync_and_ask(client, monkeypatch):
    assert client.post("/sync-drive").status_code == 503
    drive = Mock()
    doc = Document("a", "Policy", DOC, "1", "gdrive")
    drive.list_files.return_value = [doc]
    drive.download.return_value = b"Refund in 10 days."
    monkeypatch.setattr(main.drive, "configured", lambda: True)
    monkeypatch.setattr(main.drive, "connect", lambda: nullcontext(drive))
    assert client.post("/sync-drive").json()["indexed"] == 1
    assert client.post("/sync-drive").json()["unchanged"] == 1
    drive.download.assert_called_once()
    client.post("/upload", files={"file": ("hr.txt", b"Vacation.")})

    def ask(**filters):
        return client.post("/ask", json={"query": "refund?", **filters}).json()

    assert ask()["sources"] == ["Policy"]
    assert ask()["citations"][0]["doc_id"] == "a"
    assert main.library.model.calls == 1
    assert ask(source="upload")["sources"] == ["hr.txt"]
    assert ask(doc_ids=["missing"])["answer"] == UNKNOWN
    drive.list_files.return_value = [Document("a", "Policy", DOC, "2", "gdrive")]
    drive.download.return_value = b"Refund in 20 days."
    assert client.post("/sync-drive").json()["indexed"] == 1
    assert ask()["answer"] == "Refund in 20 days."
    drive.list_files.return_value = []
    assert client.post("/sync-drive").json()["removed"] == 1
    assert ask()["sources"] == ["hr.txt"]
    assert client.delete("/documents", params={"doc_id": "upload:hr.txt"}).status_code == 200
    assert ask()["sources"] == []


def test_rollback_and_persistence(tmp_path):
    lib = Library(tmp_path, FakeModel())
    lib.local([("old.txt", b"saved")])
    files = [Document(i, i, TXT, "1", "gdrive") for i in ["1", "2"]]
    with pytest.raises(HTTPError):
        lib.sync(lambda: files, Mock(side_effect=[b"new", HTTPError()]), mirror=True)
    assert [r["file_name"] for r in Library(tmp_path, FakeModel()).documents()] == ["old.txt"]


def test_validation(client):
    assert client.post("/ask", json={"query": "  "}).status_code == 422
    assert client.post("/ask", json={"query": "hi", "top_k": 99}).status_code == 422
    assert client.post("/upload", files={"file": ("bad.pdf", b"xxx")}).status_code == 422
    assert client.post("/upload", files={"file": ("a.txt", b" ")}).status_code == 422
    assert client.post("/samples", headers={"origin": "https://example.com"}).status_code == 403
    assert client.post("/samples").json()["indexed"] == 4


def test_invalid_citations_and_batching():
    model = Ollama()
    model.post = Mock(return_value={"message": {"content": '{"answer":"fake","citations":[99]}'}})
    assert model.answer("?", [{"file_name": "file", "chunk_text": "fact"}]) == (UNKNOWN, [])
    model.post = Mock(side_effect=lambda _, body: {"embeddings": [[3, 4]] * len(body["input"])})
    assert model.embed(["a"] * 33).shape == (33, 2)
    assert model.post.call_count == 2
    model.post = Mock(return_value={"embeddings": [[0, 0]]})
    with pytest.raises(ModelError):
        model.embed(["text"])
