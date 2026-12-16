"""T301 / OR-301, OR-304: the ready set, scope disjointness and thread-safe audit and budget."""

from __future__ import annotations

import json
import threading

from agentflow.audit import AuditLog
from agentflow.schemas import Task, TaskPlan, ready_tasks


def plan(*tasks: tuple[str, list[str], list[str]], done: tuple[str, ...] = ()) -> TaskPlan:
    return TaskPlan(
        spec_version=1,
        tasks=[
            Task(
                id=tid,
                title=tid,
                depends_on=deps,
                file_scope=scope,
                status="done" if tid in done else "pending",
            )
            for tid, deps, scope in tasks
        ],
    )


def ids(tasks: list[Task]) -> list[str]:
    return [t.id for t in tasks]


def test_independent_tasks_are_ready_together_in_plan_order():
    p = plan(("A", [], ["a.py"]), ("B", [], ["b.py"]), ("C", ["A", "B"], ["c.py"]))
    assert ids(ready_tasks(p, 3)) == ["A", "B"]


def test_a_task_waits_for_all_of_its_dependencies():
    p = plan(("A", [], ["a.py"]), ("B", [], ["b.py"]), ("C", ["A", "B"], ["c.py"]), done=("A",))
    assert ids(ready_tasks(p, 3)) == ["B"]
    p = plan(("A", [], ["a.py"]), ("B", [], ["b.py"]), ("C", ["A", "B"], ["c.py"]), done=("A", "B"))
    assert ids(ready_tasks(p, 3)) == ["C"]


def test_limit_one_is_the_old_one_at_a_time_behaviour():
    p = plan(("A", [], ["a.py"]), ("B", [], ["b.py"]))
    assert ids(ready_tasks(p, 1)) == ["A"]
    assert ids(ready_tasks(p, 0)) == ["A"]


def test_the_limit_caps_the_group():
    p = plan(*((f"T{i}", [], [f"f{i}.py"]) for i in range(5)))
    assert len(ready_tasks(p, 3)) == 3


def test_overlapping_scopes_are_never_grouped():
    same = plan(("A", [], ["app/x.py"]), ("B", [], ["app/x.py"]))
    assert ids(ready_tasks(same, 3)) == ["A"]
    glob = plan(("A", [], ["app/*.py"]), ("B", [], ["app/x.py"]))
    assert ids(ready_tasks(glob, 3)) == ["A"]
    folder = plan(("A", [], ["app"]), ("B", [], ["app/x.py"]))
    assert ids(ready_tasks(folder, 3)) == ["A"]
    apart = plan(("A", [], ["app/a.py"]), ("B", [], ["tests/b.py"]))
    assert ids(ready_tasks(apart, 3)) == ["A", "B"]


def test_a_skipped_overlapping_task_is_picked_up_later_not_lost():
    p = plan(("A", [], ["x.py"]), ("B", [], ["x.py"]), ("C", [], ["c.py"]))
    assert ids(ready_tasks(p, 3)) == ["A", "C"]
    p.tasks[0].status = "done"
    p.tasks[2].status = "done"
    assert ids(ready_tasks(p, 3)) == ["B"]


def test_no_ready_task_when_all_done():
    p = plan(("A", [], ["a.py"]), done=("A",))
    assert ready_tasks(p, 3) == []


def test_concurrent_audit_writes_stay_whole_lines(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")

    def write(n: int) -> None:
        for i in range(60):
            log.log("tick", worker=n, i=i, pad="x" * 400)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert len(lines) == 480
    assert all(json.loads(line)["event"] == "tick" for line in lines)


def test_concurrent_budget_recording_loses_nothing():
    from agentflow.config import Config
    from agentflow.llm import BudgetGuard

    guard = BudgetGuard.from_config(Config(provider="fixture"))

    def spend() -> None:
        for _ in range(200):
            guard.record("coder", "fixture", 10, 5)

    threads = [threading.Thread(target=spend) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    usage = guard.usage["coder"]
    assert usage.requests == 1600 and usage.tokens_in == 16000 and usage.tokens_out == 8000
