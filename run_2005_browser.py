"""Entry point for the Retro 2005 Google Search Browser."""

from __future__ import annotations

import argparse
import os

from retro_browser.server import run_server


def main() -> None:
    default_host = os.environ.get("HOST", "127.0.0.1")
    default_port = int(os.environ.get("PORT", "2005"))
    parser = argparse.ArgumentParser(
        description="Launch a 2005 Windows Me + Internet Explorer + Google Search browser powered by the Wayback Machine."
    )
    parser.add_argument("--host", default=default_host, help="Host interface to bind (default: HOST env or 127.0.0.1)")
    parser.add_argument("--port", type=int, default=default_port, help="Port to listen on (default: PORT env or 2005)")
    parser.add_argument("--no-open", action="store_true", help="Do not automatically open the browser tab")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    main()
