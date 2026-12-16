# M3 specification: parallel branches with a join, rollback, and reliability metrics

M0 to M2 left three gaps against the assignment's orchestration section: tasks run one at a time, nothing is ever undone, and the report has no MTTR or cross-run success rate. M3 closes them without changing the gates.

## Requirements

### Parallel branches and a join
- **OR-301** Ready set: every pending task whose dependencies are all done is ready. When two or more are ready and their `file_scope` sets are disjoint, the Coder works on them at the same time, up to `max_parallel` (default 3; 1 turns it off). Tasks with overlapping scopes are never run together.
- **OR-302** Join: the group is a barrier. Nothing is applied until every branch has returned. Results are then handled one at a time in plan order, so the workspace, the diffs and the audit order are the same on every run.
- **OR-303** Branch failure: a branch that fails (bad output, scope violation) costs that task one attempt and does not discard the others, which are applied. A risky branch (migration) opens the risky-change gate on its own; only one held change exists at a time and the other held branches are re-generated later.
- **OR-304** Safe concurrency: the audit log and the budget guard are safe to use from several threads. Parallel runs record the group (tasks, wall time, summed branch time) in the audit log.

### Rollback
- **OR-311** Undo journal: before the Coder writes a file it records the previous content (or that the file did not exist) in `journal/<task>.json`, and the order in which tasks were applied.
- **OR-312** Rollback to a task: `agentflow rollback <run> --to <task>` undoes, newest first, every task applied after that task, marks them pending with a fresh attempt budget and leaves the run ready to resume. `--all` undoes every task and restores the pre-run workspace.
- **OR-313** Rollback on failure: when a run fails or is aborted after tasks were applied, the harness copies the workspace to `rolled_back_workspace/` as evidence, restores the pre-run workspace, and records `rollback` in the audit log. This is on by default (`rollback_on_failure`).
- **OR-314** Rollback never touches the baseline copy, never deletes a file that was not created by the run, and refuses a run that is currently executing.

### Reliability metrics
- **OR-321** The run report adds: rollbacks, task retries, parallel groups with the wall time saved, and MTTR (mean time from a failure to the next success of the same task).
- **OR-322** `agentflow report --all` aggregates a runs folder: runs by status, success rate (completed over finished runs), retries and rollbacks per run, mean MTTR and end-to-end latency percentiles.

## Exit test
1. Two independent tasks run concurrently (wall time well under the sum) and the workspace equals a one-at-a-time run.
2. A failing branch does not block its sibling; a dependent task waits for the join.
3. Rolling back to a task restores the earlier files exactly and the run resumes to completion.
4. A failed run is rolled back automatically and the failed workspace is kept.
5. `report --all` shows success rate and MTTR for several runs.
6. Trace passes; the earlier scenario end-to-end tests still pass.
