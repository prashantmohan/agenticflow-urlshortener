import pytest

from agentflow.scope import check_scope, match_glob


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        ("app/links.py", "app/links.py", True),
        ("app/links.py", "app/*.py", True),
        ("app/sub/links.py", "app/*.py", False),  # * does not cross directories
        ("app/sub/links.py", "app/**", True),
        ("app/sub/deep/links.py", "app/**/links.py", True),
        ("app/links.py", "app/**/links.py", True),  # ** matches zero directories
        ("tests/test_a.py", "tests/**", True),
        ("migrations/001.sql", "**/*.sql", True),
        ("a/b/c.sql", "**/*.sql", True),
        ("c.sql", "**/*.sql", True),
        ("app/links.pyc", "app/links.py", False),
        ("app/a.py", "app/?.py", True),
        ("app/ab.py", "app/?.py", False),
        ("app/links.py", "app/links[.]py", False),  # brackets are literal, not a class
    ],
)
def test_match_glob(path, pattern, expected):
    assert match_glob(path, pattern) is expected


def test_in_scope_changes_pass():
    assert check_scope(["app/links.py", "tests/test_links.py"], ["app/*.py", "tests/**"]) == []


def test_out_of_scope_path_is_a_violation():
    v = check_scope(["app/links.py", "deploy/compose.yml"], ["app/*.py"])
    assert v == ["deploy/compose.yml: outside the task's file scope"]


@pytest.mark.parametrize("bad", ["/etc/passwd", "C:\\Windows\\x", "\\\\server\\share"])
def test_absolute_paths_are_violations(bad):
    assert check_scope([bad], ["**"])[0].endswith("absolute path")


@pytest.mark.parametrize("bad", ["../secrets.env", "app/../../x", "app\\..\\..\\x"])
def test_traversal_is_a_violation_even_if_the_glob_would_match(bad):
    assert check_scope([bad], ["**"])[0].endswith("path traversal")


def test_dot_slash_prefix_is_normalized_but_dotfiles_survive():
    assert check_scope(["./app/links.py"], ["app/*.py"]) == []
    assert check_scope(["./.github/ci.yml"], [".github/**"]) == []
    assert check_scope(["./github/ci.yml"], [".github/**"]) != []


def test_windows_separators_are_normalized():
    assert check_scope(["app\\links.py"], ["app/*.py"]) == []
