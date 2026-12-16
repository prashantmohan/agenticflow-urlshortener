Build a Bitly-style URL shortener that we can host as a product.

Users register, log in and create API keys. They create short links from long URLs, optionally with a custom alias and an expiry, and manage (list, edit, delete) their own links through both a documented REST API and a simple web UI. Visiting a short link redirects to the destination. Owners see per-link analytics: total clicks, clicks over time, top referrers, and device and browser breakdowns. Operators get a platform report covering request volume, success and failure rates, latency at p50, p90, p99 and p100, cache hit ratio, click-pipeline lag, active users and abuse signals.

Target scale: 400 peak redirects per second with p95 under 50 ms, using at least three stateless app replicas, a shared cache and an asynchronous click pipeline that never blocks a redirect. Analytics failures must not break redirects.

Constraints: Python. No LLM calls in any runtime path. Must run with `docker compose up` and also deploy to a free hosting tier through a single `DATABASE_URL` setting. No payments or cards in this phase. Keep a `plan` field on accounts and read quotas from per-plan configuration so billing can be added later.
