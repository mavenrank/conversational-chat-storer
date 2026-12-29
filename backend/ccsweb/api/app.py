"""Application factory."""

from __future__ import annotations

import hmac
import logging
import mimetypes
import time
from contextlib import asynccontextmanager
from functools import cache
from ipaddress import ip_address
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

from ccsweb.api.routes import router, start_background, stop_background
from ccsweb.config import access_token, allowed_clients, extra_hosts, get_settings


def _loopback(host: str | None) -> bool:
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


#: Header the web app adds to every change it asks for. A form on another site
#: cannot set it, and a script on another site would need a CORS preflight,
#: which only the dev server's origins pass.
WRITE_HEADER = "X-CCS-Request"

#: Body types a plain HTML form can send without a preflight.
_FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data", "text/plain")


def allowed_hosts(server: tuple[str, int | None] | None) -> set[str]:
    """``Host`` values this socket answers to; anything else is DNS rebinding.

    A page on another domain can point its name at 127.0.0.1 or a tailnet
    address and become same-origin with CCS; its requests still carry that
    domain in ``Host``. Only the addresses CCS is actually reached by pass:
    loopback names, the address of the socket the request arrived on, and any
    names listed in ``CCSWEB_ALLOWED_HOSTS`` (a MagicDNS name, say).
    """
    hosts: set[str] = set()
    port = server[1] if server else None
    names = {"127.0.0.1", "localhost", "[::1]"}
    if server and server[0]:
        bound = server[0]
        names.add(f"[{bound}]" if ":" in bound else bound)
    names |= {h.lower() for h in extra_hosts()}
    for name in names:
        if port:
            hosts.add(f"{name}:{port}".lower())
        if port in (None, 80):
            hosts.add(name.lower())
    return hosts


def _network_socket(server: tuple[str, int | None] | None) -> bool:
    """Whether the request arrived on a non-loopback address (the tailnet listener)."""
    try:
        return server is not None and not ip_address(server[0]).is_loopback
    except ValueError:
        return False  # a name, as in tests; real sockets report an address


def _origin_ok(origin: str, hosts: set[str], cors: list[str]) -> bool:
    if origin in cors:
        return True
    scheme, _, rest = origin.partition("://")
    return scheme in ("http", "https") and rest.lower() in hosts


#: Bumped when a response shape changes; peers and the browser cache read it.
API_SCHEMA = "2"


@cache
def _version() -> str:
    version_file = Path(__file__).resolve().parents[3] / "VERSION.txt"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    start_background()
    try:
        yield
    finally:
        stop_background()


access_logger = logging.getLogger("ccsweb.access")


class AccessLog:
    """One line per request: caller, method, path, status, bytes sent and time taken.

    Uvicorn's own access log has no timestamps or sizes, which is what you need to
    tell a machine that polls too often from one that sends too much.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        sent = 0
        status = 0

        async def counting_send(message):
            nonlocal sent, status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                sent += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, counting_send)
        finally:
            client = scope.get("client") or ("-", 0)
            query = scope.get("query_string", b"").decode("latin-1")
            path = scope.get("path", "") + (f"?{query}" if query else "")
            access_logger.info(
                "%s %s %s %d %dB %.0fms",
                client[0],
                scope.get("method", "-"),
                path[:300],
                status,
                sent,
                (time.perf_counter() - started) * 1000,
            )


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="CCS",
        description="Unified viewer for AI coding-tool chat history.",
        version=_version(),
        lifespan=_lifespan,
    )
    # Listings and transcripts are large, repetitive JSON; gzip shrinks them 5-10x.
    # Starlette leaves the event stream uncompressed so events are not buffered.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["*"],
        expose_headers=["ETag"],
    )
    app.include_router(router)

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        # Chat history is private: anything not on this machine must be an
        # allowed tailnet device or present the shared token.
        server = request.scope.get("server")
        hosts = allowed_hosts(server)
        if request.headers.get("host", "").lower() not in hosts:
            return JSONResponse({"detail": "unknown host"}, status_code=421)
        host = request.client.host if request.client else None
        # Loopback is trusted only on the loopback socket: a request reaching the
        # tailnet address gets the rules for other machines, even from this one.
        local = _loopback(host) and not _network_socket(server)
        writing = request.method not in ("GET", "HEAD", "OPTIONS")
        if not local and writing:
            # Other machines only read; archiving and repricing stay local.
            return JSONResponse({"detail": "read-only for other machines"}, status_code=405)
        if writing:
            # Cross-site requests to 127.0.0.1: the browser would send them, so
            # only the web app's own requests may change anything.
            origin = request.headers.get("origin")
            content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if (
                request.headers.get(WRITE_HEADER) != "1"
                or (origin is not None and not _origin_ok(origin, hosts, settings.cors_origins))
                or content_type in _FORM_TYPES
            ):
                return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        if not local and host not in allowed_clients():
            token = access_token()
            sent = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not token or not hmac.compare_digest(sent, token):
                return JSONResponse({"detail": "token required"}, status_code=401)
        response = await call_next(request)
        # Peers learn each other's version from answers they already fetch.
        response.headers["X-CCS-Version"] = _version()
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": _version(), "schema": API_SCHEMA}

    _serve_web_app(app, ui_dir())
    # Outermost, so refused requests are logged too, with what they were sent.
    app.add_middleware(AccessLog)
    return app


def ui_dir() -> Path:
    """The built web app (``bun run build``); ``CCSWEB_UI_DIR`` overrides."""
    import os

    raw = os.environ.get("CCSWEB_UI_DIR")
    return Path(raw) if raw else Path(__file__).resolve().parents[3] / "frontend" / "dist"


def _serve_web_app(app: FastAPI, root: Path) -> None:
    """Serve the built app, so links like ``/chat/<id>`` work without the dev server.

    Files are served as they are; any other path that is not the API gets
    ``index.html`` and the app's router takes over.
    """
    root = root.resolve()
    # Windows' registry may not know this one; browsers expect it for the PWA manifest.
    mimetypes.add_type("application/manifest+json", ".webmanifest")

    @app.get("/{path:path}", include_in_schema=False)
    def web_app(path: str):
        if path.startswith("api/") or path == "api":
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        index = root / "index.html"
        if not index.is_file():
            return JSONResponse(
                {"detail": "The web app is not built; run `bun run build` in frontend."},
                status_code=404,
            )
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            # Fingerprinted assets never change; the page itself always revalidates.
            cache = (
                "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            )
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
