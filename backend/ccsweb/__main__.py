"""``python -m ccsweb`` / ``ccsweb`` entry point."""

from __future__ import annotations

import argparse
import sys

MAINTENANCE = {"fleet-export", "purge-private", "fleet-shred"}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in MAINTENANCE:
        from ccsweb.fleetpurge import main as maintenance

        maintenance(sys.argv[1:])
        return
    parser = argparse.ArgumentParser(description="Run the ccsweb API server.")
    parser.add_argument(
        "--host",
        action="append",
        help="address to listen on; repeat for more than one (default 127.0.0.1). "
        "Never 0.0.0.0: give each address, loopback and tailnet, explicitly.",
    )
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    hosts = args.host or ["127.0.0.1"]

    from ipaddress import ip_address

    from ccsweb.config import access_token, allowed_clients

    def loopback(host: str) -> bool:
        try:
            return ip_address(host).is_loopback
        except ValueError:
            return host == "localhost"

    for host in hosts:
        try:
            if ip_address(host).is_unspecified:
                parser.error(f"refusing to listen on {host}: name each address instead")
        except ValueError:
            pass
    if not all(loopback(h) for h in hosts) and not access_token() and not allowed_clients():
        parser.error(
            "refusing to serve chat history on a network address without access control: "
            "list trusted Tailscale IPs in CCSWEB_ALLOW_FROM (or ~/.ccsweb/allow), "
            "or set CCSWEB_TOKEN"
        )

    import logging

    import uvicorn

    from ccsweb import quiet
    from ccsweb.config import get_settings

    if not args.reload:
        home = get_settings().archive_root.parent
        if not quiet.single_instance(home):
            print(f"Another ccsweb is already serving {home}; not starting a second.")
            sys.exit(3)
        applied = quiet.lower_priority(cpu_cap_percent=_cpu_cap())
    else:
        applied = []
    stamp = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=stamp, datefmt="%Y-%m-%d %H:%M:%S")
    # One line per file change is noise; the indexer says what it read.
    logging.getLogger("watchfiles").setLevel(logging.WARNING)
    from ccsweb.version import version

    logging.getLogger("ccsweb").info(
        "ccsweb %s starting on %s, port %d", version(), ", ".join(hosts), args.port
    )
    if applied:
        logging.getLogger("ccsweb").info("Running in the background: %s", ", ".join(applied))
    # Every line gets a timestamp; requests are logged by ccsweb.api.app.AccessLog.
    log_config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"stamped": {"format": stamp, "datefmt": "%Y-%m-%d %H:%M:%S"}},
        "handlers": {"out": {"class": "logging.StreamHandler", "formatter": "stamped"}},
        "loggers": {
            "uvicorn": {"handlers": ["out"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["out"], "level": "INFO", "propagate": False},
        },
    }

    # Access control trusts the socket address only. Uvicorn would otherwise
    # take X-Forwarded-For from loopback (or anyone, if FORWARDED_ALLOW_IPS=*),
    # letting a forwarded header pose as an allowed machine.
    if len(hosts) == 1 or args.reload:
        uvicorn.run(
            "ccsweb.api.app:app",
            host=hosts[0],
            port=args.port,
            reload=args.reload,
            proxy_headers=False,
            log_config=log_config,
            access_log=False,
        )
        return

    import socket

    # One server on several exact addresses (loopback plus the tailnet IP). Each
    # request knows which socket it came in on; see require_token in api/app.py.
    sockets = []
    for host in hosts:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        if sys.platform != "win32":
            # Lets a restart take the port back while the old connections close.
            # Not on Windows, where it would let another program bind the same port.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, args.port))
        sockets.append(sock)
    config = uvicorn.Config(
        "ccsweb.api.app:app",
        port=args.port,
        proxy_headers=False,
        log_config=log_config,
        access_log=False,
    )
    uvicorn.Server(config).run(sockets=sockets)


def _cpu_cap() -> int:
    """Percent of the whole machine the server may use (``CCSWEB_CPU_CAP``, default 10)."""
    import os

    try:
        return max(1, min(100, int(os.environ.get("CCSWEB_CPU_CAP", "10"))))
    except ValueError:
        return 10


if __name__ == "__main__":
    main()
