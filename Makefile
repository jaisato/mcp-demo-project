.PHONY: build up down logs test tools convert github chat clean

build:
	docker compose build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f app

test:
	docker compose run --rm app pytest -q

tools:
	curl -s http://localhost:8000/mcp/tools | python -m json.tool

convert:
	curl -s -X POST http://localhost:8000/convert \
	  -H 'Content-Type: application/json' \
	  -d '{"title":"Demo MCP","target_format":"pdf","text":"# Hola MCP\n\nEste documento se genera usando una tool MCP."}' | python -m json.tool

github:
	curl -s -X POST http://localhost:8000/github/repo \
	  -H 'Content-Type: application/json' \
	  -d '{"owner":"modelcontextprotocol","repo":"python-sdk"}' | python -m json.tool

chat:
	curl -s -X POST http://localhost:8000/chat \
	  -H 'Content-Type: application/json' \
	  -d '{"message":"Convierte a html este texto: # Demo\n\nServidor MCP usado como tool por un agente."}' | python -m json.tool

clean:
	rm -rf data/outputs/*
