"""Tests del gestor de sesion MCP persistente con dobles: sin subprocesos reales."""

import asyncio
import json
import time
from contextlib import asynccontextmanager

import pytest
from anyio import BrokenResourceError, ClosedResourceError
from mcp.types import CallToolResult, TextContent

from app.mcp import client as client_module
from app.mcp.client import McpToolError, _PersistentSessionManager


class FakeSession:
    def __init__(self, *, init_delay=0.0, init_hangs=False, call_result=None, call_error=None):
        self.init_delay = init_delay
        self.init_hangs = init_hangs
        self.call_result = call_result
        self.call_error = call_error
        self.initialized = 0
        self.calls: list[tuple[str, dict]] = []

    async def initialize(self):
        self.initialized += 1
        if self.init_hangs:
            await asyncio.Event().wait()
        if self.init_delay:
            await asyncio.sleep(self.init_delay)

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if self.call_error is not None:
            raise self.call_error
        return self.call_result


class FakeFactory:
    """Simula stdio_client + ClientSession: cuenta subprocesos abiertos y cerrados."""

    def __init__(self, sessions, *, exit_delay=0.0):
        self._sessions = list(sessions)
        self.exit_delay = exit_delay
        self.opened = 0
        self.closed = 0

    @asynccontextmanager
    async def __call__(self):
        self.opened += 1
        session = self._sessions.pop(0)
        try:
            yield session
        finally:
            if self.exit_delay:
                await asyncio.sleep(self.exit_delay)
            self.closed += 1


def _ok_result(payload: dict) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))], isError=False)


@pytest.mark.asyncio
async def test_acquire_reuses_session_and_close_stops_runner():
    session = FakeSession()
    factory = FakeFactory([session])
    manager = _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=0.5)

    first = await manager.acquire()
    second = await manager.acquire()

    assert first is session and second is session
    assert session.initialized == 1
    assert factory.opened == 1

    await manager.close()
    assert factory.closed == 1
    assert manager._task is None and manager._session is None
    await manager.close()  # idempotente


@pytest.mark.asyncio
async def test_concurrent_callers_share_one_session():
    session = FakeSession(init_delay=0.05)
    factory = FakeFactory([session])
    manager = _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=0.5)

    sessions = await asyncio.gather(*(manager.acquire() for _ in range(5)))

    assert all(s is session for s in sessions)
    assert factory.opened == 1 and session.initialized == 1
    await manager.close()


@pytest.mark.asyncio
async def test_unresponsive_server_fails_fast_and_reconnects_afterwards():
    healthy = FakeSession()
    factory = FakeFactory([FakeSession(init_hangs=True), healthy])
    manager = _PersistentSessionManager(factory, init_timeout=0.1, close_timeout=0.5)

    start = time.monotonic()
    results = await asyncio.gather(manager.acquire(), manager.acquire(), return_exceptions=True)
    elapsed = time.monotonic() - start

    assert elapsed < 2.0, "los llamadores no deben quedarse colgados"
    assert all(isinstance(r, McpToolError) for r in results)
    assert all("no completo la inicializacion en 0.1s" in str(r) for r in results)
    assert factory.opened == 1, "los llamadores concurrentes comparten el mismo intento"

    await manager.close()
    assert factory.closed == 1, "el subproceso que no respondio se termina"

    # La siguiente llamada arranca una sesion nueva en vez de reutilizar el intento fallido.
    assert await manager.acquire() is healthy
    assert factory.opened == 2
    await manager.close()


@pytest.mark.asyncio
async def test_close_does_not_block_while_a_caller_waits_for_initialize():
    factory = FakeFactory([FakeSession(init_hangs=True)])
    manager = _PersistentSessionManager(factory, init_timeout=5.0, close_timeout=5.0)

    waiter = asyncio.create_task(manager.acquire())
    await asyncio.sleep(0.05)

    await asyncio.wait_for(manager.close(), timeout=1.0)

    with pytest.raises(McpToolError, match="se cerro antes de completar la inicializacion"):
        await waiter
    assert factory.closed == 1


@pytest.mark.asyncio
async def test_close_propagates_its_own_cancellation():
    factory = FakeFactory([FakeSession()], exit_delay=1.0)
    manager = _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=5.0)
    await manager.acquire()
    runner = manager._task

    closer = asyncio.create_task(manager.close())
    await asyncio.sleep(0.05)  # close() esta esperando a que termine el runner
    closer.cancel()

    with pytest.raises(asyncio.CancelledError):
        await closer

    runner.cancel()
    await asyncio.gather(runner, return_exceptions=True)


@pytest.mark.asyncio
async def test_call_tool_retries_once_after_the_subprocess_dies(monkeypatch):
    dead = FakeSession(call_error=ClosedResourceError())
    alive = FakeSession(call_result=_ok_result({"ok": True}))
    factory = FakeFactory([dead, alive])
    monkeypatch.setattr(
        client_module, "_manager", _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=0.5)
    )

    result = await client_module.call_tool("convert_document", {"text": "x"})

    assert result == {"ok": True}
    assert factory.opened == 2, "la sesion muerta se reinicia y la llamada se reintenta una vez"
    assert len(dead.calls) == 1 and len(alive.calls) == 1
    await client_module.close_mcp_session()


@pytest.mark.asyncio
async def test_call_tool_gives_up_after_one_retry_with_a_typed_detail(monkeypatch):
    factory = FakeFactory([FakeSession(call_error=BrokenResourceError()), FakeSession(call_error=BrokenResourceError())])
    monkeypatch.setattr(
        client_module, "_manager", _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=0.5)
    )

    with pytest.raises(McpToolError, match=r"Fallo de ejecucion en tool 'convert_document': BrokenResourceError"):
        await client_module.call_tool("convert_document", {"text": "x"})
    assert factory.opened == 2


@pytest.mark.asyncio
async def test_call_tool_detail_is_never_empty(monkeypatch):
    factory = FakeFactory([FakeSession(call_error=RuntimeError())])  # sin mensaje
    monkeypatch.setattr(
        client_module, "_manager", _PersistentSessionManager(factory, init_timeout=1.0, close_timeout=0.5)
    )

    with pytest.raises(McpToolError) as excinfo:
        await client_module.call_tool("convert_document", {"text": "x"})
    assert excinfo.value.message == "Fallo de ejecucion en tool 'convert_document': RuntimeError"
