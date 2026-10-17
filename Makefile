.PHONY: build up down logs test test-local test-cov lint tools audit convert github chat clean

build:
	docker compose build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f app

test:
	docker compose run --rm app pytest -v

test-local:
	.venv/bin/pytest -v

test-cov:
	.venv/bin/pytest --cov=app --cov-report=term-missing

lint:
	.venv/bin/ruff check app tests

tools:
	curl -s http://localhost:8000/api/v1/mcp/tools | python -m json.tool

audit:
	curl -s -X POST http://localhost:8000/api/v1/audits \
	  -H 'Content-Type: application/json' \
	  -d '{"owner":"modelcontextprotocol","repo":"python-sdk","generate_document":true,"document_format":"pdf"}' | python -m json.tool

convert:
	curl -s -X POST http://localhost:8000/api/v1/documents/convert \
	  -H 'Content-Type: application/json' \
	  -d '{"title":"Demo MCP","target_format":"pdf","text":"# Hola MCP\n\nEste documento se genera usando una tool MCP."}' | python -m json.tool

github:
	curl -s -X POST http://localhost:8000/api/v1/github/repo \
	  -H 'Content-Type: application/json' \
	  -d '{"owner":"modelcontextprotocol","repo":"python-sdk"}' | python -m json.tool

chat:
	curl -s -X POST http://localhost:8000/api/v1/agent/chat \
	  -H 'Content-Type: application/json' \
	  -d '{"message":"Audita modelcontextprotocol/python-sdk y genera reporte en pdf"}' | python -m json.tool

clean:
	rm -rf data/outputs/*