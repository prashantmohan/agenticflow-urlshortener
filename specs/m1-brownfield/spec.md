# M1 specification: Brownfield (scale toward Tier D, custom names, operator web page)

Starts from the tagged M0 release. The product under change is the greenfield output; the harness gains a brownfield mode and an operator web page.

## Requirements

### Harness
- **OR-101** Brownfield input: `agentflow run --scenario brownfield --baseline <dir>` seeds the run workspace from a copy of the baseline product and records a hash of every baseline file. With no `--baseline`, the offline provider seeds from its bundled greenfield product.
- **OR-102** The Requirements and Planner agents receive the baseline's file list and the baseline test names, produce a delta spec (only changed or new behaviour), and plan tasks whose file scope names existing and new files.
- **OR-103** Regression gate: before a brownfield run can release, the baseline's own test files, taken from the pristine copy, must pass against the new code. A failure sends the blamed task back through the fix loop. A baseline test file that is modified or removed is reported in the verdict and blocks the release.
- **OR-104** Migration gate: any task that adds or changes a migration or `.sql` file is held for a human decision before it is applied. The gate summary lists the migration files and flags destructive statements (`DROP`, `DELETE`, `TRUNCATE`, `ALTER ... DROP`) as DESTRUCTIVE.
- **OR-105** Operator web page: `agentflow web` serves a local page that lists runs, shows one run (stage, spec summary, tasks, diffs, test and release evidence, report) and lists pending approvals. It binds to 127.0.0.1 by default.
- **OR-106** Deciding on the page: the page can approve, reject, edit or abort a pending approval with a comment, and resume the run. It uses the same approval service as the CLI, so the first decision wins. State-changing requests need a per-process token, and every value shown is HTML-escaped.

### Product changes (what the brownfield scenario asks for)
- **OR-107** Custom names: create accepts an alias and a title in the API and the web page; an availability check endpoint reports free, taken, invalid or reserved; a list endpoint returns recent links with titles. Existing links keep working.
- **OR-108** Migrations: schema changes ship as ordered `migrations/NNN_name.sql` files, applied once each and recorded; re-applying is a no-op; the first migration adds the `title` column.
- **OR-109** Sharding-ready storage: link storage is partitioned by a stable hash of the code across N shards (N=1 behaves as before); the partition is even enough that no shard holds more than twice its fair share over 10,000 random codes.
- **OR-110** Read routing: link reads may use reader connections; a miss on a reader falls back to the primary, so a link created a moment ago is never reported missing because of replica lag.
- **OR-111** Analytics isolation: clicks can be written to a separate store through an asynchronous batched pipeline; an analytics failure never changes a redirect's status; stats flush pending clicks before reading.
- **OR-112** Hot-link cache: link lookups use a bounded TTL cache; the hit ratio is reported.
- **OR-113** Operator report: `GET /api/operator/report` and `/operator` give per-minute request counts, failure rate, p50/p90/p99/p100, cache hit ratio and click-pipeline lag.
- **OR-114** Scale-out experiment: `scaleout.py` runs the product at 1, 2 and 4 replicas against shared storage, writes the measured requests per second and latency percentiles, the machine's core count and the scaling efficiency, and states in its output whether throughput actually scaled. It does not claim Tier D.

### Security
- **OR-117** Hostile input stays handled in version 2: the new endpoints (alias check, list, operator report) and the new fields (alias, title) get the same validation and tests as version 1: injection strings, script payloads, control characters, oversized and malformed input; the pages escape stored values and send `nosniff` and a content security policy; the `Host` header cannot inject into a returned short URL.

### Quality
- **OR-115** All baseline tests keep passing, unchanged.
- **OR-116** The offline provider can serve the brownfield bundle, labelled offline like M0.

## Exit test (M1)

1. A greenfield run completes; a brownfield run seeded from its workspace reaches the migration gate.
2. The migration gate is decided (approve or reject) through the web page's HTTP interface, and the run resumes from the page.
3. All of the baseline's tests pass against the changed product (OR-115).
4. The scale-out experiment has been run and its numbers recorded.
5. `agentflow trace` passes.

## Honest limits (stated up front)

- The offline reference is single machine, standard library, SQLite. "Capable of D" means the seams exist and are tested: shard key, read routing with fallback, separate analytics store, cache, async clicks. It does not mean 2,000 requests per second were achieved.
- Replicas in the experiment are processes sharing SQLite files on one machine. They show how the code scales across processes on this hardware, not across hosts.
- Replica lag is simulated in tests only; SQLite readers see committed data immediately.
