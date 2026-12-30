#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
url=http://127.0.0.1:8792
if curl -fsS "$url/health" 2>/dev/null | grep -q embedding_model; then
  open "$url"
  exit 0
fi
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  open -a Ollama
fi
uv sync --frozen
( for i in {1..30}; do
    if curl -fsS "$url/health" >/dev/null 2>&1; then
      open "$url"
      break
    fi
    sleep 1
  done ) &
exec uv run --frozen uvicorn api.main:app --host 127.0.0.1 --port 8792
