import pytest

from app.mcp.server import convert_document


@pytest.mark.asyncio
async def test_mcp_convert_document_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_OUTPUT_DIR", str(tmp_path))
    res = await convert_document(text="# Test MCP\n\nContenido", target_format="html", title="Test MCP")
    assert res["format"] == "html"
    assert (tmp_path / res["filename"]).exists()
