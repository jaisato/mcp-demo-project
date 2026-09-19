from __future__ import annotations

import html
import re
import uuid
from pathlib import Path

import markdown as md
from bs4 import BeautifulSoup
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

SUPPORTED_FORMATS = {"markdown", "md", "html", "pdf", "docx", "txt"}


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return value[:60] or "document"


def convert_text(text: str, target_format: str, title: str, output_dir: str | Path) -> dict:
    fmt = target_format.lower().lstrip(".")
    if fmt == "md":
        fmt = "markdown"
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(f"Formato no soportado: {target_format}. Usa markdown, html, pdf, docx o txt.")
    if not text.strip():
        raise ValueError("El texto de entrada está vacío.")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    file_id = f"{slugify(title)}-{uuid.uuid4().hex[:8]}"

    if fmt == "markdown":
        path = out_dir / f"{file_id}.md"
        path.write_text(f"# {title}\n\n{text.strip()}\n", encoding="utf-8")
    elif fmt == "html":
        body = md.markdown(text.strip(), extensions=["extra", "sane_lists"])
        path = out_dir / f"{file_id}.html"
        path.write_text(
            "<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title>"
            "<style>body{font-family:system-ui;margin:2rem;line-height:1.55;max-width:900px}</style>"
            f"</head><body><h1>{html.escape(title)}</h1>{body}</body></html>",
            encoding="utf-8",
        )
    elif fmt == "txt":
        path = out_dir / f"{file_id}.txt"
        path.write_text(f"{title}\n{'=' * len(title)}\n\n{text.strip()}\n", encoding="utf-8")
    elif fmt == "docx":
        path = out_dir / f"{file_id}.docx"
        doc = Document()
        doc.add_heading(title, level=1)
        for block in text.strip().split("\n\n"):
            doc.add_paragraph(block.strip())
        doc.save(path)
    else:
        path = out_dir / f"{file_id}.pdf"
        styles = getSampleStyleSheet()
        story = [Paragraph(html.escape(title), styles["Title"]), Spacer(1, 16)]
        # Convert markdown/html-ish text to plain paragraphs, preserving basic readability.
        rendered = md.markdown(text.strip(), extensions=["extra", "sane_lists"])
        soup = BeautifulSoup(rendered, "html.parser")
        plain_blocks = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table"])]
        for paragraph in plain_blocks or [text.strip()]:
            story.append(Paragraph(html.escape(paragraph), styles["BodyText"]))
            story.append(Spacer(1, 10))
        SimpleDocTemplate(str(path), pagesize=A4, title=title).build(story)

    return {
        "file_id": path.name,
        "filename": path.name,
        "format": path.suffix.lstrip("."),
        "path": str(path),
        "size_bytes": path.stat().st_size,
    }
