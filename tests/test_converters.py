from app.converters import convert_text


def test_convert_html(tmp_path):
    result = convert_text("# Hola\n\nTexto", "html", "Test", tmp_path)
    assert result["format"] == "html"
    assert (tmp_path / result["filename"]).exists()


def test_convert_pdf(tmp_path):
    result = convert_text("# Hola\n\nTexto", "pdf", "Test", tmp_path)
    assert result["format"] == "pdf"
    assert result["size_bytes"] > 0


def test_pdf_preserves_code_and_table_alongside_paragraph(tmp_path):
    from pypdf import PdfReader

    content = (
        "Intro\n\n```\nunique_code_marker = 42\n```\n\n| Name | Value |\n| --- | --- |\n| unique_table_marker | 99 |"
    )
    result = convert_text(content, "pdf", "Mixed content", tmp_path)
    text = "\n".join(page.extract_text() for page in PdfReader(result["path"]).pages)
    assert "Intro" in text
    assert "unique_code_marker" in text
    assert "unique_table_marker" in text
