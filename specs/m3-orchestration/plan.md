# M3 plan

`schemas.py` (`ready_tasks`, scopes disjoint check), `config.py` (`max_parallel`, `rollback_on_failure`), `audit.py` and `llm/budget.py` (locks), `agents/coder.py` (group execution: model calls in threads, join, apply in plan order; journal before each write), `rollback.py` (undo by task, undo all, evidence copy), `machine.py` (rollback on failed or aborted runs), `cli.py` (`rollback`, `report --all`, resume of a rolled-back run), `report.py` (rollbacks, retries, groups, MTTR, aggregate).

Decision: the model calls are the only concurrent part. Applying, scope checks, gates and state writes stay sequential in the join, so there is no shared mutable state to race on and the outcome is deterministic.
