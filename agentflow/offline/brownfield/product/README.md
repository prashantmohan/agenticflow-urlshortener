# Reference URL shortener (version 2)

Standard library only. No install step.

    python -m app --port 8000            # then open http://127.0.0.1:8000
    python -m pytest -q                  # tests (the version 1 tests are unchanged)
    python loadtest.py --url http://127.0.0.1:8000 --requests 500
    python scaleout.py                   # 1, 2 and 4 replicas; writes results/scaleout.*

## What changed in version 2

- **Custom names.** Create takes `alias` and `title`; `GET /api/aliases/{name}` says free, taken,
  invalid or reserved; `GET /api/links?limit=N` lists recent links. The page has name and title
  fields with a live availability check. Existing links keep working.
- **Migrations.** `migrations/NNN_name.sql`, applied once each and recorded in `schema_migrations`.
  `001_add_title.sql` adds the `title` column.
- **Scale seams** (all opt in; the defaults behave like version 1):
  - `DATABASE_SHARDS=N` partitions links across N files by a stable hash of the code.
  - `READ_REPLICAS=N` opens N read-only connections per shard; a miss falls back to the primary.
  - `ANALYTICS_PATH=file` keeps clicks and request records in a separate store.
  - `ASYNC_CLICKS=1` writes them in batches off the request path; overflow is dropped and counted.
  - Hot links are cached (`CACHE_SIZE`, 30 s); the hit ratio is reported.
- **Operator report.** `GET /api/operator/report?minutes=60` and the page `/operator`: per-minute
  requests, failure rate, p50/p90/p99/p100, cache hit ratio, click-pipeline lag.

## What this is not

A single-machine reference. "Capable of Tier D" means the seams above exist and are tested;
`scaleout.py` reports what scaling it measured on this machine, including no scaling. Replica lag
is simulated in tests only. There are no accounts or API keys.
