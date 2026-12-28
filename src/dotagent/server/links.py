"""Where the server is."""

# As the guard's, which is not imported here: it loads most of the daemon, and the watchdog looks every minute (item
# 4392).
API_ROOT: str = "/api"


def base_url(host: str, port: int) -> str:
    bracketed: str = f"[{host}]" if ":" in host else host
    return f"http://{bracketed}:{port}"


def health_url(host: str, port: int) -> str:
    return f"{base_url(host, port)}{API_ROOT}/health"


def status_url(host: str, port: int) -> str:
    return f"{base_url(host, port)}{API_ROOT}/status"
