# M3 tasks

Status is updated only when the task's tests exist and pass.

### T301 Ready set, scope disjointness and thread-safe audit and budget
- satisfies: OR-301, OR-304
- depends: none
- status: done
- tests: tests/test_parallel.py
- done when: ready tasks are found, overlapping scopes are not grouped, concurrent audit writes are intact.

### T302 Parallel execution with a join
- satisfies: OR-302, OR-303
- depends: T301
- status: done
- tests: tests/test_parallel_run.py
- done when: concurrent branches finish faster than serial, results match a serial run, a failed branch does not block its sibling.

### T303 Undo journal and rollback
- satisfies: OR-311, OR-312, OR-313, OR-314
- depends: T302
- status: done
- tests: tests/test_rollback.py
- done when: rollback to a task restores files exactly, a failed run rolls back automatically and keeps evidence.

### T304 Reliability metrics
- satisfies: OR-321, OR-322
- depends: T303
- status: done
- tests: tests/test_report_reliability.py
- done when: MTTR, retries, rollbacks and the cross-run success rate are computed from the audit logs.

### T305 M3 end to end
- satisfies: OR-301, OR-312, OR-313, OR-322
- depends: T304
- status: done
- tests: tests/test_e2e_m3.py
- done when: exit test items 1 to 6.
