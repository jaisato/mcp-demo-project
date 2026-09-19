# MCP Agent Demo: FastAPI + MCP tools + GitHub API + conversión documental

Proyecto pequeño y ejecutable para probar un flujo real con **Model Context Protocol (MCP)**:

- Un **servidor MCP** en Python expone tools.
- Un **cliente MCP** usa transporte `stdio` para invocar esas tools.
- Un **agente mínimo** decide qué tool usar según la petición.
- Una **API REST FastAPI** permite interactuar con el agente desde HTTP.
- Observabilidad básica con **OpenTelemetry Collector**, **Prometheus** y **Grafana**.

La demo implementa estas tools MCP:

| Tool MCP | Qué hace |
|---|---|
| `github_repo_info` | Consulta metadatos públicos de un repositorio GitHub. |
| `github_user_repos` | Lista repositorios públicos recientes de un usuario u organización. |
| `convert_document` | Convierte texto plano/Markdown a `markdown`, `html`, `pdf`, `docx` o `txt`. |

## Arquitectura

```text
Usuario / curl / frontend futuro
        |
        v
FastAPI REST (:8000)
        |
        v
DemoAgent
        |
        v
MCP Client stdio
        |
        v
MCP Server: app.mcp_server
        |---------------------> GitHub Public API
        |
        |---------------------> Conversor local de documentos
                              /data/outputs
```

## Stack usado

- Python 3.11
- FastAPI
- `mcp` Python SDK con `mcp.server.fastmcp.FastMCP`
- HTTPX
- ReportLab para PDF
- python-docx para DOCX
- Markdown + BeautifulSoup para HTML/texto
- OpenTelemetry SDK + Collector
- Prometheus + Grafana
- Docker Compose

## Requisitos

En Windows con WSL2 Ubuntu:

```bash
sudo apt update
sudo apt install -y make curl unzip
```

También necesitas Docker Desktop con integración WSL2 activada.

## Puesta en marcha local

```bash
cd mcp-demo-project
make up
```

Comprobar salud:

```bash
curl http://localhost:8000/health
```

Abrir documentación OpenAPI:

```text
http://localhost:8000/docs
```

Servicios:

| Servicio | URL |
|---|---|
| API REST | `http://localhost:8000` |
| OpenAPI | `http://localhost:8000/docs` |
| Prometheus | `http://localhost:9090` |
| Grafana | `http://localhost:3000` |

Credenciales Grafana:

```text
usuario: admin
password: admin
```

## Uso rápido

### 1. Listar tools MCP disponibles

```bash
make tools
```

Equivalente:

```bash
curl -s http://localhost:8000/mcp/tools | python -m json.tool
```

### 2. Consultar un repositorio GitHub vía MCP

```bash
make github
```

Equivalente:

```bash
curl -s -X POST http://localhost:8000/github/repo \
  -H 'Content-Type: application/json' \
  -d '{"owner":"modelcontextprotocol","repo":"python-sdk"}' | python -m json.tool
```

### 3. Convertir texto a PDF vía MCP

```bash
make convert
```

Equivalente:

```bash
curl -s -X POST http://localhost:8000/convert \
  -H 'Content-Type: application/json' \
  -d '{
    "title":"Demo MCP",
    "target_format":"pdf",
    "text":"# Hola MCP\n\nEste documento se genera usando una tool MCP."
  }' | python -m json.tool
```

La respuesta incluye un `download_url`, por ejemplo:

```json
{
  "download_url": "/files/demo-mcp-abc12345.pdf"
}
```

Descarga:

```bash
curl -L -o demo.pdf http://localhost:8000/files/NOMBRE_DEVUELTO.pdf
```

Los ficheros generados quedan en:

```text
./data/outputs
```

### 4. Chat con agente

```bash
make chat
```

Ejemplo GitHub:

```bash
curl -s -X POST http://localhost:8000/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Analiza modelcontextprotocol/python-sdk"}' | python -m json.tool
```

Ejemplo conversión:

```bash
curl -s -X POST http://localhost:8000/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "message":"Convierte a docx este texto: # Informe\n\nContenido generado desde el agente.",
    "options":{"title":"Informe agente MCP"}
  }' | python -m json.tool
```

## Token GitHub opcional

La API pública de GitHub funciona sin token, pero tiene límites de rate limit más bajos.

Puedes crear un `.env`:

```bash
cp .env.example .env
```

Contenido:

```text
GITHUB_TOKEN=ghp_xxx
```

No es obligatorio para probar la demo.

## Observabilidad

La app expone métricas Prometheus en:

```text
http://localhost:9100/metrics
```

Métricas incluidas:

- `mcp_demo_requests_total`
- `mcp_demo_agent_runs_total`
- `mcp_demo_tool_latency_seconds`

Prometheus scrapea la app y el collector. Grafana viene con Prometheus preconfigurado como datasource.

Consulta Prometheus de ejemplo:

```promql
sum by (endpoint) (mcp_demo_requests_total)
```

Latencia de operaciones:

```promql
histogram_quantile(0.95, sum(rate(mcp_demo_tool_latency_seconds_bucket[5m])) by (le, operation))
```

## Tests

```bash
make test
```

## Comandos útiles

```bash
make build    # construir imagen
make up       # levantar stack
make logs     # logs de la API
make down     # parar stack
make clean    # borrar documentos generados
```

## Estructura

```text
.
├── app
│   ├── agent.py              # Agente determinista que decide la tool MCP
│   ├── converters.py         # Conversión markdown/html/pdf/docx/txt
│   ├── main.py               # API REST FastAPI
│   ├── mcp_client.py         # Cliente MCP stdio
│   ├── mcp_server.py         # Servidor MCP con tools
│   └── observability.py      # Prometheus + OpenTelemetry
├── data/outputs              # Salidas generadas
├── tests
├── docker-compose.yml
├── Dockerfile
├── Makefile
├── prometheus.yml
├── otel-collector-config.yml
└── README.md
```

## Notas de diseño

Esta demo evita depender de un LLM local para que sea rápida y reproducible. El agente es deliberadamente simple, pero la integración MCP es real: el cliente inicializa una sesión MCP y llama tools expuestas por el servidor.

Evoluciones naturales:

1. Sustituir `DemoAgent` por LangGraph o LlamaIndex.
2. Añadir un modelo local Hugging Face para planificación y respuesta final.
3. Cambiar transporte MCP `stdio` por HTTP/SSE cuando tu cliente MCP lo requiera.
4. Añadir autenticación a FastAPI.
5. Añadir persistencia de conversaciones en PostgreSQL.

## Resolución de problemas

### `Could not connect to Docker daemon`

Arranca Docker Desktop y verifica integración WSL2.

### GitHub devuelve rate limit

Configura `GITHUB_TOKEN` en `.env`.

### No se descarga el fichero

Verifica que existe en `./data/outputs` y que estás usando exactamente el nombre devuelto por la API.

### Ver logs

```bash
make logs
```
