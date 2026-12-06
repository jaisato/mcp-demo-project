from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import timedelta
from typing import Any

from anyio import BrokenResourceError, ClosedResourceError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import settings
from app.core.exceptions import (
    DocumentProcessingException,
    GitHubApiException,
    GitHubRateLimitException,
    GitHubResourceNotFoundException,
    GitHubValidationException,
    McpDemoException,
    McpToolError,
)

logger = logging.getLogger(__name__)

# Errores de transporte que indican que el subproceso MCP ha muerto o ha cerrado sus pipes:
# la sesion compartida ya no sirve y hay que reiniciarla.
_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (ClosedResourceError, BrokenResourceError)

SessionFactory = Callable[[], AbstractAsyncContextManager[ClientSession]]


def _server_params() -> StdioServerParameters:
    cmd = settings.MCP_SERVER_CMD
    parts = shlex.split(cmd)
    if parts and parts[0] == "python":
        parts[0] = sys.executable
    env = os.environ.copy()
    return StdioServerParameters(command=parts[0], args=parts[1:], env=env)


def _describe(exc: BaseException) -> str:
    """Tipo y mensaje de la excepcion; los errores de transporte de anyio no llevan texto."""
    text = str(exc).strip()
    name = type(exc).__name__
    return f"{name}: {text}" if text else name


@asynccontextmanager
async def _stdio_session() -> AsyncIterator[ClientSession]:
    """Arranca el subproceso MCP y abre la sesion; cada peticion queda acotada por read_timeout."""
    read_timeout = timedelta(seconds=settings.MCP_READ_TIMEOUT_SECONDS)
    async with (
        stdio_client(_server_params()) as (read, write),
        ClientSession(read, write, read_timeout_seconds=read_timeout) as session,
    ):
        yield session


class _PersistentSessionManager:
    """Keeps a single stdio MCP subprocess alive inside one owner task so anyio
    cancel scopes enter and exit in the same task while callers reuse the session.

    - `initialize()` esta acotado por `init_timeout`: si el servidor no responde, todos los
      llamadores en espera reciben un error claro y el subproceso se termina.
    - El lock solo protege el estado interno; nunca se retiene mientras se espera a la sesion,
      asi que `close()` no se bloquea aunque haya llamadores esperando en `acquire()`.
    """

    # Margen sobre init_timeout por si el runner no llegara ni a resolver `ready`.
    _GRACE_SECONDS = 5.0

    def __init__(
        self,
        session_factory: SessionFactory = _stdio_session,
        *,
        init_timeout: float | None = None,
        close_timeout: float = 5.0,
    ) -> None:
        self._session_factory = session_factory
        self._init_timeout = init_timeout
        self._close_timeout = close_timeout
        self._task: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[ClientSession] | None = None
        self._stop: asyncio.Event | None = None
        self._session: ClientSession | None = None
        self._lock = asyncio.Lock()

    @property
    def init_timeout(self) -> float:
        if self._init_timeout is not None:
            return self._init_timeout
        return settings.MCP_INIT_TIMEOUT_SECONDS

    @staticmethod
    def _fail_ready(ready: asyncio.Future[ClientSession], exc: BaseException) -> None:
        if not ready.done():
            ready.set_exception(exc)

    @staticmethod
    def _ready_failed(ready: asyncio.Future[ClientSession]) -> bool:
        return ready.done() and (ready.cancelled() or ready.exception() is not None)

    async def _initialize_or_abort(
        self,
        session: ClientSession,
        ready: asyncio.Future[ClientSession],
        stop_event: asyncio.Event,
    ) -> None:
        """Espera a `initialize()` acotado por `init_timeout` y abortable con `stop_event`.

        Nunca se cancela la tarea propietaria: una cancelacion impide que stdio_client
        termine el subproceso (quedaria huerfano). Se lanza una excepcion normal para que
        los context managers se desmonten de forma ordenada.
        """
        init = asyncio.ensure_future(session.initialize())
        stopped = asyncio.ensure_future(stop_event.wait())
        try:
            done, _ = await asyncio.wait({init, stopped}, timeout=self.init_timeout, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopped.cancel()
            await asyncio.gather(stopped, return_exceptions=True)
        if init in done:
            init.result()
            return
        init.cancel()
        await asyncio.gather(init, return_exceptions=True)
        if stop_event.is_set():
            exc = McpToolError("La sesion MCP se cerro antes de completar la inicializacion")
        else:
            exc = McpToolError(
                f"El servidor MCP no completo la inicializacion en {self.init_timeout:g}s; "
                "revisa MCP_SERVER_CMD y los logs del subproceso"
            )
        # Se resuelve `ready` antes de desmontar el subproceso para que los llamadores
        # no esperen tambien a que termine.
        self._fail_ready(ready, exc)
        raise exc

    async def _runner(
        self,
        ready: asyncio.Future[ClientSession],
        stop_event: asyncio.Event,
    ) -> None:
        try:
            async with self._session_factory() as session:
                await self._initialize_or_abort(session, ready, stop_event)
                self._session = session
                if not ready.done():
                    ready.set_result(session)
                await stop_event.wait()
        except asyncio.CancelledError:
            self._fail_ready(ready, McpToolError("La sesion MCP se cerro antes de completar la inicializacion"))
            raise
        except Exception as exc:
            logger.warning("La sesion MCP ha terminado con %s", _describe(exc))
            self._fail_ready(ready, exc)
        finally:
            self._session = None

    async def acquire(self) -> ClientSession:
        async with self._lock:
            if self._session is not None and self._task is not None and not self._task.done():
                return self._session
            if self._task is None or self._task.done() or self._ready is None or self._ready_failed(self._ready):
                loop = asyncio.get_running_loop()
                self._ready = loop.create_future()
                self._stop = asyncio.Event()
                self._task = loop.create_task(self._runner(self._ready, self._stop), name="mcp-stdio-session")
            ready, stop = self._ready, self._stop

        # Fuera del lock: otros llamadores comparten la misma espera y `close()` puede entrar.
        try:
            return await asyncio.wait_for(asyncio.shield(ready), timeout=self.init_timeout + self._GRACE_SECONDS)
        except TimeoutError:
            stop.set()
            exc = McpToolError(
                f"El servidor MCP no llego a estar disponible en {self.init_timeout + self._GRACE_SECONDS:g}s"
            )
            self._fail_ready(ready, exc)
            raise exc from None

    async def close(self) -> None:
        async with self._lock:
            task, stop, ready = self._task, self._stop, self._ready
            self._task = None
            self._ready = None
            self._stop = None
            self._session = None
        if task is None:
            return
        # `stop` tambien aborta un initialize en curso; el runner desmonta el subproceso de
        # forma ordenada. Cancelar la tarea es el ultimo recurso (puede dejar el proceso huerfano).
        if stop is not None:
            stop.set()
        if ready is not None:
            self._fail_ready(ready, McpToolError("La sesion MCP se cerro antes de completar la inicializacion"))
        if not task.done():
            try:
                async with asyncio.timeout(self._close_timeout):
                    await asyncio.shield(task)
            except TimeoutError:
                logger.warning("La sesion MCP no termino en %.1fs al cerrarse; se cancela su tarea", self._close_timeout)
                task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            # Si quien cancela es nuestro propio llamador, la cancelacion debe propagarse;
            # si solo se cancelo la tarea de la sesion, el cierre ha terminado.
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
        except Exception as exc:
            logger.warning("La sesion MCP termino con %s al cerrarse", _describe(exc))


_manager = _PersistentSessionManager()


@asynccontextmanager
async def mcp_session():
    try:
        session = await _manager.acquire()
        yield session
    except Exception:
        await _manager.close()
        raise


async def close_mcp_session() -> None:
    await _manager.close()


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _structured_error(messages: list[str]) -> dict[str, Any] | None:
    """El error tipado que construye ``_error_result`` (app/mcp/server.py), o None.

    Solo cuenta un bloque que sea entero ese JSON y lleve la marca ``__mcp_error__``. Antes
    valia cualquier objeto JSON con "status_code" o "error_type" encontrado dentro del texto,
    y el texto de los demas errores repite lo que envio el cliente (el ValueError de un owner
    o de un repo_a no valido, la validacion de argumentos de FastMCP): con
    repo_a='{"status_code": 200, "message": "ok"}' el 400 pasaba a ser un 200 con ese mensaje,
    un "error_type" que no era texto acababa en 500 (AttributeError) y un "status_code" que no
    era un codigo HTTP (99, "abc") daba una respuesta invalida o un 500.
    """
    for msg in messages:
        try:
            data = json.loads(msg)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("__mcp_error__") is True:
            return data
    return None


async def _invoke_tool(name: str, arguments: dict[str, Any]) -> Any:
    async with mcp_session() as session:
        return await session.call_tool(name, arguments)


async def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    try:
        try:
            result = await _invoke_tool(name, arguments)
        except _TRANSPORT_ERRORS as exc:
            # El subproceso MCP ha muerto: mcp_session ya ha reiniciado la sesion, asi que
            # un unico reintento es transparente para el llamador.
            logger.warning(
                "La sesion MCP se perdio durante la tool '%s' (%s); se reinicia y se reintenta una vez",
                name,
                _describe(exc),
            )
            result = await _invoke_tool(name, arguments)
    except McpDemoException as exc:
        logger.error("Error invocando tool MCP '%s': %s", name, _describe(exc))
        raise
    except Exception as exc:
        detail = _describe(exc)
        logger.error("Error invocando tool MCP '%s': %s", name, detail)
        raise McpToolError(f"Fallo de ejecucion en tool '{name}': {detail}") from exc

    if result.isError:
        messages = [c.text for c in result.content if getattr(c, "text", None)]
        raw_msg = "; ".join(messages) or f"La tool {name} ha fallado"

        # Primero, el error tipado del servidor (solo ese: ver _structured_error).
        err_data = _structured_error(messages)
        if err_data is not None:
            status_code = err_data.get("status_code")
            if isinstance(status_code, bool) or not isinstance(status_code, int) or not 400 <= status_code <= 599:
                status_code = 500
            error_type = err_data.get("error_type")
            if not isinstance(error_type, str):
                error_type = ""
            message = err_data.get("message", raw_msg)
            details = err_data.get("details", {})

            if error_type == "GitHubValidationException" or (error_type.startswith("GitHub") and status_code == 400):
                raise GitHubValidationException(message=message, details=details)
            if error_type == "GitHubResourceNotFoundException" or status_code == 404:
                raise GitHubResourceNotFoundException(message=message, details=details)
            if error_type == "GitHubRateLimitException" or status_code == 429:
                raise GitHubRateLimitException(message=message, details=details)
            if error_type == "GitHubApiException" or "GitHub" in error_type:
                raise GitHubApiException(message=message, status_code=status_code, details=details)
            if error_type == "DocumentProcessingException":
                raise DocumentProcessingException(message=message, status_code=status_code, details=details)
            if status_code != 502:
                raise McpDemoException(message=message, status_code=status_code, details=details)

        # Also support standard text messages from GitHubService/FastMCP
        lower_msg = raw_msg.lower()
        if "no valido" in lower_msg or "no válido" in lower_msg or "invalid" in lower_msg:
            raise GitHubValidationException(message=raw_msg)
        if "recurso no encontrado en github" in lower_msg or "not found" in lower_msg:
            raise GitHubResourceNotFoundException(message=raw_msg)
        if "rate limit superado" in lower_msg or "rate limit" in lower_msg:
            raise GitHubRateLimitException(message=raw_msg)
        if "error de conexion con github api" in lower_msg or "acceso denegado por github" in lower_msg:
            raise GitHubApiException(message=raw_msg, status_code=502)

        raise McpToolError(raw_msg)


    payload = _jsonable(result.content)
    if isinstance(payload, list) and payload and payload[0].get("type") == "text":
        text = payload[0].get("text", "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return payload


async def list_tools() -> list[dict[str, Any]]:
    async with mcp_session() as session:
        result = await session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in result.tools
        ]
