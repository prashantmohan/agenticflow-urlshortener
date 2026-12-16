# M0 tasks

Format is machine-checked by `agentflow trace`. Status is `todo` or `done`. A task may be `done` only if every file in `tests:` exists.

### T01 Typed schemas and plan validators
- satisfies: OR-02, OR-03
- depends: none
- status: done
- tests: tests/test_schemas.py
- done when: valid and invalid specs and plans are accepted and rejected as specified; cycles, unknown dependencies, empty scopes and uncovered criteria are caught.

### T02 Run store and audit log
- satisfies: OR-01, OR-09
- depends: T01
- status: done
- tests: tests/test_runstore_audit.py
- done when: state saves atomically and reloads; a duplicate run id is refused; secrets never reach the audit file.

### T03 LLM client with record and replay, and providers
- satisfies: OR-04
- depends: T02, T04
- status: done
- tests: tests/test_llm.py
- done when: replay makes no provider call and fails on a miss; record then replay returns identical text; Gemini and Anthropic responses parse; HTTP 429 maps to a rate-limit error.

### T04 Budget guard
- satisfies: OR-05
- depends: T01
- status: done
- tests: tests/test_budget.py
- done when: soft at 80%, hard at 100% for tokens, dollars and daily requests; unknown models are refused.

### T05 Gate rules
- satisfies: OR-06
- depends: T01
- status: done
- tests: tests/test_gates.py
- done when: every gate reason fires on its trigger and not otherwise; `deploy`, `ambiguity` and `budget` are never auto-approvable even if configured.

### T06 Approval service
- satisfies: OR-07
- depends: T02
- status: done
- tests: tests/test_approvals.py
- done when: first decision wins; invalid options are refused; requests and decisions are audited.

### T07 Scope guard
- satisfies: OR-10
- depends: none
- status: done
- tests: tests/test_scope.py
- done when: in-scope paths pass; out-of-scope, absolute and traversal paths are violations.

### T08 Orchestrator state machine
- satisfies: OR-01, OR-08
- depends: T02, T05, T06
- status: done
- tests: tests/test_machine.py
- done when: a run with stub handlers reaches `completed`; gates pause and resume; reject re-runs with feedback and fails after the limit; abort ends the run; budget errors become a gate; illegal transitions and missing handlers fail the run with a reason.

### T09 Report
- satisfies: OR-12
- depends: T02
- status: done
- tests: tests/test_report.py
- done when: percentiles are correct (nearest rank, p100 is the maximum) and the report totals match the audit events.

### T10 JSON agent harness with bounded repair
- satisfies: OR-13
- depends: T01, T03
- status: done
- tests: tests/test_json_agent.py
- done when: fenced and chatty output parses; a bad answer is repaired within the bound; exhaustion raises an error that becomes a `retries_exhausted` gate.

### T11 Requirements and Planner agents
- satisfies: OR-14, OR-03
- depends: T08, T10
- status: done
- tests: tests/test_agents.py
- done when: with the fixture provider, an ambiguous requirement pauses at the ambiguity gate, resumes after approval, and the planner's plan is validated and covers every criterion (a plan with a gap is repaired).

### T12 CLI
- satisfies: OR-11
- depends: T08, T09, T11
- status: done
- tests: tests/test_cli.py
- done when: `run --until`, `approvals`, `approve`, `resume` and `report` work end to end with the fixture provider.

### T13 Traceability tool
- satisfies: OR-18
- depends: none
- status: done
- tests: tests/test_trace.py
- done when: the real specs pass; missing coverage, unknown IDs and missing test files are reported.

### T18 Offline provider and provider selection
- satisfies: OR-21
- depends: T11
- status: done
- tests: tests/test_offline.py
- done when: `provider: offline` runs requirements and planning with no key; the provider is selectable by yaml, env var and flag with that precedence; output is labelled offline.

### T19 Offline reference product bundle
- satisfies: OR-19, OR-21
- depends: T18
- status: done
- tests: tests/test_reference_product.py
- done when: the bundled shortener's own tests pass when written to a temp directory, and the bundle covers every task of the bundled plan.

### T14 Coder agent and worktree apply
- satisfies: OR-15
- depends: T07, T11, T19
- status: done
- tests: tests/test_coder.py
- done when: a diff inside scope applies and one outside scope is rejected and counted as a failed attempt.

### T15 Tester agent and fix loop
- satisfies: OR-16
- depends: T14
- status: done
- tests: tests/test_tester.py
- done when: pytest, ruff, coverage and load-test results are parsed into a pass or fail verdict that drives the retry budget.

### T16 Release agent
- satisfies: OR-17
- depends: T15
- status: done
- tests: tests/test_release.py
- done when: the image builds, the Compose smoke test runs, and deploy sits behind the deploy gate.

### T20 Offline greenfield end-to-end run
- satisfies: OR-20, OR-21
- depends: T14, T15, T16, T18, T19
- status: done
- tests: tests/test_e2e_greenfield.py
- done when: the greenfield scenario runs with no key and no network to a deploy gate, completes after approval, its generated product's own tests pass, and a recording of it replays with no provider.

### T21 Input safety and the security scan
- satisfies: OR-22
- depends: T15, T19
- status: done
- tests: tests/test_security_scan.py
- done when: the Tester fails a workspace that builds SQL by interpolation, uses `shell=True`, `eval`, `exec` or unsafe loads, or holds a key-shaped literal; the bundled product passes the scan; the product rejects the hostile inputs listed in OR-22 and its own security tests pass.

### T17 Live greenfield run, Tier C evidence and baseline tag
- satisfies: OR-19
- depends: T20
- status: todo
- tests: tests/test_e2e_live.py
- done when: a live provider generates the Tier C shortener, its tests and load test pass, and the baseline commit is tagged. Needs a key and a machine that can install the product's packages. Not done in this build.
