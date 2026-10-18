"""Alias de compatibilidad: ``app.mcp_server`` es el mismo modulo que ``app.mcp.server``.

Antes era una copia literal del servidor; cualquier correccion aplicada solo en
uno de los dos ficheros divergia en silencio. Se registra el modulo real bajo
este nombre para que ``import app.mcp_server`` y los monkeypatch de los tests
actuen sobre las mismas instancias (``mcp``, ``github_service``...).
"""

import sys

from app.mcp import server as _server

sys.modules[__name__] = _server
