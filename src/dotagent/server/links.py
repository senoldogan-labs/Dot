"""Where the server is."""

from dotagent.server.guard import API_ROOT


def base_url(host: str, port: int) -> str:
    bracketed: str = f"[{host}]" if ":" in host else host
    return f"http://{bracketed}:{port}"


def health_url(host: str, port: int) -> str:
    return f"{base_url(host, port)}{API_ROOT}/health"


def status_url(host: str, port: int) -> str:
    return f"{base_url(host, port)}{API_ROOT}/status"
