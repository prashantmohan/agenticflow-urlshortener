# M0 spec: the orchestration harness and the greenfield run

This spec covers the harness that turns a requirement into a reviewable engineering outcome. The shortener itself is the *output* of the harness, specified separately by `scenarios/greenfield.md` and produced by the Requirements agent.

Requirement lines start with `- **OR-nn**`. Each one must be cited by a task in `tasks.md` (enforced by `agentflow trace`).

## Requirements

- **OR-01** Run state is persisted atomically in the run folder, so a run survives process exit and resumes from the stage it paused or stopped in.
- **OR-02** Artifacts exchanged between stages (spec, task plan, approval request and decision, run state) are typed schemas. Invalid agent output is rejected, never passed on.
- **OR-03** A task plan is valid only if it has no dependency cycle, every task has a non-empty file scope, and every acceptance criterion in the spec is covered by at least one task.
- **OR-04** The LLM client is provider-agnostic (Gemini, Anthropic, fixture) and has three modes: `live`, `record` and `replay`. `replay` never contacts a provider and fails loudly on a cache miss.
- **OR-05** A budget guard enforces per-stage token caps, a per-run dollar cap and an optional daily request cap. It warns at 80% and refuses at 100%. A model with no known price is refused, not treated as free.
- **OR-06** Gate rules decide when a human is needed: `ambiguity`, `low_confidence`, `risky_change`, `retries_exhausted`, `budget`, `deploy`. `deploy`, `ambiguity` and `budget` can never be auto-approved.
- **OR-07** Approvals are file-based and independent of the interface. The first decision wins, an invalid decision is rejected, and every request and decision is logged.
- **OR-08** The orchestrator is a state machine with fixed stages and legal transitions. A gate pauses the run; `resume` applies the decision (approve, edit, reject or abort). Repeated rejections fail the run.
- **OR-09** The audit log is append-only JSONL. Secrets (API keys, tokens, passwords) are redacted before writing. Automatic decisions are logged as automatic.
- **OR-10** A scope guard rejects any change outside a task's declared file scope, including absolute paths and `..` traversal.
- **OR-11** A CLI provides `run`, `approvals`, `approve`, `resume`, `report` and `trace`, and prompts inline when attached to a terminal.
- **OR-12** A report built from the audit log shows stage durations at p50, p90 and p100, token and dollar cost, cached vs live calls, gates by reason, decisions and repairs.
- **OR-13** Agent output is parsed and schema-validated, with a bounded number of repair attempts. Exhausting them raises a `retries_exhausted` gate instead of continuing.
- **OR-14** Requirements and Planner agents turn a requirement into `spec.json` and `tasks.json`, flag ambiguity as open questions with a recommended default, and never silently pick an interpretation.
- **OR-15** The Coder agent produces one diff per task inside the task's file scope, applied by the orchestrator in an isolated worktree.
- **OR-16** The Tester agent runs the task's tests and the full suite, ruff, coverage and the load test, and feeds failures back to the Coder within the retry budget.
- **OR-17** The Release agent builds the image, runs the Compose smoke test and, behind the deploy gate, deploys and smoke-tests the live URL.
- **OR-18** Traceability is enforced: every requirement is covered by a task, every task cites existing requirements, and every task marked done lists test files that exist.
- **OR-19** The greenfield run produces a Tier C shortener whose own tests and load test pass, and the baseline commit is tagged for the brownfield milestone.
- **OR-20** A recorded run replays end to end with no API key and no network. Recordings keep model text verbatim except for real key formats (`AIza…`, `sk-ant-…`, bearer tokens), so replayed code is the code that was recorded.
- **OR-22** Hostile input is handled safely. The Tester runs a deterministic security scan of generated code (SQL built by string interpolation, `shell=True`, `eval`/`exec`, unsafe deserialization, key-shaped literals), and the reference product validates every external input: URLs must be printable ASCII http(s) URLs with a syntactically valid host, no spaces or control characters, no backslashes and no embedded credentials; aliases and titles are validated; response headers can never be injected through stored values; malformed bodies and headers get 4xx, never 500. Tests cover SQL-injection strings, CRLF, control characters, script payloads, oversized and malformed input.
- **OR-21** A keyless `offline` provider runs the whole pipeline with no API key and no network. It is chosen by configuration (`provider` in `agentflow.yaml`, the `AGENTFLOW_PROVIDER` environment variable, or `--provider`, in that increasing order of precedence). It serves a bundled reference run, is labelled `offline` in every log, report and artifact, and is never described as model output. The bundle path is configurable (`offline_bundle`).

## Gate table

| Reason | Trigger | Auto-approvable |
|---|---|---|
| `ambiguity` | Spec has open questions | Never |
| `low_confidence` | Spec confidence below the threshold, or a low-confidence assumption needing approval | Yes, if configured |
| `risky_change` | Task risk is high, or the change touches migrations, SQL or deletes files | Yes, if configured |
| `retries_exhausted` | A task or agent output failed its retry budget | Yes, if configured |
| `budget` | A stage or run hit its hard limit, or the provider rate limit | Never |
| `deploy` | Any deploy to an external environment | Never |

Refinement of the earlier design: the ambiguity gate fires on `open_questions` being non-empty, not on the scenario label, so the run resumes cleanly once the questions are answered.

## Exit test (M0)

1. `agentflow run scenarios/greenfield.md` reaches `completed`.
2. The generated repo passes its own tests and load test.
3. At least one gate pauses and resumes.
4. The same run replays with no key (OR-20).
5. `agentflow trace` passes.
