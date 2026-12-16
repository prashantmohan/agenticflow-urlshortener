# M1 plan

## Module map

```
agentflow/
  brownfield.py     baseline seeding, hashes, regression run, protected-file check   (OR-101, OR-103)
  migrations.py     destructive-statement lint for gate summaries                    (OR-104)
  web.py            operator page: viewer, decide, resume                            (OR-105, OR-106)
  offline/brownfield/  bundle.json + product overlay (changed and new files only)    (OR-116)
```

Product overlay (offline bundle), built on top of the baseline in this order:

| Task | Files | Why this order |
|---|---|---|
| B1 | `migrations/001_add_title.sql`, `app/migrate.py` | The gated change comes first so the human decision happens before anything depends on it. |
| B2 | `app/shard.py`, `app/cache.py`, `app/clickpipe.py`, `app/rollup.py` | New modules only; nothing existing changes yet. |
| B3 | `app/store.py` | One edit wires titles, shards, readers, cache and the analytics store. Editing it once avoids intermediate versions. |
| B4 | `app/server.py`, `app/__main__.py` | API, page and operator report. |
| B5 | `scaleout.py`, `Dockerfile`, `docker-compose.yml`, `README.md` | Experiment and packaging. |

## Decisions

- **Baseline tests stay as the contract.** `Store()` keeps its signature and `store._db` stays the primary connection, because a baseline test reads it. New behaviour is opt-in by configuration (`DATABASE_SHARDS`, `ANALYTICS_PATH`, `ASYNC_CLICKS`, `READ_REPLICAS`), so defaults behave as v1.
- **Regression run uses the pristine tests.** The harness copies the baseline `tests/` into a scratch directory beside the new `app/` and runs them there, so a Coder cannot pass by editing a test.
- **The web page uses the standard library** (`http.server`), so it adds no dependency. POSTs need a token printed at start-up; pages bind to 127.0.0.1.
- **Offline replicas are processes.** The experiment starts N server processes on one set of SQLite files (WAL mode) and spreads load across them from the client side, so a proxy is not the bottleneck being measured.
- **The experiment reports whatever it measures,** including no scaling.

## Risks

1. SQLite write contention may cap scaling at 4 processes; the report must say so rather than hide it.
2. Python load generators can be the bottleneck. The experiment uses several load processes and records the core count.
3. The offline brownfield path proves the harness, not a model's ability to modify code.
