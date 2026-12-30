# Folio

Ask questions about a Google Drive folder, local PDFs and text files. Folio runs retrieval and generation on your machine by default. Select files in the sidebar, ask a question, then click a citation to read the passage and see its PDF page or open its Drive file.

## Start locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Ollama](https://ollama.com/download). Start Ollama using the desktop app or `ollama serve`. From this folder run

```sh
ollama pull nomic-embed-text
ollama pull llama3.2:3b
uv sync --frozen
uv run uvicorn api.main:app --host 127.0.0.1 --port 8792
```

Open [Folio](http://127.0.0.1:8792) and click **Try sample documents**. The sample policies are fictional. Use **Add documents** to upload a PDF or UTF-8 TXT file. On macOS, double-click `start.command` for subsequent launches. Stop the server with Ctrl+C.

## Connect Google Drive

1. In [Google Cloud](https://console.cloud.google.com/apis/library/drive.googleapis.com), enable Google Drive API for a project. Create a service account in IAM & Admin. Create a JSON key if your organization permits it. Keep the file outside this repository.
2. Share a dedicated Drive folder with the service account's `client_email` as Viewer. Put your PDFs, native Google Docs and TXT files directly inside. Copy the ID following `/folders/` in the folder URL, excluding any query string.
3. Run `cp .env.example .env` and edit the two values below. Keep your own key private.

```dotenv
GOOGLE_APPLICATION_CREDENTIALS=/absolute/path/to/service-account.json
DRIVE_FOLDER_ID=your_folder_id
```

4. Restart the server. Click **Google Drive** in the sidebar or call the endpoint below. Inspect the counts and any skipped names. The connector uses read-only access, checks the folder, lists all pages and [downloads files or exports Docs as plain text](https://developers.google.com/workspace/drive/api/guides/manage-downloads).
5. Run the same sync again to verify the unchanged count. Edit a document, sync and ask about the change. Moving a document out of the folder removes its local chunks on the next successful sync.

```sh
curl -s -X POST http://127.0.0.1:8792/sync-drive
curl -s http://127.0.0.1:8792/documents
curl -s http://127.0.0.1:8792/ask -H 'Content-Type: application/json' \
  -d '{"query":"What is our refund policy?","source":"gdrive","top_k":4}'
```

Sync mirrors **one folder**, excluding subfolders and shortcuts. Changing the folder and syncing replaces the previous Drive collection. Samples and uploads remain independent. When access fails, check that the folder is shared with the service account, downloads are allowed and the folder ID is correct. A failed sync can leave the previous local snapshot available. Delete sensitive local content when access changes.

## API and example results

[Interactive API docs](http://127.0.0.1:8792/docs) include request schemas. Run this example without a Google account.

```sh
curl -s -X POST http://127.0.0.1:8792/samples
curl -s http://127.0.0.1:8792/ask -H 'Content-Type: application/json' \
  -d '{"query":"What is our refund policy?","source":"sample"}'
```

Example response with passage text shortened for display

```json
{
  "answer": "Customers can request a full refund within 30 days of purchase.",
  "sources": ["Refund Policy.txt"],
  "citations": [{
    "doc_id": "sample:Refund Policy.txt",
    "file_name": "Refund Policy.txt",
    "source": "sample",
    "ordinal": 0,
    "page": null,
    "chunk_text": "Refund policy\n\nCustomers can request a full refund within 30 days of purchase. …",
    "score": 0.6979
  }]
}
```

Additional examples observed with the default models. Wording can vary.

| Question | Answer | Source |
| --- | --- | --- |
| How do I report a security incident? | Report any suspected security incident to security@example.com within one hour of discovery. | Security Guidelines.txt |
| What is the daily meal allowance? | $65 | Travel Expenses.txt |
| Who is the CEO? | I couldn't find an answer in the selected documents. | None |

| Method and path | Behavior |
| --- | --- |
| GET /health | Process status, model names and presence of Drive settings. Does not probe upstream services. |
| POST /sync-drive | Incrementally refresh Drive and return indexed, unchanged, removed and skipped files. |
| POST /samples | Index four policies. Repeat to restore removed samples. |
| POST /upload | Multipart field `file`. Reusing a filename replaces that local upload. |
| GET /documents | Return document IDs, names, types, origins and chunk counts. |
| DELETE /documents?doc_id=… | Remove local index entries. Drive originals remain intact and can return on sync. |
| POST /ask | Required `query`. Optional `source` (gdrive, sample, upload), `doc_ids` array and `top_k` (1–8, default 4). Omitted or empty IDs search all documents within the origin filter. |

## Architecture

```text
Google Drive → connectors/drive.py ─┐
Local files  → api/main.py ─────────┴→ processing/documents.py
                                       ↓
                                    embedding/ollama.py → SQLite
                                                           ↓
Browser → FastAPI /ask → query embedding → search/library.py (FAISS)
                                              ↓
                         answer + passages ← Llama 3.2
```

- **Processing** normalizes Unicode, line endings and whitespace. Each PDF page is split separately. Chunks prefer paragraph and sentence boundaries at up to 1,100 characters, with up to 160 characters of overlap.
- **Storage** keeps text, metadata and normalized float32 vectors in `data/library.sqlite3`. Nomic uses separate document and query prefixes. Embeddings are batched in groups of 32. File versions or content hashes skip unchanged work.
- **Retrieval** rebuilds an in-memory FAISS IndexFlatIP lazily after writes. Filtering precedes exact cosine ranking. Scores describe similarity, not confidence. The model receives only the retrieved passages and question, and returns structured JSON. Folio maps valid passage numbers back to stored metadata. Verify claims against the cited text.
- **Concurrency** uses FastAPI worker threads and a serialized writer. Readers can finish on a previous committed snapshot. Each snapshot caches up to 128 distinct question and filter combinations. Writes invalidate that cache. Run one server process per database.

## Tests and limits

```sh
uv run pytest -q
LIVE_TEST=1 uv run pytest -q
uv run ruff check .
```

The first command uses fake Drive responses and deterministic model doubles. The second also tests the real local embedding and chat models against a temporary sample database. To test Google credentials, follow the Drive steps above.

This is a single-user local app with no login. Keep the port bound to loopback. Documents and vectors are stored unencrypted. Changing OLLAMA_URL sends data to that server. Only process trusted files. Limit each file to 15 MiB. Image-only scans require OCR elsewhere. Questions are independent. If you switch embedding models, sync again, reload samples and re-upload local files. Old model rows are excluded from retrieval.

## Optional Docker run

With Docker Desktop and Ollama reachable from the container, run

```sh
docker build -t folio .
docker run --rm -p 127.0.0.1:8792:8792 -v folio-data:/app/data folio
```

For Drive, add `-v /absolute/path/to/key.json:/run/key.json:ro -e GOOGLE_APPLICATION_CREDENTIALS=/run/key.json -e DRIVE_FOLDER_ID=your_folder_id` before the image name. The default container model host is `http://host.docker.internal:11434`.

The web client serves DM Sans, Newsreader and Lucide icons locally. Their licenses are included in `api/static/`.
