# RepoLens MCP Suite: FastAPI + Model Context Protocol + PostgreSQL

Una plataforma completa y extensible construida sobre **Model Context Protocol (MCP)** para la auditoría técnica de repositorios de software, evaluación de salud/riesgos y generación automatizada de informes ejecutivos en múltiples formatos (PDF, DOCX, HTML, Markdown y TXT).

---

## 🌟 Características Principales

- **Servidor MCP Completo (`app.mcp.server`)**:
  - **Tools**:
    - `github_repo_info`: Metadatos, estrellas, forks, lenguaje y licencia.
    - `github_user_repos`: Listado de repositorios públicos por usuario u organización.
    - `github_repo_activity`: Análisis de commits recientes, releases y pull requests.
    - `github_tech_stack`: Detección heurística del stack (Docker, CI/CD, Python, Node, Go, Rust).
    - `repo_health_audit`: Evaluación ponderada del Health Score (0-100) en 4 áreas clave.
    - `convert_document`: Conversión documental avanzada con formato visual corporativo.
    - `generate_audit_report`: Herramienta compuesta end-to-end (auditoría + generación directa).
    - `github_dependency_audit`: Auditoría de manifiestos (requirements.txt, package.json, pyproject.toml, Cargo.toml, go.mod), ratio de pinning y riesgos de supply chain.
    - `compare_repositories`: Comparativa exhaustiva side-by-side de dos repositorios con métricas diferenciales y veredicto automatizado.
  - **Recursos (`@mcp.resource`)**:
    - `repo://{owner}/{repo}/overview`: Acceso directo al overview del repositorio.
  - **Prompts (`@mcp.prompt`)**:
    - `audit_repository`: Plantilla guiada para auditorías asistidas por LLMs.
- **Orquestador de Agente Multi-Paso (`AgentEngine`)**:
  - Clasificador inteligente de intenciones.
  - Ejecución encadenada de pipelines (auditar repo -> calcular score -> maquetar informe -> generar PDF).
  - Trazabilidad paso a paso de cada tool ejecutada.
  - Memoria conversacional indexada por `session_id`.
- **Capa de Datos Asíncrona con PostgreSQL**:
  - Modelado con **SQLAlchemy 2.0 Async** y **asyncpg**.
  - Histórico de auditorías, registro y gestión de documentos generados y sesiones de chat.
- **Motor Documental Avanzado**:
  - PDF profesional con **ReportLab** (encabezados, tablas formateadas con bordes, insignias y numeración).
  - Soporte DOCX, HTML5 semántico, Markdown y TXT.
  - Descargas seguras con prevención de ataques Path Traversal.
- **Insignias SVG Dinamicas (Shields.io style)**:
  - Generacion vectorial nativa (`image/svg+xml`) de badges para READMEs (`/api/v1/badges/{owner}/{repo}.svg`).
  - Codificacion por colores segun la calificacion global (A+, A, B, C, D, F) y cache HTTP.
- **Observabilidad de Producción**:
  - Métricas de negocio en Prometheus (`:9100/metrics` y `:9090`).
  - Trazas distribuidas con OpenTelemetry Collector (`:4317`).
  - Paneles preconfigurados en Grafana (`:3000`).

---

## 🏗️ Arquitectura por Capas

```text
mcp-demo-project/
├── app/
│   ├── config.py                 # Configuracion tipada con Pydantic Settings
│   ├── main.py                   # FastAPI Application Gateway & Lifespan
│   ├── core/                     # Excepciones, logging y observabilidad
│   │   ├── exceptions.py
│   │   ├── logging.py
│   │   └── observability.py
│   ├── db/                       # Base de datos PostgreSQL asincrona
│   │   ├── database.py
│   │   ├── models.py
│   │   └── repository.py
│   ├── domain/                   # Esquemas y contratos de datos Pydantic v2
│   │   ├── agent.py
│   │   ├── audit.py
│   │   ├── document.py
│   │   └── github.py
│   ├── services/                 # Logica de negocio pura
│   │   ├── agent_engine.py       # Orquestador multi-paso
│   │   ├── audit_service.py      # Calculo de Health Score y riesgos
│   │   ├── document_service.py   # Motor documental (PDF, DOCX, HTML, MD, TXT)
│   │   └── github_service.py     # Cliente GitHub con ETag cache y rate limits
│   ├── mcp/                      # Ecosistema Model Context Protocol
│   │   ├── server.py             # Servidor FastMCP (Tools, Resources, Prompts)
│   │   └── client.py             # Cliente MCP y session manager
│   └── api/                      # REST API V1 modular
│       ├── router.py             # Router unificado
│       └── v1/
│           ├── agent.py          # /api/v1/agent/chat
│           ├── audits.py         # /api/v1/audits
│           ├── documents.py      # /api/v1/documents
│           ├── github.py         # /api/v1/github
│           └── mcp.py            # /api/v1/mcp
├── tests/                        # Suite exhaustiva de pruebas (>40 tests)
│   ├── conftest.py
│   ├── unit/                     # Pruebas unitarias de servicios
│   ├── integration/              # Pruebas de base de datos y MCP
│   └── api/                      # Pruebas de endpoints REST
├── data/
│   └── outputs/                  # Almacenamiento local de documentos
├── docker-compose.yml            # Stack completo (App + Postgres + Otel + Prom + Grafana)
├── Dockerfile                    # Imagen optimizada Python 3.12-slim
└── Makefile                      # Atajos de gestion y pruebas
```

---

## 🚀 Puesta en Marcha con Docker (WSL2 Ubuntu)

### 1. Requisitos
- Docker Desktop con integración WSL2 activada (o Docker Engine nativo en Ubuntu).
- Python 3.12+ (para desarrollo local).

### 2. Variables de Entorno
Copia el archivo de ejemplo:
```bash
cp .env.example .env
```
*(Opcional)* Si quieres consultar repositorios privados o disponer de una cuota de 5,000 peticiones/hora en GitHub, define `GITHUB_TOKEN=ghp_xxx` en `.env`.

*(Opcional)* La API no envía cabeceras CORS: ninguna web abierta en tu navegador puede leer sus respuestas. No tiene autenticación y consulta GitHub con tu `GITHUB_TOKEN`, así que, con CORS abierto, cualquier página que visitaras mientras el stack está levantado podría auditar tus repositorios privados o borrar documentos aunque los puertos solo escuchen en `127.0.0.1`. Si un frontend en otro origen necesita llamarla, nómbralo en `CORS_ALLOWED_ORIGINS` (separados por comas, p. ej. `https://panel.example.com`). Swagger (`/docs`) y las insignias SVG insertadas como imagen no lo necesitan.

*(Opcional)* Los plazos y límites de `.env` (`MCP_*`, `MARKDOWN_*`, `DOCUMENT_TIMEOUT_SECONDS`, `LOG_LEVEL`) llegan tal cual al contenedor de la API; los que no estén definidos, o estén vacíos, toman el valor por defecto de `app/config.py`. El ejemplo trae `MARKDOWN_MAX_WORKERS=2`: sin esa línea se usa un proceso de conversión por CPU. `DATABASE_URL` y `APP_OUTPUT_DIR` son para ejecutar fuera de Docker; dentro los fija `docker-compose.yml`.

*(Opcional)* El contenedor de la API corre como usuario no privilegiado `appuser` con **uid/gid 1000:1000** (el usuario habitual del host), de modo que puede escribir los informes en el bind mount `./data/outputs` (`APP_OUTPUT_DIR=/data/outputs`); ese directorio va versionado con un `.gitkeep` para que exista en el clon con tu usuario como propietario en vez de crearlo Docker como `root`. Si tu usuario del host tiene otro uid/gid (compruébalo con `id -u` e `id -g`), expórtalo antes de construir y levantar el stack:
```bash
APP_UID=$(id -u) APP_GID=$(id -g) make up
# o persistente en .env: APP_UID=1001 y APP_GID=1001 (docker compose lo lee para `build.args` y `user:`)
```

### 3. Levantar el Stack Completo
```bash
make up
# o directamente: docker compose up -d --build
```

Servicios levantados:
| Servicio | URL | Descripcion |
|---|---|---|
| **API REST & Swagger** | `http://localhost:8000/docs` | Documentación interactiva OpenAPI |
| **PostgreSQL** | `localhost:5434` | Base de datos relacional (`mcp_demo`) |
| **Métricas Prometheus** | `http://localhost:9090` | Servidor de métricas |
| **Grafana Dashboard** | `http://localhost:3000` | admin / admin |
| **Prometheus Exporter**| `http://localhost:9100/metrics` | Métricas directas de la app |

---

## 🧪 Pruebas Automatizadas

Ejecutar la suite completa de pruebas:
```bash
# En el contenedor Docker
make test

# O localmente en WSL2 con el entorno virtual:
make test-local
make test-cov
```

La suite incluye 44+ tests cubriendo:
- Generación y estructura binaria de PDFs, DOCX, HTML y Markdown.
- Lógica de cálculo matemático del Health Score de repositorios.
- Validación de entradas y prevención de inyecciones en GitHub.
- Orquestación multi-paso del agente conversacional.
- Operaciones CRUD asíncronas de repositorios de base de datos.
- Bloqueo de ataques Path Traversal (`/files/..`).

---

## 📖 Ejemplos de Uso Práctico

### 1. Auditar un repositorio y generar informe ejecutivo PDF
```bash
curl -s -X POST http://localhost:8000/api/v1/audits \
  -H "Content-Type: application/json" \
  -d '{
    "owner": "modelcontextprotocol",
    "repo": "python-sdk",
    "generate_document": true,
    "document_format": "pdf"
  }' | python -m json.tool
```

Respuesta:
```json
{
  "audit_id": "8a32b123-...",
  "owner": "modelcontextprotocol",
  "repo": "python-sdk",
  "health_score": 88.0,
  "grade": "A",
  "download_url": "/files/auditoria-modelcontextprotocol-python-sdk-a1b2c3d4.pdf"
}
```

### 2. Conversación multi-paso con el Agente MCP
```bash
curl -s -X POST http://localhost:8000/api/v1/agent/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Audita el repositorio octocat/Hello-World y genera un informe en pdf"}' | python -m json.tool
```

El agente:
1. Detecta la intención y los parámetros de repositorio.
2. Invoca la tool MCP `repo_health_audit`.
3. Almacena la auditoría en PostgreSQL.
4. Invoca la tool MCP `convert_document` para generar el PDF.
5. Almacena el documento y registra el turno en el historial de chat.
6. Devuelve la traza de ejecución de herramientas y el enlace de descarga.

### 3. Listar herramientas MCP disponibles
```bash
make tools
# o: curl -s http://localhost:8000/api/v1/mcp/tools | python -m json.tool
```

### 4. Convertir texto/markdown a cualquier formato
```bash
curl -s -X POST http://localhost:8000/api/v1/documents/convert \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Informe Técnico",
    "target_format": "docx",
    "text": "# Titulo\n\n- Punto 1\n- Punto 2"
  }' | python -m json.tool
```

El texto no puede pasar de 200 000 caracteres. Además, en las salidas `html` y `pdf` el HTML convertido no puede pasar de `MARKDOWN_MAX_HTML_CHARS` caracteres (2 000 000 por defecto, ver `.env.example`): Markdown repite entera cada definición allí donde se usa (abreviaturas `*[x]: …`, enlaces por referencia `[x]: …`) y unos KB de entrada llegaban a ser cientos de MB de salida. Se comprueba antes de construirla y la respuesta es `400`.

Las salidas `docx` y `pdf` se generan en un proceso aparte con plazo, `DOCUMENT_TIMEOUT_SECONDS` (10 s por defecto), igual que la conversión de Markdown (`MARKDOWN_TIMEOUT_SECONDS`): python-docx y reportlab crecen mal con el número de párrafos, viñetas o filas, y 200 KB de viñetas ocupaban 43 s el servidor MCP. Si se agota el plazo la respuesta es `422`. Un `pdf` pasa por los dos procesos, cada uno con su plazo. Todos comparten el tope de `MARKDOWN_MAX_WORKERS` (uno por CPU por defecto); si siguen ocupados durante ese mismo plazo, `503` para reintentar más tarde.

---

## 🛠️ Comandos de Gestión (Makefile)

```bash
make build       # Construir imágenes de Docker
make up          # Levantar todos los servicios en segundo plano
make down        # Detener y desmontar contenedores
make logs        # Ver logs en tiempo real de la API
make test        # Ejecutar tests dentro de Docker
make test-local  # Ejecutar tests localmente en WSL2 (.venv)
make test-cov    # Medir cobertura de código con pytest-cov
make lint        # Validar estilo de código con ruff
make clean       # Limpiar documentos temporales en data/outputs
```
## Licencia

[MIT](LICENSE).
