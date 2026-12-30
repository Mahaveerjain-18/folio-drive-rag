"""Optional integration test. Uses a temporary database and local Ollama."""

import os

import pytest
from fastapi.testclient import TestClient

from api import main
from embedding.ollama import Ollama
from search.library import Library


@pytest.mark.skipif(os.getenv("LIVE_TEST") != "1", reason="Requires local Ollama models")
def test_local_rag(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "library", Library(tmp_path, Ollama()))
    client = TestClient(main.app)
    assert client.post("/samples").json()["indexed"] == 4
    r = client.post("/ask", json={"query": "What is our refund policy?"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "30" in data["answer"]
    assert "Refund Policy.txt" in data["sources"]
    assert "30 days" in data["citations"][0]["chunk_text"]
