# M0 plan

## Module map

```
agentflow/
  schemas.py      typed artifacts and plan validators            (OR-02, OR-03)
  runstore.py     run folder, atomic state                       (OR-01)
  audit.py        append-only log, redaction                     (OR-09)
  config.py       stages, pricing, gate thresholds               (OR-05, OR-06)
  llm/            base, providers, budget, client                (OR-04, OR-05)
  gates.py        gate rules                                     (OR-06)
  approvals.py    file-based approval service                    (OR-07)
  scope.py        glob matching and scope guard                  (OR-10)
  machine.py      stages, transitions, pause and resume          (OR-08)
  report.py       percentiles and run report                     (OR-12)
  agents/         JSON agent harness, Requirements, Planner      (OR-13, OR-14)
  trace.py        spec to task to test traceability              (OR-18)
  offline/        keyless provider and reference product bundle  (OR-21)
  agents/coder.py, tester.py, release.py                         (OR-15, OR-16, OR-17)
  cli.py          commands                                       (OR-11)
```

## Decisions

- **Handlers are injected.** The orchestrator knows stages and gates; it does not know agents. Tests drive it with stub handlers, and a stage with no handler fails the run with a clear reason instead of faking progress.
- **Pause, don't block.** A gate saves state and exits. A decision from any interface lets `resume` continue, so the CLI and the future web page share one code path.
- **First decision wins.** Decisions are written with exclusive file creation, so two interfaces cannot both decide.
- **Replay keys.** A call is keyed by a hash of stage, model, system prompt and prompt. Replay mode reads only that cache.
- **Fixture provider.** A deterministic provider for tests and the CLI demo. It is named `fixture` everywhere it appears and its output is never recorded as a real run.
- **Unknown model prices are refused.** A silently free model would punch a hole in the budget guard.

## Environment constraints found in this build session

- Installed: pydantic, click, pyyaml, requests, jinja2, starlette, pytest, ruff, mypy, docker CLI, redis-server, psql.
- Not installed, and installs are refused here: fastapi, sqlalchemy, httpx, redis-py, coverage, pytest-cov, the Google and Anthropic SDKs.
- Consequence: the harness (stdlib, pydantic, click, requests) is built and tested here. Providers call the Gemini and Anthropic REST APIs with `requests`, so no SDK is needed, but they are unit-tested against a fake HTTP session only.
- Decision D1 (resolved): see below. Original text: the stack of the generated shortener (agreed as FastAPI, SQLAlchemy, Redis, Postgres) cannot be exercised end to end in this sandbox. Tasks T14 to T17 need an environment that can install those packages.

## D1 resolution: the offline reference product

- The `offline` provider (OR-21) serves a bundled reference shortener written with the Python standard library only (`http.server`, `sqlite3`, `unittest`-style pytest tests). It needs no install, so it runs in this sandbox and on any laptop.
- It is a **functional reference, not Tier C**. It is single process with SQLite, 7-character base62 codes, 302 redirects, click analytics (referrer, device) and an operator metrics endpoint with p50, p90, p99 and p100 latency. Its load-test numbers are reported as measured on the local machine and are not claimed as Tier C.
- A live provider is still expected to generate the FastAPI, SQLAlchemy, Redis and Postgres Tier C product. That path is unverified in this build.
- The Coder agent returns whole-file contents per task. The harness computes the diff, so a model never has to produce a patch that applies cleanly.
- The Release agent and the reporting stage are deterministic and make no LLM calls (constitution rule 4 and cost control).
- Local deploy means: the smoke test starts the product on a free port, exercises it, and stops it. The deploy step writes run instructions. It never starts a service the user did not ask for.

## Risks

1. Free-tier request caps may throttle agent runs. Mitigation: record once, replay after.
2. A weaker model may fail the Coder tasks. Mitigation: small task slices, bounded repair, a human-authored patch path that is logged as human-authored.
3. The load test and scale-out numbers depend on the machine. Mitigation: record machine specs in the report.
