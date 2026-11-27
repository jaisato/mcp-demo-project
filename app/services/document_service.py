from __future__ import annotations

import html
import json
import logging
import re
import subprocess
import sys
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path

from app.config import settings
from app.core.exceptions import DocumentProcessingException
from app.services.document_builder import INVALID_CONTENT

logger = logging.getLogger(__name__)

SUPPORTED_FORMATS = {"markdown", "md", "html", "pdf", "docx", "txt"}

# svg/math se eliminan enteros: admiten vectores que no pasan por atributos de URL
# conocidos (p. ej. <animate attributeName="href" values="javascript:...">) y el
# Markdown nunca los genera.
_DROP_CONTENT_TAGS = {"script", "iframe", "object", "embed", "style", "svg", "math"}
_DROP_TAGS = _DROP_CONTENT_TAGS | {"link", "meta", "base", "form"}
_VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
_URL_ATTRS = {"href", "src", "action", "formaction", "xlink:href"}
# Se aplica al valor sin espacios ni caracteres de control. Antes el patron exigia
# "data:text/html:" (dos puntos al final) y dejaba pasar "data:text/html,<script>".
# Solo se admiten data: de imagen raster; el resto de data: se neutraliza.
_DANGEROUS_SCHEME_RE = re.compile(
    r"^(?:javascript:|vbscript:|data:(?!image/(?:png|gif|jpe?g|webp)[;,]))",
    flags=re.IGNORECASE,
)

# Tope de tamano del texto a convertir: sin el, una sola peticion (API o tool MCP)
# podia pedir un PDF/DOCX de cientos de MB y bloquear el worker y el disco.
MAX_TEXT_CHARS = 200_000

# Extensiones de python-markdown que usan las salidas HTML y PDF.
_MARKDOWN_EXTENSIONS = ("extra", "sane_lists", "tables")

# Lo que ejecuta el subproceso de render_markdown. `-P` deja el directorio de
# trabajo fuera de sys.path (un markdown.py suelto no puede suplantar a la libreria)
# pero conserva PYTHONPATH y el site de usuario: el hijo ve las mismas dependencias
# que este proceso, se instalen como se instalen. stdin/stdout van en binario para
# no depender del locale, y surrogatepass conserva cualquier str ida y vuelta.
#
# El HTML tiene un tope (MARKDOWN_MAX_HTML_CHARS) porque python-markdown repite entera cada
# definicion alli donde se usa: con `*[q]: <titulo largo>` (abreviaturas de `extra`) o con
# `[q]: <url larga>` (enlaces por referencia, del propio Markdown), 66 KB de entrada eran
# 184 MB de HTML y 585 MB de memoria en el servidor MCP. Se comprueba dos veces. Con el arbol
# ya completo y antes de serializarlo, OutputGuard suma sus textos y atributos, que es menos
# de lo que ocupara el HTML (faltan las etiquetas y el escapado; lo que lleva un marcador
# \x02 aun se va a sustituir y no se cuenta): si ya pasa, no se llega a construir una salida
# de cientos de MB. Y con el HTML ya hecho, su longitud exacta.
_MARKDOWN_WORKER = """\
import sys, markdown
from markdown.treeprocessors import Treeprocessor

limit = int(sys.argv[1])
marker = chr(2)

class OutputGuard(Treeprocessor):
    def run(self, root):
        size = 0
        for element in root.iter():
            parts = (element.text, element.tail, *element.attrib.values())
            size += sum(len(part) for part in parts if part and marker not in part)
            if size > limit:
                sys.exit(3)

text = sys.stdin.buffer.read().decode('utf-8', 'surrogatepass')
converter = markdown.Markdown(extensions=sys.argv[2:])
converter.treeprocessors.register(OutputGuard(converter), 'output_guard', -1)
html = converter.convert(text)
if len(html) > limit:
    sys.exit(3)
sys.stdout.buffer.write(html.encode('utf-8', 'surrogatepass'))
"""
_MARKDOWN_TOO_LARGE = 3  # codigo de salida del subproceso cuando el HTML pasa del tope

# Lo que ejecuta el subproceso que genera un DOCX o un PDF (ver su cabecera).
_DOCUMENT_BUILDER = Path(__file__).with_name("document_builder.py")

# Subprocesos de conversion a la vez, sean de Markdown, de DOCX o de PDF.
_WORKER_SLOTS = threading.BoundedSemaphore(max(1, settings.MARKDOWN_MAX_WORKERS))


def _html_too_large(max_chars: int) -> DocumentProcessingException:
    # 400, como el texto que pasa de MAX_TEXT_CHARS.
    return DocumentProcessingException(f"El HTML generado supera el maximo de {max_chars} caracteres.")


def _run_worker(
    arguments: Sequence[str], payload: bytes, *, timeout: float, too_slow: str
) -> subprocess.CompletedProcess[bytes]:
    """``python -P <arguments>`` en un subproceso que muere al agotar ``timeout`` (422 con ``too_slow``).

    Como mucho MARKDOWN_MAX_WORKERS a la vez; sin hueco durante ese mismo plazo, 503. `-P` deja el
    directorio de trabajo (o el del script) fuera de sys.path.
    """
    if not _WORKER_SLOTS.acquire(timeout=timeout):
        raise DocumentProcessingException(
            "El conversor de documentos esta ocupado; reintentalo en unos segundos.", status_code=503
        )
    try:
        # Programa fijo y sin shell; lo que envia el usuario solo viaja por stdin.
        return subprocess.run(
            [sys.executable, "-P", *arguments],
            input=payload,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        # subprocess.run ya ha matado y recogido el proceso.
        raise DocumentProcessingException(too_slow, status_code=422) from None
    finally:
        _WORKER_SLOTS.release()


def _worker_failure(what: str, completed: subprocess.CompletedProcess[bytes]) -> RuntimeError:
    stderr = completed.stderr.decode("utf-8", "replace").strip().splitlines()
    return RuntimeError(f"Fallo del subproceso de {what}: {stderr[-1] if stderr else completed.returncode}")


def render_markdown(text: str, extensions: Sequence[str] = _MARKDOWN_EXTENSIONS, *, timeout: float | None = None) -> str:
    """``markdown.markdown(text, extensions=...)`` en un subproceso que muere al agotar el plazo.

    Antes de la 3.11.4, python-markdown recorria el bloque hasta el final por cada
    "[" sin cerrar: 20 000 de ellos eran ~40 s de CPU y los 200 000 caracteres que
    admite MAX_TEXT_CHARS, horas. Esa version corrige ese caso y otros cuadraticos,
    pero nada garantiza que no quede ninguno, y en el servidor MCP una conversion
    lenta bloqueaba el unico subproceso stdio que comparten todas las peticiones de
    la API; un hilo no se puede matar: por eso se convierte en otro proceso, con
    plazo. DocumentProcessingException 400 si el HTML pasaria de MARKDOWN_MAX_HTML_CHARS.
    """
    limit = settings.MARKDOWN_TIMEOUT_SECONDS if timeout is None else timeout
    max_chars = settings.MARKDOWN_MAX_HTML_CHARS
    completed = _run_worker(
        ["-c", _MARKDOWN_WORKER, str(max_chars), *extensions],
        text.encode("utf-8", "surrogatepass"),
        timeout=limit,
        too_slow=f"El Markdown es demasiado complejo: su conversion supero el limite de {limit:g} s.",
    )
    if completed.returncode == _MARKDOWN_TOO_LARGE:
        raise _html_too_large(max_chars)
    if completed.returncode != 0:
        raise _worker_failure("Markdown", completed)
    return completed.stdout.decode("utf-8", "surrogatepass")


def sanitize_html_fragment(raw_html: str) -> str:
    from html.parser import HTMLParser

    class _SafeHTMLSanitizer(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=False)
            self._chunks: list[str] = []
            self._drop_depth = 0

        def _clean_attrs(self, attrs: list[tuple[str, str | None]]) -> str:
            rendered: list[str] = []
            for name, value in attrs:
                lower = name.lower()
                if lower.startswith("on") or lower == "srcdoc":
                    continue
                if value is None:
                    rendered.append(f" {name}")
                    continue
                cleaned_val = value
                normalized = re.sub(r"[\x00-\x20]+", "", value)
                if lower in _URL_ATTRS and _DANGEROUS_SCHEME_RE.match(normalized):
                    cleaned_val = "#"
                rendered.append(f' {name}="{html.escape(cleaned_val, quote=True)}"')
            return "".join(rendered)

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            lower = tag.lower()
            if lower in _DROP_CONTENT_TAGS:
                self._drop_depth += 1
                return
            if self._drop_depth > 0 or lower in _DROP_TAGS:
                return
            self._chunks.append(f"<{tag}{self._clean_attrs(attrs)}>")

        def handle_endtag(self, tag: str) -> None:
            lower = tag.lower()
            if lower in _DROP_CONTENT_TAGS:
                if self._drop_depth > 0:
                    self._drop_depth -= 1
                return
            if self._drop_depth > 0 or lower in _DROP_TAGS or lower in _VOID_TAGS:
                return
            self._chunks.append(f"</{tag}>")

        def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            lower = tag.lower()
            if self._drop_depth > 0 or lower in _DROP_TAGS:
                return
            self._chunks.append(f"<{tag}{self._clean_attrs(attrs)} />")

        def handle_data(self, data: str) -> None:
            if self._drop_depth == 0:
                self._chunks.append(html.escape(data, quote=False))

        def handle_entityref(self, name: str) -> None:
            if self._drop_depth == 0:
                self._chunks.append(f"&{name};")

        def handle_charref(self, name: str) -> None:
            if self._drop_depth == 0:
                self._chunks.append(f"&#{name};")

    parser = _SafeHTMLSanitizer()
    parser.feed(raw_html)
    parser.close()
    return "".join(parser._chunks)


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return value[:50] or "document"


class DocumentService:
    def __init__(self, output_dir: str | Path | None = None):
        self.output_dir = Path(output_dir or settings.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def convert(
        self,
        text: str,
        target_format: str = "html",
        title: str = "Documento generado por MCP",
    ) -> dict:
        fmt = target_format.lower().lstrip(".")
        if fmt == "md":
            fmt = "markdown"

        if fmt not in SUPPORTED_FORMATS:
            raise DocumentProcessingException(
                f"Formato no soportado: '{target_format}'. Formatos validos: {', '.join(sorted(SUPPORTED_FORMATS))}"
            )

        if not text or not text.strip():
            raise DocumentProcessingException("El contenido del documento no puede estar vacio.")

        if len(text) > MAX_TEXT_CHARS:
            raise DocumentProcessingException(
                f"El contenido supera el maximo de {MAX_TEXT_CHARS} caracteres ({len(text)})."
            )

        file_id = f"{slugify(title)}-{uuid.uuid4().hex}"

        if fmt == "markdown":
            path = self._generate_markdown(text, title, file_id)
        elif fmt == "html":
            path = self._generate_html(text, title, file_id)
        elif fmt == "txt":
            path = self._generate_txt(text, title, file_id)
        elif fmt == "docx":
            path = self._generate_docx(text, title, file_id)
        else:
            path = self._generate_pdf(text, title, file_id)

        size_bytes = path.stat().st_size
        return {
            "id": file_id,
            "filename": path.name,
            "format": path.suffix.lstrip("."),
            "path": str(path),
            "size_bytes": size_bytes,
            "title": title,
        }

    def _generate_markdown(self, text: str, title: str, file_id: str) -> Path:
        path = self.output_dir / f"{file_id}.md"
        content = f"# {title}\n\n{text.strip()}\n"
        path.write_text(content, encoding="utf-8")
        return path

    def _generate_html(self, text: str, title: str, file_id: str) -> Path:
        path = self.output_dir / f"{file_id}.html"
        body_html = sanitize_html_fragment(render_markdown(text.strip()))
        if len(body_html) > settings.MARKDOWN_MAX_HTML_CHARS:
            # El saneador reescribe los atributos (un apostrofo pasa a ser `&#x27;`).
            raise _html_too_large(settings.MARKDOWN_MAX_HTML_CHARS)
        html_content = f"""<!doctype html>
<html lang="es">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{html.escape(title)}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background-color: #f8fafc;
            color: #1e293b;
            margin: 0;
            padding: 2.5rem 1rem;
            line-height: 1.6;
        }}
        .container {{
            max-width: 860px;
            margin: 0 auto;
            background: #ffffff;
            padding: 3rem;
            border-radius: 12px;
            box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1);
        }}
        h1, h2, h3 {{ color: #0f172a; margin-top: 1.8rem; }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 1.5rem 0;
        }}
        th, td {{
            padding: 0.75rem 1rem;
            border: 1px solid #e2e8f0;
            text-align: left;
        }}
        th {{ background-color: #f1f5f9; font-weight: 600; }}
        code {{
            background: #f1f5f9;
            padding: 0.2rem 0.4rem;
            border-radius: 4px;
            font-family: monospace;
            font-size: 0.9em;
        }}
        pre {{
            background: #0f172a;
            color: #f8fafc;
            padding: 1rem;
            border-radius: 8px;
            overflow-x: auto;
        }}
        pre code {{ background: transparent; color: inherit; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>{html.escape(title)}</h1>
        {body_html}
    </div>
</body>
</html>"""
        path.write_text(html_content, encoding="utf-8")
        return path

    def _generate_txt(self, text: str, title: str, file_id: str) -> Path:
        path = self.output_dir / f"{file_id}.txt"
        sep = "=" * max(len(title), 40)
        content = f"{title}\n{sep}\n\n{text.strip()}\n"
        path.write_text(content, encoding="utf-8")
        return path

    def _generate_isolated(self, fmt: str, content: str, title: str, file_id: str) -> Path:
        """El DOCX o el PDF, generado por document_builder.py en un subproceso con plazo.

        DocumentProcessingException 422 si agota DOCUMENT_TIMEOUT_SECONDS y 503 si no queda
        subproceso libre durante ese plazo, como la conversion de Markdown.
        """
        path = self.output_dir / f"{file_id}.{fmt}"
        limit = settings.DOCUMENT_TIMEOUT_SECONDS
        try:
            completed = _run_worker(
                [str(_DOCUMENT_BUILDER), fmt, str(path)],
                json.dumps({"content": content, "title": title}).encode(),
                timeout=limit,
                too_slow=(
                    f"El documento es demasiado complejo: generar el {fmt.upper()} supero el limite de {limit:g} s."
                ),
            )
            if completed.returncode == INVALID_CONTENT:
                raise ValueError(completed.stdout.decode("utf-8", "replace"))
            if completed.returncode != 0:
                raise _worker_failure(fmt.upper(), completed)
        except BaseException:
            # El subproceso pudo morir a medio escribir.
            path.unlink(missing_ok=True)
            raise
        return path

    def _generate_docx(self, text: str, title: str, file_id: str) -> Path:
        return self._generate_isolated("docx", text, title, file_id)

    def _generate_pdf(self, text: str, title: str, file_id: str) -> Path:
        # El Markdown se convierte aqui, en su subproceso y con su plazo y su tope; el que
        # genera el PDF recibe ya el HTML y no lanza ningun otro proceso.
        return self._generate_isolated("pdf", render_markdown(text.strip()), title, file_id)


def convert_text(text: str, target_format: str, title: str, output_dir: str | Path | None = None) -> dict:
    svc = DocumentService(output_dir=output_dir)
    res = svc.convert(text=text, target_format=target_format, title=title)
    return {
        "file_id": res["id"],
        "filename": res["filename"],
        "format": res["format"],
        "path": res["path"],
        "size_bytes": res["size_bytes"],
    }
