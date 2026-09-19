#!/usr/bin/env bash
set -euo pipefail
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/mcp/tools | python -m json.tool
curl -fsS -X POST http://localhost:8000/convert \
  -H 'Content-Type: application/json' \
  -d '{"title":"Smoke Test","target_format":"html","text":"# OK\n\nSmoke test MCP."}' | python -m json.tool
