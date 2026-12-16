# Changelog

Built from three sources: the decisions recorded in the project's memory, the git history of this repository, and the prompts you gave. Dates are 2026. Format follows Keep a Changelog, newest first.

## [0.5.1] - 2026-12-16 - Documentation
### Added
- This changelog, with the prompts used to create the project and a decision log.
- README "Future work": browser extension, and sandboxed releases with no human in the loop (planned, not built).
### Changed
- No code changes; the 352-test result for v0.5.0 still applies.

## [0.5.0] - 2026-12-14 - M3: orchestration gaps (commit 55fd5a0)
### Added
- Parallel branches with a join: Coder tasks with disjoint file scopes run their model calls concurrently (`max_parallel`, default 3). Results are applied in plan order after the join. Events `parallel_group_started` and `parallel_group_joined`.
- Undo journal and rollback: `agentflow rollback RUN --to TASK|--all`; automatic rollback on a failed or aborted run (`rollback_on_failure`, default on); pre-rollback files kept in `rolled_back_workspace/`.
- Reliability metrics: retries, rollbacks, parallel time saved and MTTR per run; `agentflow report --all` for success rate and latency across runs.
- Specs `specs/m3-orchestration/` (OR-301..322); 39 new tests.
### Changed
- Audit log timestamps now have millisecond resolution; audit log and budget guard are thread-safe.
- `resume` continues a run whose status is still running.
### Verified
- 352 tests pass; ruff and mypy clean; trace ok for m0 to m3.

## [0.4.0] - 2026-12-14 - M2: ambiguous scenario (commits 71f42ee, 5355e7c)
### Added
- Ambiguity gate with questions and conflicts; answers given as `Q-1: ...` and `C-1: ...` comment lines, with defaults; decisions recorded with source (human or default); spec version bump; at most 2 clarification rounds.
- Shortline web app built by the scenario: accounts, four roles (Owner, Admin, Editor, Viewer) with one permission matrix, scrypt password hashing, hashed session tokens, throttled sign-in, CSRF checks, CSP with nonce, workspace isolation, last-owner rule.
- Offline ambiguous bundle, e2e test and role tests over HTTP.
### Fixed
- Portal method shadowed the public create-link handler (500 on `POST /api/links`).
- Search treated `%` as a wildcard.
- f-string SQL flagged by the harness's own security scan.
- Link drawer rendered "null"; temporary password wiped by a re-render.
### Known limit
- The offline build ignores the content of answers.

## [0.3.0] - 2026-12-14 - M1: brownfield (commits be52441, bbafef0)
### Added
- Baseline seeding from the greenfield output, regression gate, migration gate, operator web portal for approvals, custom aliases and titles, shard-ready storage, scale-out experiment (1.7x at 2 replicas on 2 cores).
- Tester security scan (OR-22).
### Fixed
- Reference product hardened against hostile input (injection-style URLs and similar).

## [0.2.0] - 2026-12-13 - Keyless local trial (commits 07d2659 to 341fda1)
### Added
- Offline provider (OR-21) and reference shortener bundle, so the whole run works with no API key.
- Coder, Tester and Release agents; keyless end-to-end run; `scripts/try_offline.sh`.
### Fixed
- Relative runs directory resolved correctly for the release step.

## [0.1.0] - 2026-12-13 - M0 core (commits e81817d to d9364c4)
### Added
- Spec-driven harness: constitution, roadmap, M0 spec, plan and tasks.
- Typed schemas, run store, append-only audit log, LLM client with record and replay, budget guard, gates, approval service, scope guard, orchestrator state machine, run report, JSON agent harness, Requirements and Planner agents, CLI and the spec-to-task trace gate.
### Fixed
- Resumed runs report as running.

## Prompts used to create this project
These are the instructions you gave, in order. Text in quotes is your wording as it appears in the saved record. Lines marked "paraphrased" are my summary of an earlier message, because the original text was not kept in the saved transcript.

1. Assignment brief (PDF, "Build an Agentic Software Engineering System - URL Shortener"), shared as an attachment. Asked for help scoping it: phases, dependencies, risks. Paraphrased.
2. Everything is to be built from scratch and be deployable. Paraphrased.
3. Wanted an architecture diagram and defined agents (Requirements, Coder, Tester, Release and Delivery). Paraphrased.
4. "I do not want the cost to be incurred for every URL shortener call." (no model calls in the request path)
5. Python for orchestrator and app; hosted API with replay mode and budget caps per stage. Paraphrased.
6. "I do not want to use any card for now."
7. Wants both a CLI and a web page for human approvals (CLI for M0, web page for M1). Paraphrased.
8. A hostable product in the style of Bitly, with scale tiers: greenfield at Tier C, brownfield at Tier D. Paraphrased.
9. Reporting and analytics for usage, success and failure rates, with p50, p90 and p100. Paraphrased.
10. Ambiguous scenario seed: "Make the shortener safe and enterprise-ready for business customers". Needs a web UI for link owners plus the API and docs. Paraphrased.
11. Model provider: Gemini free tier for now, switching to Claude by configuration. Paraphrased.
12. "Spec Driven Development" with an agentic harness, and: "let us build each of the Milestones, commit, test and release, and then repeat".
13. "write the entire plan and conversation to be shared to achieve the below outcome"
14. "can you run in my local?" / "I mean the application can you set up and run in my local for me to test as well"
15. "can we get this without any key for testing and make it configurable"
16. "Yes generate the Brownfield and I believe the options to have customs names are part of it"
17. "the test related to the input where injections and security attacks can happen are not taken care of and also for sample input like this http:// + delete * from 1"
18. Mac install problems reported: `pip install -e ".[dev]"` "command not found"; "File "setup.py" or "setup.cfg" not found"; "Package 'agentflow' requires a different Python: 3.9.6 not in '>=3.11'".
19. "how to test the prorotype"
20. "now generate end to end with all the architecture diagrams, agents interaction diagrams, reporting, web portal inclusive of all M1, M1 and M2 as a presentable report"
21. "can you also get me a beautiful web app built for this which has different roles like the Bitly"
22. "let us build the ambiguous one as well"
23. "now validate if all the requirements are met and update the engineering report accordingly"
24. "both in parallel" (closing the parallel-branches and rollback gaps together; this became M3)
25. "looking into the memory sessions can you create a change log"
26. "the changelog must include the prompts i used to create this project, and also the readme can include the future things of browser extensions and creating a sandbox environment for releasing code without any human in the loop for releases"

## Decision log from memory (before and across releases)
- 12-13: Assignment scoped as a 2-3 day prototype; orchestration layer is the differentiator. Deliverables: runnable prototype, architecture overview, three scenarios, setup, testing and trade-offs, final engineering summary.
- 12-13: Agents named: Requirements, Coder, Tester, Release and Delivery.
- 12-13: No LLM calls in the shortener's runtime path. Model use is orchestrator-only, with a hosted API, replay mode and per-stage budget and token caps.
- 12-13: Python for orchestrator and app. No credit card for now; payments only later.
- 12-13: Approvals by CLI in M0, web page in M1.
- 12-13: Hostable Bitly-style product; greenfield targets Tier C, brownfield "capable of Tier D" shown by a scale-out experiment. Still to cover for Tier D: reporting pipeline, load-test setup, sharding by code, replica reads, separate analytics store.
- 12-13: Reporting wanted: usage, success and failure rates, operational and business metrics, with p50, p90 and p100.
- 12-13: Ambiguous seed: "Make the shortener safe and enterprise-ready for business customers". Product needs a web UI for owners plus API and docs.
- 12-13: Gemini free tier first, switch to Claude by config.
- 12-14: Spec Driven Development; build, commit, test, release per milestone, then repeat.
- 12-14: Both open orchestration gaps (parallel with join, rollback) done together as M3.

## Not done yet
- A run with a live Gemini or Claude model (providers only tested against a fake HTTP session).
- Automatic provider failover; re-planning only affected tasks; codebase reasoning beyond file level.
- Deploy to a free host behind the human deploy gate; coverage measurement; Docker build run.
