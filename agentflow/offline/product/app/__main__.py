"""Run with: python -m app  (env: PORT, HOST, DATABASE_PATH)."""

from __future__ import annotations

import argparse
import os

from .server import make_server


def main() -> None:
    ap = argparse.ArgumentParser(description="Reference URL shortener")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--db", default=os.environ.get("DATABASE_PATH", "shortener.db"))
    args = ap.parse_args()
    server = make_server(args.host, args.port, args.db)
    print(f"listening on http://{args.host}:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
