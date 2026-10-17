from __future__ import annotations


class McpDemoException(Exception):
    """Excepcion base de la aplicacion."""

    def __init__(self, message: str, status_code: int = 500, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class GitHubApiException(McpDemoException):
    """Fallo en la peticion contra la API de GitHub."""

    def __init__(self, message: str, status_code: int = 502, details: dict | None = None):
        super().__init__(message, status_code=status_code, details=details)


class GitHubRateLimitException(GitHubApiException):
    """Superado el limite de peticiones de GitHub."""

    def __init__(self, message: str = "Limite de peticiones de GitHub excedido", details: dict | None = None):
        super().__init__(message, status_code=429, details=details)


class GitHubResourceNotFoundException(GitHubApiException):
    """Repositorio o usuario no encontrado en GitHub."""

    def __init__(self, message: str = "Recurso no encontrado en GitHub", details: dict | None = None):
        super().__init__(message, status_code=404, details=details)


class GitHubValidationException(GitHubApiException, ValueError):
    """Identificador de usuario, organizacion o repositorio no valido."""

    def __init__(self, message: str = "Identificador de GitHub no valido", details: dict | None = None):
        super().__init__(message, status_code=400, details=details)



class DocumentProcessingException(McpDemoException):
    """Error al generar o procesar un documento."""

    def __init__(self, message: str, status_code: int = 400, details: dict | None = None):
        super().__init__(message, status_code=status_code, details=details)


class EntityNotFoundException(McpDemoException):
    """Entidad no encontrada en base de datos."""

    def __init__(self, entity_name: str, identifier: str):
        super().__init__(f"{entity_name} con identificador '{identifier}' no encontrado", status_code=404)


class McpToolError(McpDemoException):
    """La tool MCP termino con error de ejecucion."""

    def __init__(self, message: str):
        super().__init__(message, status_code=502)
