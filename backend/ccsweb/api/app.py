"""Application factory."""

from __future__ import annotations

import hmac
import mimetypes
from contextlib import asynccontextmanager
from functools import cache
from ipaddress import ip_address
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

from ccsweb.api.routes import router, start_background, stop_background
from ccsweb.config import access_token, allowed_clients, get_settings


def _loopback(host: str | None) -> bool:
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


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
        host = request.client.host if request.client else None
        if not _loopback(host) and request.method not in ("GET", "HEAD", "OPTIONS"):
            # Other machines only read; archiving and repricing stay local.
            return JSONResponse({"detail": "read-only for other machines"}, status_code=405)
        if not _loopback(host) and host not in allowed_clients():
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
