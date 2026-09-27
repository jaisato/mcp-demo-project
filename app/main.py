from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.agent import DemoAgent
from app.mcp_client import McpToolError, call_tool, list_tools
from app.observability import AGENT_RUNS, REQUESTS, setup_observability, timed_operation

app = FastAPI(title="MCP Agent Demo", version="0.1.0")
setup_observability(app)
agent = DemoAgent()
OUTPUT_DIR = Path(os.getenv("APP_OUTPUT_DIR", "/data/outputs"))


@app.exception_handler(McpToolError)
async def mcp_tool_error(_: Request, exc: McpToolError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


class ChatRequest(BaseModel):
    message: str = Field(..., examples=["Analiza modelcontextprotocol/python-sdk"])
    options: dict[str, Any] = Field(default_factory=dict)


class ConvertRequest(BaseModel):
    text: str
    target_format: str = Field("html", pattern="^(markdown|md|html|pdf|docx|txt)$")
    title: str = "Documento generado por MCP"


class GitHubRepoRequest(BaseModel):
    owner: str
    repo: str


@app.get("/health")
async def health():
    REQUESTS.labels("health").inc()
    return {"status": "ok"}


@app.get("/mcp/tools")
async def tools():
    REQUESTS.labels("mcp_tools").inc()
    return {"tools": await list_tools()}


@app.post("/chat")
async def chat(payload: ChatRequest):
    REQUESTS.labels("chat").inc()
    with timed_operation("agent_run"):
        result = await agent.run(payload.message, payload.options)
    AGENT_RUNS.labels(result["intent"]).inc()
    tool_result = result.get("tool_result")
    if isinstance(tool_result, dict) and tool_result.get("filename"):
        result["download_url"] = f"/files/{tool_result['filename']}"
    return result


@app.post("/convert")
async def convert(payload: ConvertRequest):
    REQUESTS.labels("convert").inc()
    with timed_operation("mcp_convert_document"):
        result = await call_tool("convert_document", payload.model_dump())
    return {"result": result, "download_url": f"/files/{result['filename']}"}


@app.post("/github/repo")
async def github_repo(payload: GitHubRepoRequest):
    REQUESTS.labels("github_repo").inc()
    with timed_operation("mcp_github_repo_info"):
        result = await call_tool("github_repo_info", payload.model_dump())
    return {"result": result}


@app.get("/files/{filename}")
async def download(filename: str):
    REQUESTS.labels("files").inc()
    # Solo el ultimo componente: la contencion no debe depender de que el
    # router no deje pasar separadores.
    safe_name = Path(filename).name
    path = OUTPUT_DIR / safe_name
    if not safe_name or not path.is_file():
        raise HTTPException(status_code=404, detail="Fichero no encontrado")
    return FileResponse(path, filename=safe_name)
