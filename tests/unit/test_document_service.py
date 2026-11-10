import pytest
from pypdf import PdfReader

from app.core.exceptions import DocumentProcessingException
from app.services.document_service import DocumentService, convert_text


def test_convert_html(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    res = svc.convert("# Titulo\n\nContenido del parrafo.", "html", "Documento HTML")
    assert res["format"] == "html"
    assert (tmp_path / res["filename"]).exists()
    content = (tmp_path / res["filename"]).read_text(encoding="utf-8")
    assert "Documento HTML" in content
    assert "Contenido del parrafo." in content


def test_convert_pdf(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    res = svc.convert("# Titulo\n\nContenido de prueba en PDF.", "pdf", "Documento PDF")
    assert res["format"] == "pdf"
    assert res["size_bytes"] > 0
    reader = PdfReader(res["path"])
    extracted = "\n".join(page.extract_text() for page in reader.pages)
    assert "Titulo" in extracted
    assert "Contenido de prueba en PDF" in extracted


def test_convert_docx(tmp_path):
    from docx import Document

    svc = DocumentService(output_dir=tmp_path)
    res = svc.convert("## Seccion 1\n\nTexto de docx.", "docx", "Documento DOCX")
    assert res["format"] == "docx"
    doc = Document(res["path"])
    assert doc.paragraphs[0].text == "Documento DOCX"


def test_convert_markdown_and_txt(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    res_md = svc.convert("Contenido markdown", "markdown", "Doc MD")
    assert res_md["format"] == "md"
    res_txt = svc.convert("Contenido texto plano", "txt", "Doc TXT")
    assert res_txt["format"] == "txt"


def test_empty_text_raises_exception(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    with pytest.raises(DocumentProcessingException):
        svc.convert("   ", "pdf", "Doc Vacio")


def test_unsupported_format_raises_exception(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    with pytest.raises(DocumentProcessingException):
        svc.convert("Texto valido", "mp4", "Doc Invalido")


def test_convert_text_compat(tmp_path):
    res = convert_text("Texto compat", "pdf", "Compat", output_dir=tmp_path)
    assert res["file_id"]
    assert res["format"] == "pdf"


def test_collision_resistant_filenames(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    r1 = svc.convert("Contenido 1", "txt", "Mismo Titulo")
    r2 = svc.convert("Contenido 2", "txt", "Mismo Titulo")
    assert r1["filename"] != r2["filename"]
    # Verify the hex UUID has 32 hex characters
    uuid_part = r1["id"].split("-")[-1]
    assert len(uuid_part) == 32


def test_convert_html_strips_xss_payloads(tmp_path):
    svc = DocumentService(output_dir=tmp_path)
    payload = (
        "# Informe\n\n"
        "<script>alert('xss')</script>\n"
        '<img src="x" onerror="alert(1)" />\n'
        "[enlace](javascript:alert(2))\n"
    )
    res = svc.convert(payload, "html", "Informe XSS")
    content = (tmp_path / res["filename"]).read_text(encoding="utf-8")
    assert "<script" not in content.lower()
    assert "onerror=" not in content.lower()
    assert "javascript:" not in content.lower()


@pytest.mark.parametrize(
    "payload",
    [
        '<a href="data:text/html,<script>alert(1)</script>">x</a>',
        '<a href="data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==">x</a>',
        '<a href="&#106;avascript:alert(1)">x</a>',
        '<svg><a><animate attributeName="href" values="javascript:alert(1)" /><text>x</text></a></svg>',
        '<math><mi xlink:href="javascript:alert(1)">x</mi></math>',
    ],
)
def test_sanitizer_blocks_scheme_and_svg_vectors(payload):
    from app.services.document_service import sanitize_html_fragment

    out = sanitize_html_fragment(payload).lower()
    assert "data:text/html" not in out
    assert "javascript:" not in out
    assert "<svg" not in out and "<math" not in out and "<animate" not in out


def test_sanitizer_keeps_raster_data_images():
    from app.services.document_service import sanitize_html_fragment

    out = sanitize_html_fragment('<img src="data:image/png;base64,iVBORw0KGgo=" alt="x">')
    assert 'src="data:image/png;base64,iVBORw0KGgo="' in out


def test_convert_rejects_oversized_text(tmp_path):
    from app.services.document_service import MAX_TEXT_CHARS

    svc = DocumentService(output_dir=tmp_path)
    with pytest.raises(DocumentProcessingException):
        svc.convert("a" * (MAX_TEXT_CHARS + 1), "txt", "Grande")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fmt", ["html", "pdf"])
def test_pathological_markdown_is_cut_off_by_the_timeout(tmp_path, monkeypatch, fmt):
    # python-markdown recorre el bloque hasta el final por cada "[" sin cerrar:
    # 20 000 de ellos eran ~50 s de CPU dentro del subproceso MCP compartido.
    import time

    from app.config import settings

    monkeypatch.setattr(settings, "MARKDOWN_TIMEOUT_SECONDS", 0.5)
    svc = DocumentService(output_dir=tmp_path)
    started = time.monotonic()
    with pytest.raises(DocumentProcessingException) as excinfo:
        svc.convert("[" * 20_000, fmt, "Lento")
    assert excinfo.value.status_code == 422
    assert time.monotonic() - started < 5
    assert not list(tmp_path.iterdir())


def test_render_markdown_matches_python_markdown():
    import markdown

    from app.services.document_service import render_markdown

    text = "# Titulo\n\n- uno\n- *dos* ñ\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    assert render_markdown(text) == markdown.markdown(text, extensions=["extra", "sane_lists", "tables"])


def test_render_markdown_reports_busy_with_503(monkeypatch):
    import threading

    import app.services.document_service as docs

    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(docs, "_MARKDOWN_SLOTS", slots)
    with pytest.raises(DocumentProcessingException) as excinfo:
        docs.render_markdown("# x", timeout=0.1)
    assert excinfo.value.status_code == 503
