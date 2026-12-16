"""Run with: python -m app

Environment (flags win): PORT, HOST, DATABASE_PATH, ACCOUNTS_PATH, DATABASE_SHARDS, ANALYTICS_PATH,
ASYNC_CLICKS (1 to enable), READ_REPLICAS, CACHE_SIZE, PORTAL_SECURE_COOKIES (1 behind https).
The web app for business customers is at /app.
"""

from __future__ import annotations

import argparse
import os

from .portal import make_portal_server


def main() -> None:
    env = os.environ.get
    ap = argparse.ArgumentParser(description="Reference URL shortener with accounts and roles")
    ap.add_argument("--host", default=env("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(env("PORT", "8000")))
    ap.add_argument("--db", default=env("DATABASE_PATH", "shortener.db"))
    ap.add_argument("--accounts", default=env("ACCOUNTS_PATH", "accounts.db"))
    ap.add_argument("--shards", type=int, default=int(env("DATABASE_SHARDS", "1")))
    ap.add_argument("--analytics", default=env("ANALYTICS_PATH") or None)
    ap.add_argument("--async-clicks", action="store_true", default=env("ASYNC_CLICKS") == "1")
    ap.add_argument("--read-replicas", type=int, default=int(env("READ_REPLICAS", "0")))
    ap.add_argument("--cache-size", type=int, default=int(env("CACHE_SIZE", "10000")))
    args = ap.parse_args()
    server = make_portal_server(
        args.host,
        args.port,
        args.db,
        accounts_path=args.accounts,
        shards=args.shards,
        analytics_path=args.analytics,
        async_clicks=args.async_clicks,
        read_replicas=args.read_replicas,
        cache_size=args.cache_size,
    )
    host, port = args.host, server.server_address[1]
    print(f"listening on http://{host}:{port}  (web app: http://{host}:{port}/app)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.store.close()
        server.accounts.close()


if __name__ == "__main__":
    main()
