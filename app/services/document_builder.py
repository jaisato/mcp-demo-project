"""Genera un DOCX (del texto) o un PDF (del HTML ya convertido) en la ruta que se le indica.

Es lo que ``document_service`` ejecuta en un proceso aparte, ``python -P document_builder.py docx|pdf RUTA``
con ``{"content": ..., "title": ...}`` en stdin, para poder matarlo si agota su plazo: python-docx y reportlab
crecen mal con el numero de bloques (con 200 KB, 50 000 vinetas eran 43 s de DOCX y una tabla de 22 000 filas,
19 s de PDF) y un hilo no se puede matar. No importa nada de ``app`` y carga solo la libreria del formato que
se pide: asi el proceso arranca en 0,1 s (DOCX) o 0,3 s (PDF); cargando el servicio entero eran 0,5 s.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

# Etiquetas que se quitan enteras, con su contenido, del HTML y del PDF: su texto no es parte del
# documento. svg/math admiten vectores que no pasan por atributos de URL conocidos (p. ej.
# <animate attributeName="href" values="javascript:...">) y el Markdown nunca los genera. Vive aqui,
# y no en document_service (que la usa en su saneador), porque este modulo no importa nada de ``app``.
DROPPED_CONTENT_TAGS = frozenset({"script", "iframe", "object", "embed", "style", "svg", "math"})


def build_docx(text: str, title: str, path: Path) -> None:
    from docx import Document

    doc = Document()
    doc.add_heading(title, level=1)
    for block in text.strip().split("\n\n"):
        clean = block.strip()
        if not clean:
            continue
        if clean.startswith("### "):
            doc.add_heading(clean[4:], level=3)
        elif clean.startswith("## "):
            doc.add_heading(clean[3:], level=2)
        elif clean.startswith("# "):
            doc.add_heading(clean[2:], level=1)
        elif clean.startswith("- ") or clean.startswith("* "):
            for line in clean.split("\n"):
                line = line.strip()
                if line.startswith(("- ", "* ")):
                    doc.add_paragraph(line[2:], style="List Bullet")
                else:
                    doc.add_paragraph(line)
        else:
            doc.add_paragraph(clean)
    doc.save(path)


def build_pdf(rendered: str, title: str, path: Path) -> None:
    from bs4 import BeautifulSoup
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Title"],
        fontSize=22,
        leading=26,
        textColor=colors.HexColor("#0f172a"),
        alignment=0,
        spaceAfter=12,
    )
    h2_style = ParagraphStyle(
        "DocH2",
        parent=styles["Heading2"],
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#1e3a8a"),
        spaceBefore=14,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "DocBody",
        parent=styles["BodyText"],
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#334155"),
        spaceAfter=6,
    )

    story = [
        Paragraph(html.escape(title), title_style),
        HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2563eb"), spaceAfter=14),
    ]

    soup = BeautifulSoup(rendered, "html.parser")

    # Todos los bloques de primer nivel. Antes solo se recorrian p, h1-h3, listas, pre y tablas, y lo
    # demas que genera el Markdown (h4-h6, citas, listas de definiciones, notas al pie, bloques HTML)
    # desaparecia del PDF sin aviso; ahora lo que no tiene forma propia va como parrafo de texto.
    # A cualquier profundidad, como el saneador del HTML: mirando solo el primer nivel, el texto de un
    # <svg> dentro de un <div> o de un <script> dentro de una lista salia en el PDF.
    for dropped in soup.find_all(list(DROPPED_CONTENT_TAGS)):
        dropped.decompose()

    for elem in soup.find_all(recursive=False):
        tag = elem.name
        if tag in {"h1", "h2"}:
            story.append(Paragraph(html.escape(elem.get_text(strip=True)), h2_style))
        elif tag in {"h3", "h4", "h5", "h6"}:
            story.append(Paragraph(f"<b>{html.escape(elem.get_text(strip=True))}</b>", body_style))
        elif tag in {"ul", "ol"}:

            def _render_list(container, ordered: bool, depth: int = 0):
                for idx, li in enumerate(container.find_all("li", recursive=False), 1):
                    prefix = f"{idx}. " if ordered else "• "
                    if depth > 0:
                        prefix = "    " * depth + ("- " if not ordered else f"{idx}. ")
                    parts = []
                    for child in li.children:
                        if getattr(child, "name", None) not in {"ul", "ol"}:
                            child_text = (
                                child.get_text(" ", strip=True)
                                if hasattr(child, "get_text")
                                else str(child).strip()
                            )
                            if child_text:
                                parts.append(child_text)
                    li_text = " ".join(parts).strip()
                    if li_text:
                        story.append(Paragraph(f"{prefix}{html.escape(li_text)}", body_style))
                    for sub in li.find_all(["ul", "ol"], recursive=False):
                        _render_list(sub, ordered=(sub.name == "ol"), depth=depth + 1)

            _render_list(elem, ordered=(tag == "ol"))
            story.append(Spacer(1, 4))
        elif tag == "li":
            bullet_text = f"• {html.escape(elem.get_text(' ', strip=True))}"
            story.append(Paragraph(bullet_text, body_style))
        elif tag == "table":
            rows = []
            for tr in elem.find_all("tr"):
                row_data = [
                    Paragraph(html.escape(td.get_text(strip=True)), body_style) for td in tr.find_all(["th", "td"])
                ]
                if row_data:
                    rows.append(row_data)
            if rows:
                t = Table(rows, colWidths=None)
                t.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ]
                    )
                )
                story.append(t)
                story.append(Spacer(1, 8))
        else:
            p_text = elem.get_text(" ", strip=True)
            if p_text:
                story.append(Paragraph(html.escape(p_text), body_style))
            story.append(Spacer(1, 4))

    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title=title,
    ).build(story)


INVALID_CONTENT = 4  # codigo de salida cuando el contenido no cabe en el formato (ValueError)


if __name__ == "__main__":
    job = json.loads(sys.stdin.buffer.read())
    build = {"docx": build_docx, "pdf": build_pdf}[sys.argv[1]]
    try:
        build(job["content"], job["title"], Path(sys.argv[2]))
    except ValueError as exc:
        # El contenido no cabe en el formato (python-docx no admite caracteres de control). Quien lanza este
        # proceso lo relanza como ValueError, que es como llegaba al cliente cuando se generaba en el suyo.
        sys.stdout.buffer.write(str(exc).encode("utf-8", "replace"))
        sys.exit(INVALID_CONTENT)
