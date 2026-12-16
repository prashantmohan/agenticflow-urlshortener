# Roadmap

Each milestone follows the same loop: **spec, tasks, build, test, commit, release**, then the next milestone starts from the tagged release.

| Milestone | Scenario | Interface | Exit test |
|---|---|---|---|
| M0 | Greenfield: Tier C shortener (API, owner UI, analytics, reporting, load-test gate) | CLI approvals | `agentflow run scenarios/greenfield.md` reaches `completed`; the generated repo passes its own tests and load test; at least one gate pauses and resumes; the run replays with no API key |
| M1 | Brownfield: scale the tagged M0 output toward Tier D ("capable of D", proven by a scale-out experiment at 1, 2 and 4 replicas) | Operator web page (viewer, then approve and reject) | Existing tests still pass; the migration gate fires and is decided on the web page |
| M2 | Ambiguous: "Make the shortener safe and enterprise-ready for business customers" | CLI and web | No code before approval; 3 to 7 questions each with a default; planted conflicts named; the run resumes after a scripted answer |
| M3 | Orchestration gaps: parallel branches with a join, rollback, MTTR and cross-run success rate | CLI | Independent tasks run together and join deterministically; a failed or aborted run is rolled back with evidence kept; `report --all` shows success rate and MTTR |

Out of scope for all three: payments and cards, billing. (Teams and roles were out of scope at first; M2 adds them at the user's request, see `specs/m2-ambiguous/`.)

Held for M1 (do not forget): reporting pipeline, load-test setup, and the Tier D changes (sharding-ready layer keyed by code, replica read routing, separate analytics store).

M1 detail lives in `specs/m1-brownfield/`. The offline brownfield path (keyless) is the first deliverable; a live-model brownfield run needs a key.
