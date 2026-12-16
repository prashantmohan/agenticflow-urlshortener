from pathlib import Path

import pytest

from agentflow.trace import check_all, check_traceability, parse_requirements, parse_tasks

ROOT = Path(__file__).resolve().parent.parent

SPEC = """\
# spec
- **OR-01** first
- **OR-02** second
Not a requirement line: **OR-99** inside prose.
"""


def tasks_md(body: str) -> str:
    return "# tasks\n\n" + body


def check(tmp_path, spec, tasks, files=()):
    (tmp_path / "spec.md").write_text(spec)
    (tmp_path / "tasks.md").write_text(tasks)
    for f in files:
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    return check_traceability(tmp_path / "spec.md", tmp_path / "tasks.md", tmp_path)


GOOD = tasks_md(
    "### T01 a\n- satisfies: OR-01\n- depends: none\n- status: done\n- tests: tests/a.py\n\n"
    "### T02 b\n- satisfies: OR-02\n- depends: T01\n- status: todo\n- tests: tests/b.py\n"
)


def test_the_real_repo_specs_are_traceable():
    results = check_all(ROOT / "specs", ROOT)
    assert results, "no spec directories were checked"
    for name, errors in results.items():
        assert errors == [], f"{name}: {errors}"


def test_parsers():
    assert parse_requirements(SPEC) == ["OR-01", "OR-02"]  # prose mentions are ignored
    tasks = parse_tasks(GOOD)
    assert [t.id for t in tasks] == ["T01", "T02"]
    assert tasks[1].depends == ["T01"] and tasks[0].depends == []
    assert tasks[0].tests == ["tests/a.py"] and tasks[0].status == "done"


def test_a_consistent_spec_passes(tmp_path):
    assert check(tmp_path, SPEC, GOOD, files=["tests/a.py"]) == []


def test_uncovered_requirement_is_reported(tmp_path):
    tasks = tasks_md("### T01 a\n- satisfies: OR-01\n- status: todo\n- tests: tests/a.py\n")
    assert "requirement OR-02 is not covered by any task" in check(tmp_path, SPEC, tasks)


def test_task_citing_unknown_requirement(tmp_path):
    tasks = GOOD + "\n### T03 c\n- satisfies: OR-77\n- status: todo\n"
    assert "T03: cites unknown requirement OR-77" in check(tmp_path, SPEC, tasks, ["tests/a.py"])


def test_task_with_no_requirement(tmp_path):
    tasks = GOOD + "\n### T03 c\n- status: todo\n"
    assert "T03: cites no requirement" in check(tmp_path, SPEC, tasks, ["tests/a.py"])


def test_done_task_must_list_tests(tmp_path):
    tasks = tasks_md(
        "### T01 a\n- satisfies: OR-01, OR-02\n- status: done\n"
    )
    assert "T01: is done but lists no tests" in check(tmp_path, SPEC, tasks)


def test_done_task_test_file_must_exist(tmp_path):
    errors = check(tmp_path, SPEC, GOOD)  # tests/a.py was not created
    assert "T01: is done but test file 'tests/a.py' does not exist" in errors


def test_todo_task_may_list_tests_that_do_not_exist_yet(tmp_path):
    assert check(tmp_path, SPEC, GOOD, files=["tests/a.py"]) == []


def test_done_task_cannot_depend_on_an_unfinished_task(tmp_path):
    tasks = tasks_md(
        "### T01 a\n- satisfies: OR-01\n- depends: T02\n- status: done\n- tests: tests/a.py\n\n"
        "### T02 b\n- satisfies: OR-02\n- status: todo\n- tests: tests/b.py\n"
    )
    errors = check(tmp_path, SPEC, tasks, ["tests/a.py"])
    assert "T01: is done but depends on T02, which is todo" in errors


def test_unknown_dependency_and_bad_status(tmp_path):
    tasks = tasks_md(
        "### T01 a\n- satisfies: OR-01\n- depends: T09\n- status: maybe\n\n"
        "### T02 b\n- satisfies: OR-02\n- status: todo\n"
    )
    errors = check(tmp_path, SPEC, tasks)
    assert "T01: depends on unknown task T09" in errors
    assert any("status must be one of" in e for e in errors)


def test_duplicates_are_reported(tmp_path):
    spec = SPEC + "- **OR-01** again\n"
    tasks = GOOD + "\n### T01 dup\n- satisfies: OR-02\n- status: todo\n"
    errors = check(tmp_path, spec, tasks, ["tests/a.py"])
    assert "requirement OR-01 is defined more than once" in errors
    assert "task T01 is defined more than once" in errors


@pytest.mark.parametrize("value,expected", [("none", []), ("T1, T2", ["T1", "T2"]), ("", [])])
def test_depends_parsing(value, expected):
    t = parse_tasks(f"### T01 x\n- depends: {value}\n- satisfies: OR-01\n- status: todo\n")[0]
    assert t.depends == expected
