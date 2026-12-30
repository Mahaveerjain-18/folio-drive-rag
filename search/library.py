import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock

import faiss
import numpy as np
from pypdf.errors import PyPdfError

from embedding.ollama import UNKNOWN
from processing.documents import chunks, local_file


class Library:
    """One writer, concurrent readers. Each request sees one committed snapshot."""

    def __init__(self, directory, model):
        directory = Path(directory)
        directory.mkdir(exist_ok=True, parents=True)
        self.path = directory / "library.sqlite3"
        self.model = model
        self.writer = Lock()
        self.read_lock = Lock()
        self.snapshot = None
        with self.db() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS documents (
              doc_id TEXT PRIMARY KEY, file_name TEXT, source TEXT, mime TEXT, version TEXT, model TEXT);
            CREATE TABLE IF NOT EXISTS chunks (
              doc_id TEXT REFERENCES documents ON DELETE CASCADE,
              ordinal INTEGER, page INTEGER, chunk_text TEXT, vector BLOB,
              PRIMARY KEY(doc_id,ordinal));
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def documents(self):
        with self.db() as db:
            return [
                dict(row)
                for row in db.execute(
                    """
              SELECT doc_id,file_name,source,mime,count(*) AS chunks
              FROM documents JOIN chunks USING(doc_id) WHERE model=?
              GROUP BY doc_id ORDER BY file_name COLLATE NOCASE""",
                    (self.model.model,),
                )
            ]

    def local(self, files, source="upload"):
        items = {local_file(name, data, source): data for name, data in files}
        return self.sync(lambda: items.keys(), items.__getitem__)

    def sync(self, listing, fetch, mirror=False):
        with self.writer, self.db() as db:
            incoming = {d.doc_id: d for d in listing()}
            old = {r["doc_id"]: r for r in db.execute("SELECT * FROM documents")}
            removed = {
                k
                for k, r in old.items()
                if mirror and r["source"] == "gdrive" and k not in incoming
            }
            report = {"indexed": 0, "unchanged": 0, "removed": len(removed), "skipped": []}
            for key, doc in incoming.items():
                row = old.get(key)
                if (
                    row
                    and row["version"] == doc.version
                    and row["file_name"] == doc.file_name
                    and row["model"] == self.model.model
                ):
                    report["unchanged"] += 1
                    continue
                try:
                    parts = list(chunks(fetch(doc), doc.mime))
                    if not parts:
                        raise ValueError("No extractable text.")
                except (ValueError, PyPdfError, EOFError) as e:
                    if not mirror:
                        raise ValueError(
                            "Cannot read this file. Use a searchable PDF or UTF-8 TXT."
                        ) from e
                    report["skipped"].append(doc.file_name)
                    if row:
                        removed.add(key)
                    continue
                vectors = self.model.embed([text for _, text in parts])
                db.execute("DELETE FROM documents WHERE doc_id=?", (key,))
                db.execute(
                    "INSERT INTO documents VALUES(?,?,?,?,?,?)",
                    (key, doc.file_name, doc.source, doc.mime, doc.version, self.model.model),
                )
                db.executemany(
                    "INSERT INTO chunks VALUES(?,?,?,?,?)",
                    (
                        (key, i, page, text, vector.tobytes())
                        for i, ((page, text), vector) in enumerate(zip(parts, vectors, strict=True))
                    ),
                )
                report["indexed"] += 1
            report["removed"] = len(removed)
            db.executemany("DELETE FROM documents WHERE doc_id=?", [(key,) for key in removed])
            if removed or report["indexed"]:
                self.commit(db)
            return report

    def commit(self, db):
        with self.read_lock:
            db.commit()
            self.snapshot = None

    def remove(self, doc_id):
        with self.writer, self.db() as db:
            deleted = db.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,)).rowcount
            self.commit(db)
            return bool(deleted)

    def ask(self, query, top_k=4, doc_ids=(), source=None):
        with self.read_lock:
            if self.snapshot is None:
                with self.db() as db:
                    rows = db.execute(
                        """SELECT doc_id,file_name,source,ordinal,page,chunk_text,vector
                      FROM documents JOIN chunks USING(doc_id) WHERE model=? ORDER BY doc_id,ordinal""",
                        (self.model.model,),
                    )
                    self.snapshot = Snapshot(self.model, [dict(r) for r in rows])
            snapshot = self.snapshot
        return snapshot.ask(query, top_k, tuple(sorted(set(doc_ids))), source)


class Snapshot:
    def __init__(self, model, rows):
        self.model = model
        self.rows = rows
        if rows:
            self.vectors = np.stack([np.frombuffer(r.pop("vector"), dtype="float32") for r in rows])
            self.index = self.build(self.vectors)
        self.ask = lru_cache(maxsize=128)(self._ask)

    @staticmethod
    def build(vectors):
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return index

    def _ask(self, query, top_k, doc_ids, source):
        indices = [
            i
            for i, r in enumerate(self.rows)
            if (not doc_ids or r["doc_id"] in doc_ids) and (not source or r["source"] == source)
        ]
        if not indices:
            return {"answer": UNKNOWN, "sources": [], "citations": []}
        index = self.index if len(indices) == len(self.rows) else self.build(self.vectors[indices])
        scores, positions = index.search(
            self.model.embed([query], query=True), min(top_k, len(indices))
        )
        hits = [
            dict(self.rows[indices[pos]], score=round(float(score), 4))
            for score, pos in zip(scores[0], positions[0])
        ]
        answer, citations = self.model.answer(query, hits)
        return {
            "answer": answer,
            "sources": list(dict.fromkeys(c["file_name"] for c in citations)),
            "citations": citations,
        }
