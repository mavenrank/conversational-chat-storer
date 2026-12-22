"""``python -m ccsweb`` / ``ccsweb`` entry point."""

from __future__ import annotations

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ccsweb API server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    from ipaddress import ip_address

    from ccsweb.config import access_token

    try:
        loopback = ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if not loopback and not access_token():
        parser.error(
            "refusing to serve chat history on a network address without a token: "
            "set CCSWEB_TOKEN or write one to ~/.ccsweb/token"
        )

    import uvicorn

    uvicorn.run(
        "ccsweb.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
