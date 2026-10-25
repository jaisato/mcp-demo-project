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
