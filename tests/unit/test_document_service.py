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


def test_pdf_keeps_every_markdown_block(tmp_path):
    # El PDF solo recorria p, h1-h3, listas, pre y tablas: un h4-h6, una cita, una lista de
    # definiciones, las notas al pie o un bloque HTML desaparecian del documento sin aviso.
    text = (
        "# Titulo\n\n"
        "#### Cuarto nivel CUARTONIVEL\n\n"
        "###### Sexto nivel SEXTONIVEL\n\n"
        "> Una cita CITADA.\n\n"
        "Termino TERMINODL\n:   Definicion DEFINIDA.\n\n"
        "Texto con nota[^1].\n\n"
        "[^1]: Nota al pie NOTAPIE.\n\n"
        "<div>Bloque HTML BLOQUEDIV</div>\n\n"
        "<script>alert('NOEJECUTAR')</script>\n"
    )
    res = DocumentService(output_dir=tmp_path).convert(text, "pdf", "Bloques")
    extracted = "\n".join(page.extract_text() for page in PdfReader(res["path"]).pages)
    for word in ("CUARTONIVEL", "SEXTONIVEL", "CITADA", "TERMINODL", "DEFINIDA", "NOTAPIE", "BLOQUEDIV"):
        assert word in extracted, word
    # Lo que el saneador del HTML quita entero tampoco llega al PDF.
    assert "NOEJECUTAR" not in extracted


def test_pdf_drops_sanitized_tags_at_any_depth(tmp_path):
    # El saneador del HTML las quita a cualquier profundidad; el PDF solo miraba el primer nivel, y el
    # texto de un <svg> dentro de un <div> o de un <script> dentro de una lista salia en el documento.
    text = (
        "<div>Bloque BLOQUEVISIBLE<svg><text>SVGANIDADO</text></svg></div>\n\n"
        "- Elemento ITEMVISIBLE <script>alert('SCRIPTENLISTA')</script>\n"
    )
    res = DocumentService(output_dir=tmp_path).convert(text, "pdf", "Anidados")
    extracted = "\n".join(page.extract_text() for page in PdfReader(res["path"]).pages)
    assert "BLOQUEVISIBLE" in extracted and "ITEMVISIBLE" in extracted
    assert "SVGANIDADO" not in extracted
    assert "SCRIPTENLISTA" not in extracted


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
def test_slow_markdown_conversion_is_cut_off_by_the_timeout(tmp_path, monkeypatch, fmt):
    # Lo que acota una conversion lenta es el plazo del subproceso, no la version de python-markdown.
    # Antes de la 3.11.4, 20 000 "[" sin cerrar eran ~40 s de CPU, y con ella 0,06 s: con esa entrada
    # la prueba pasaba o fallaba segun la version instalada, y la siguiente ruta cuadratica sera otra.
    # Por eso el subproceso se sustituye por uno que no termina nunca: el plazo, la muerte del proceso,
    # el 422 y que no quede ningun fichero son lo que se comprueba, con cualquier version de la libreria.
    import time

    import app.services.document_service as docs
    from app.config import settings

    monkeypatch.setattr(settings, "MARKDOWN_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(docs, "_MARKDOWN_WORKER", "import time\ntime.sleep(60)\n")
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
    monkeypatch.setattr(docs, "_WORKER_SLOTS", slots)
    with pytest.raises(DocumentProcessingException) as excinfo:
        docs.render_markdown("# x", timeout=0.1)
    assert excinfo.value.status_code == 503


# python-markdown repite entera cada definicion alli donde se usa. Con abreviaturas (extension `extra`) o con
# enlaces por referencia (Markdown basico, sin extensiones), unos KB de entrada son varios MB de HTML.
# Los enlaces van en pocos usos de una URL mas larga: markdown 3.11.4 es cuadratico en el numero de enlaces de un
# parrafo (1 000 tardaban de 2 a 6 s de CPU segun la maquina, al borde del limite de 5 s de abajo, y 2 000, 20 s),
# y lo que se prueba aqui es el tope de la salida, no ese caso, que ya acota MARKDOWN_TIMEOUT_SECONDS.
AMPLIFIERS = {
    "abreviaturas": "*[q]: " + "T" * 3_000 + "\n\n" + "q " * 1_000,
    "enlaces por referencia": "[q]: http://example.com/" + "T" * 7_500 + "\n\n" + "[q], " * 400,
}


@pytest.mark.parametrize("fmt", ["html", "pdf"])
@pytest.mark.parametrize("vector", sorted(AMPLIFIERS))
def test_small_markdown_cannot_be_amplified_into_a_huge_html(tmp_path, vector, fmt):
    # 66 KB de abreviaturas eran 184 MB de HTML y 585 MB de memoria dentro del subproceso MCP que comparten
    # todas las peticiones. El tope va sobre el tamano de la salida, no sobre una lista de casos, y se aplica
    # antes de construirla.
    import time

    text = AMPLIFIERS[vector]
    assert len(text) < 10_000  # produciria 3 MB
    svc = DocumentService(output_dir=tmp_path)
    started = time.monotonic()
    with pytest.raises(DocumentProcessingException, match=r"HTML generado supera el maximo de \d+ caracteres") as excinfo:
        svc.convert(text, fmt, "Amplificado")
    assert excinfo.value.status_code == 400  # como el texto demasiado largo
    assert time.monotonic() - started < 5
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("text", ["# x", "*[q]: TTTT\n\nq q q", "[q]: http://example.com/TTTT\n\n[q] [q] [q]"])
def test_html_limit_is_exact(monkeypatch, text):
    import markdown

    from app.config import settings
    from app.services.document_service import render_markdown

    html = markdown.markdown(text, extensions=["extra", "sane_lists", "tables"])
    monkeypatch.setattr(settings, "MARKDOWN_MAX_HTML_CHARS", len(html))
    assert render_markdown(text) == html  # justo el maximo se acepta
    monkeypatch.setattr(settings, "MARKDOWN_MAX_HTML_CHARS", len(html) - 1)
    with pytest.raises(DocumentProcessingException, match=f"maximo de {len(html) - 1} caracteres"):
        render_markdown(text)


def test_html_limit_also_applies_after_sanitizing(tmp_path, monkeypatch):
    # El saneador reescribe los atributos y un apostrofo pasa a ocupar 6 caracteres: el HTML que sale de
    # python-markdown cabia en el tope y el que se iba a guardar, no.
    from app.config import settings
    from app.services.document_service import render_markdown, sanitize_html_fragment

    text = "*[q]: " + "'" * 50 + "\n\nq"
    rendered = render_markdown(text)
    assert len(rendered) < 100 < len(sanitize_html_fragment(rendered))
    monkeypatch.setattr(settings, "MARKDOWN_MAX_HTML_CHARS", 100)
    with pytest.raises(DocumentProcessingException, match="maximo de 100 caracteres"):
        DocumentService(output_dir=tmp_path).convert(text, "html", "Apostrofos")
    assert not list(tmp_path.iterdir())


def test_real_documents_render_exactly_as_python_markdown():
    # El tope no cambia nada de un documento normal: el README de este repositorio sale identico.
    from pathlib import Path

    import markdown

    from app.services.document_service import render_markdown

    text = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    assert len(text) > 5_000
    assert render_markdown(text) == markdown.markdown(text, extensions=["extra", "sane_lists", "tables"])


# Entradas pequenas que piden muchos segundos de CPU: python-docx y reportlab crecen mal con el numero de
# bloques. Con 200 KB, 50 000 vinetas eran 43 s de DOCX y una tabla de 22 000 filas, 19 s de PDF.
SLOW_DOCUMENTS = {
    "docx, 12 000 vinetas": ("docx", "- a\n" * 12_000),
    "docx, 40 000 parrafos": ("docx", "a\n\n" * 40_000),
    "pdf, tabla de 10 000 filas": ("pdf", "|a|b|c|\n|-|-|-|\n" + "|1|2|3|\n" * 10_000),
}


def _record_processes(monkeypatch) -> list:
    """Los procesos que lance ``subprocess`` durante el test, para comprobar como acabaron."""
    import subprocess

    spawned = []

    class Recorded(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            spawned.append(self)

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    return spawned


@pytest.mark.parametrize("case", sorted(SLOW_DOCUMENTS))
def test_slow_docx_and_pdf_generation_is_cut_off_by_the_timeout(tmp_path, monkeypatch, case):
    # Sin plazo, cada una de estas ocupaba entre 6 y 10 s el servidor MCP (y con 200 KB, hasta 43 s). Ahora
    # el DOCX y el PDF se generan en un proceso que muere al agotar DOCUMENT_TIMEOUT_SECONDS.
    import os
    import signal
    import time

    from app.config import settings

    fmt, text = SLOW_DOCUMENTS[case]
    assert len(text) < 200_000
    # En __dict__ y no con setattr: asi el test tambien corre (y tarda) contra el codigo sin plazo.
    monkeypatch.setitem(settings.__dict__, "DOCUMENT_TIMEOUT_SECONDS", 0.5)
    spawned = _record_processes(monkeypatch)
    started = time.monotonic()
    with pytest.raises(DocumentProcessingException, match="supero el limite de 0.5 s") as excinfo:
        DocumentService(output_dir=tmp_path).convert(text, fmt, "Lento")
    assert excinfo.value.status_code == 422  # como el Markdown que agota su plazo
    assert time.monotonic() - started < 5
    # El plazo mato al proceso (SIGKILL) y ya esta recogido: no queda ningun hijo vivo ni fichero a medias.
    assert spawned[-1].returncode == -signal.SIGKILL
    assert all(process.returncode is not None for process in spawned)
    with pytest.raises(ProcessLookupError):
        os.kill(spawned[-1].pid, 0)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fmt", ["docx", "pdf"])
def test_docx_and_pdf_wait_for_a_free_worker_and_then_answer_503(tmp_path, monkeypatch, fmt):
    import threading

    import app.services.document_service as docs
    from app.config import settings

    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(docs, "_WORKER_SLOTS", slots, raising=False)
    monkeypatch.setitem(settings.__dict__, "DOCUMENT_TIMEOUT_SECONDS", 0.1)
    svc = DocumentService(output_dir=tmp_path)
    rendered = docs.render_markdown("# x") if fmt == "pdf" else None  # el Markdown del PDF si encuentra hueco
    slots.acquire()
    monkeypatch.setattr(docs, "render_markdown", lambda _text: rendered)
    with pytest.raises(DocumentProcessingException) as excinfo:
        svc.convert("# x", fmt, "Ocupado")
    assert excinfo.value.status_code == 503
    assert not list(tmp_path.iterdir())


def test_docx_and_pdf_from_the_worker_are_the_same_as_built_in_process(tmp_path):
    # Generarlos en otro proceso no cambia el documento: mismos parrafos y estilos, mismo texto y paginas.
    from pathlib import Path

    from docx import Document

    from app.services import document_builder
    from app.services.document_service import render_markdown

    text = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    svc = DocumentService(output_dir=tmp_path)

    isolated = Document(svc.convert(text, "docx", "Paridad")["path"])
    document_builder.build_docx(text, "Paridad", tmp_path / "local.docx")
    local = Document(str(tmp_path / "local.docx"))
    assert len(local.paragraphs) > 50
    assert [(p.text, p.style.name) for p in isolated.paragraphs] == [(p.text, p.style.name) for p in local.paragraphs]

    isolated_pdf = PdfReader(svc.convert(text, "pdf", "Paridad")["path"])
    document_builder.build_pdf(render_markdown(text.strip()), "Paridad", tmp_path / "local.pdf")
    local_pdf = PdfReader(str(tmp_path / "local.pdf"))
    assert len(isolated_pdf.pages) == len(local_pdf.pages) > 1
    assert [page.extract_text() for page in isolated_pdf.pages] == [page.extract_text() for page in local_pdf.pages]


def test_a_document_left_half_written_by_its_process_is_removed(tmp_path, monkeypatch):
    # El proceso puede morir, o agotar su plazo, con el fichero a medio escribir.
    import app.services.document_service as docs

    broken = tmp_path / "broken_builder.py"
    broken.write_text("import pathlib, sys\npathlib.Path(sys.argv[2]).write_bytes(b'a medias')\nsys.exit('roto')\n")
    out = tmp_path / "out"
    monkeypatch.setattr(docs, "_DOCUMENT_BUILDER", broken)
    with pytest.raises(RuntimeError, match="Fallo del subproceso de DOCX: roto"):
        DocumentService(output_dir=out).convert("# x", "docx", "A medias")
    assert not list(out.iterdir())


def test_docx_content_that_the_format_cannot_hold_is_still_a_value_error(tmp_path):
    # python-docx no admite caracteres de control. Su ValueError sigue llegando como tal desde el proceso que
    # genera el DOCX (la tool lo deja pasar con su texto), y no queda el fichero a medias.
    with pytest.raises(ValueError, match="XML compatible"):
        DocumentService(output_dir=tmp_path).convert("uno\x0bdos", "docx", "Control")
    assert not list(tmp_path.iterdir())
