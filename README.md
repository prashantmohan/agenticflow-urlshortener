# agentflow

A spec-driven agentic SDLC harness. It turns a requirement into a reviewable engineering outcome through gated, auditable, budget-bounded stages, with a human decision wherever autonomy should stop. The first scenario it builds is a Bitly-style URL shortener.

## Run it with no key (offline provider)

`provider: offline` runs the whole pipeline with **no API key and no network**: requirements, spec gate, plan, one Coder step per task, tests, release smoke test, deploy gate, deploy instructions and a summary. It serves a bundled reference shortener (Python standard library only, so there is nothing to install for it). It tests the harness. **It is not a model and not Tier C**; every report says so.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"            # or: pip install pydantic click pyyaml requests pytest ruff mypy
python -m agentflow run scenarios/greenfield.md --provider offline --run-id try1
#   ... pauses at the deploy gate (approve it at the prompt, or:)
python -m agentflow approve try1-apr-0001 --decision approve
python -m agentflow resume try1 --provider offline
cat runs/try1/SUMMARY.md
cd runs/try1/workspace && python -m app --port 8000    # the generated shortener; open http://127.0.0.1:8000
```

One command does all of the above and then starts the shortener: `scripts/try_offline.sh [PORT]`.

Choose the provider any of three ways. A later one wins:

1. `provider:` in `agentflow.yaml` (`offline`, `gemini`, `anthropic`, `fixture`)
2. the `AGENTFLOW_PROVIDER` environment variable
3. the `--provider` flag

`offline_bundle:` (or `AGENTFLOW_OFFLINE_BUNDLE`) points at another bundle directory; `release_docker: true` also runs `docker build` in the release stage.

## Brownfield: change the product you already have (M1)

A brownfield run starts from an existing product folder, plans a delta, changes it, and refuses to release if the product's own tests regress. Offline, the baseline defaults to the bundled greenfield product, so the whole thing needs no key:

```bash
python -m agentflow run scenarios/brownfield.md --scenario brownfield --provider offline --run-id b1 --no-prompt
#   pauses at the MIGRATION gate: the summary names migrations/001_add_title.sql and flags DESTRUCTIVE statements
python -m agentflow web --provider offline          # operator page on http://127.0.0.1:8700
#   open the page, read the pending approval, approve / reject / edit / abort, then press "Resume run"
#   (or on the command line: agentflow approve b1-apr-0001 --decision approve; agentflow resume b1 --provider offline)
```

Use your own product with `--baseline <folder>` (it must contain `tests/test_*.py`). The harness keeps a pristine copy and hashes every file; the Tester re-runs the **pristine** baseline tests against the changed code, and a baseline test that was edited or deleted blocks the release.

What the offline brownfield change adds to the shortener: custom aliases and titles, an alias-availability check, a link list, ordered SQL migrations, shard-ready storage, read routing with fallback, a bounded cache, an isolated asynchronous click pipeline, and an operator report at `/operator`. The scale-out experiment (`results/scaleout.md`) ran at 1, 2 and 4 replicas on a 2-core sandbox: 2 replicas gave about 1.7x, 4 gave 1.4x, so it **did not scale past the cores available** and is not evidence for or against Tier D. "Capable of D" here means the seams exist and are tested, nothing more.

Operator page rules: binds to 127.0.0.1; every value is HTML-escaped; decisions need a per-process token and a local Host/Origin; the first decision wins, as on the command line.

### Input safety

URLs, aliases, titles, bodies and headers are validated (the product refuses `http:// + delete * from 1`, spaces, control characters, CRLF, credentials and non-http schemes; SQL text inside a valid URL is stored as data; malformed requests never return a 500). The Tester also runs a security scan over generated code (string-built SQL, `shell=True`, `eval`, `pickle`, key-shaped literals). Known limits: non-ASCII URLs must be percent-encoded or punycode; there is no rate limiting or DoS protection.

## Ambiguous: a vague requirement, answered by a human (M2)

Seed prompt: "Make the shortener safe and enterprise-ready for business customers."

```bash
agentflow run scenarios/ambiguous.md --scenario ambiguous --provider offline --no-prompt --run-id a1
agentflow approvals                      # lists 5 questions (Q-1..Q-5) and 1 conflict (C-1)
agentflow approve a1-apr-0001 --decision approve --comment $'Q-1: 1\nC-1: A'   # others take the default
agentflow resume a1 --provider offline   # plans, builds, verifies (about 3 minutes), stops at the deploy gate
agentflow approve a1-apr-0002 --decision approve && agentflow resume a1 --provider offline
```

The run pauses before any planning. Answers are option text, a number, a letter or `default`;
unanswered items take the recommended default, and every decision is recorded with its source
(human or default) in `answers.json` and the spec. After two answer rounds a still-ambiguous
spec stops at a gate. The result is a business layer on the shortener: accounts, workspaces,
four roles (Owner, Admin, Editor, Viewer), team management, an activity log and a web app at
`/app`. Run the finished product from `runs/a1/workspace` with `python -m app --port 8000`.

Limits: the offline build is canned, so it always builds the four-role design whatever you
answer; only a live model adapts to answers. No email delivery, password reset, SSO, MFA or
billing. Sign-in throttling is per email, not per address.

## Parallel branches, rollback and reliability metrics (M3)

- **Parallel branches with a join.** Tasks whose dependencies are done and whose file scopes do not overlap are generated at the same time (`max_parallel`, default 3; set 1 for one at a time). Nothing is applied until every branch has returned; results are then applied in plan order, so the outcome is the same on every run. A failed branch costs only its own attempt. In the offline brownfield run, B2 and B3 run as one group.
- **Rollback.** Before the Coder writes a file it records what was there (`journal/`). `agentflow rollback RUN --to TASK` undoes every task applied after TASK (newest first) and leaves the run ready for `agentflow resume`; `--all` restores the pre-run workspace. A run that fails or is aborted is rolled back automatically, and the work is kept in `rolled_back_workspace/` as evidence (`rollback_on_failure`, default on). The brownfield baseline copy is never touched.
- **Reliability.** `agentflow report RUN` adds retries, rollbacks, parallel time saved and MTTR (mean time from a failed attempt or failed verdict to the next success). `agentflow report --all` gives the success rate (completed over finished runs), retries and rollbacks per run, mean MTTR and active latency across a runs folder.

Limits: only the model calls run concurrently, and the offline provider answers instantly, so the speed-up is shown by tests with a slow fake provider, not by the offline demo. A held migration change is one at a time; other held branches are regenerated later. Rollback undoes workspace files only; nothing outside the workspace changes during a run, and `deploy` only writes instructions.

## Status

| Area | State |
|---|---|
| Specs, constitution, roadmap, task breakdown | Done (`specs/`) |
| Harness (T01 to T13), Coder, Tester, Release, reporting (T14 to T16), offline provider and bundle (T18, T19), offline end-to-end run (T20) | Done and tested |
| Live greenfield run with a model, Tier C evidence, baseline tag (T17) | **Not done.** Needs a key and a machine that can install FastAPI, Redis and Postgres packages |
| M1: brownfield mode, regression and migration gates, operator web page, product v2, scale-out experiment, input-safety tests | Done and tested for the **offline reference** |
| M2 (ambiguous scenario) | Not started |

M0 exit test: items 1 to 5 hold for the **offline reference**. They do not yet hold for a model-generated Tier C product.

### What has and has not been verified

- Verified by tests: the harness, the stages above, and the offline run end to end, including record and replay with no provider, and the generated product's own tests.
- Verified by the smoke test: the reference product starts, creates a link, redirects with 302, counts the click, reports p50/p90/p99/p100, and a 200-request local load test has zero errors. Those latencies are for the machine that ran it.
- **Not** verified: the Gemini and Anthropic providers against the live services (fake HTTP session only; the Gemini model alias is a placeholder), coverage (not measured), the Docker build (off by default; skipped when Docker is absent), and anything at Tier C scale.
- The Tester runs `ruff` only when it is installed, and reports it as skipped otherwise.

## Other ways to run

Walk the control flow with canned responses: `python -m agentflow run scenarios/greenfield.md --run-id demo --until executing --provider fixture --fixture tests/fixtures/demo.json --no-prompt`, then `approvals`, `approve`, `resume`, `report`.

With a real key (untested against the live API): `export GEMINI_API_KEY=...` and `python -m agentflow run scenarios/greenfield.md --run-id first --mode record`. Later `--mode replay --cache-dir runs/first/llm_cache` re-runs it with no key and no network.

## Future work

These are planned and **not built**. Nothing below is claimed as done anywhere else in this repository.

### Browser extension
- A small extension so a person can create and manage short links from any page: shorten the current tab, copy the result, and see its click count.
- It would call the same versioned API the Shortline web app uses, with the same roles and permissions, and no model call in the request path.
- It would be built through the same pipeline: a requirement, a spec, tasks, tests, and the human gates.

### Sandboxed releases with no human in the loop
Today the deploy gate can never be auto-approved. That is a deliberate rule, and the ideas below would only be allowed to relax it for a sandbox, not for real environments.
- Run generated code in an isolated sandbox (a container with no network, a read-only baseline, and CPU, memory and time limits) instead of in the operator's process. The Tester and Release stages run there first.
- Add an unattended release path that deploys only into that sandbox or a throwaway preview environment. It would need to pass the full tester verdict, the regression gate, the security scan and the smoke and load test, with an automatic rollback built on the M3 journal.
- Keep a policy file that says what may go without a human (for example, sandbox deploys and low-risk changes). Production, schema migrations, budget overruns and unanswered ambiguity would still stop for a person.
- Record every unattended decision in the audit log with its policy rule, and report how often unattended releases succeed, roll back or get stopped.
- Open question: what evidence is enough to trust an unattended release. This should be settled by running it against a sandbox long before it touches anything real.

Other open items: a run with a live model, automatic provider failover, re-planning only the affected tasks, a free-host deploy behind the human gate, coverage measurement and a Docker build run.

## How the spec-driven loop works

1. A requirement gets an ID (`OR-nn`) in `specs/<milestone>/spec.md`.
2. A task in `tasks.md` cites it (`satisfies:`) and names its test files.
3. The task is built and tested, then marked `done`.
4. `agentflow trace` fails if a requirement has no task, a task cites nothing real, a done task's tests are missing, or a done task depends on unfinished work. It runs in `make check`.

Rules for every task and agent are in `specs/constitution.md`.

## Layout

```
specs/            constitution, roadmap, per-milestone spec, plan and tasks
scenarios/        requirement text fed to the pipeline
agentflow/        the harness (schemas, llm/, gates, approvals, machine, agents/, cli)
tests/            tests for the harness, the stages and the offline end-to-end run
```
