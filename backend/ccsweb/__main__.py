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

    from ccsweb.config import access_token, allowed_clients

    try:
        loopback = ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if not loopback and not access_token() and not allowed_clients():
        parser.error(
            "refusing to serve chat history on a network address without access control: "
            "list trusted Tailscale IPs in CCSWEB_ALLOW_FROM (or ~/.ccsweb/allow), "
            "or set CCSWEB_TOKEN"
        )

    import uvicorn

    uvicorn.run(
        "ccsweb.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        # Access control trusts the socket address only. Uvicorn would otherwise
        # take X-Forwarded-For from loopback (or anyone, if FORWARDED_ALLOW_IPS=*),
        # letting a forwarded header pose as an allowed machine.
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
