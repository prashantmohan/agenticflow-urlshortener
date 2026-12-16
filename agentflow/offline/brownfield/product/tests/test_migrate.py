import sqlite3
import threading

from app.migrate import apply_migrations


def make_db(path=":memory:"):
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.execute("CREATE TABLE links (code TEXT PRIMARY KEY, url TEXT)")
    return db


def write(directory, name, sql):
    (directory / name).write_text(sql)


def test_applies_in_order_once_and_records(tmp_path):
    write(tmp_path, "001_add_a.sql", "ALTER TABLE links ADD COLUMN a TEXT;")
    write(tmp_path, "002_add_b.sql", "-- comment\nALTER TABLE links ADD COLUMN b TEXT;")
    db = make_db()
    assert apply_migrations(db, tmp_path) == ["001_add_a.sql", "002_add_b.sql"]
    assert apply_migrations(db, tmp_path) == []  # idempotent
    cols = [r[1] for r in db.execute("PRAGMA table_info(links)")]
    assert cols == ["code", "url", "a", "b"]
    names = [r[0] for r in db.execute("SELECT name FROM schema_migrations ORDER BY name")]
    assert names == ["001_add_a.sql", "002_add_b.sql"]


def test_a_failing_migration_rolls_back_and_is_not_recorded(tmp_path):
    write(tmp_path, "001_bad.sql", "ALTER TABLE links ADD COLUMN ok TEXT; ALTER TABLE nope ADD x;")
    db = make_db()
    try:
        apply_migrations(db, tmp_path)
    except sqlite3.OperationalError:
        pass
    assert "ok" not in [r[1] for r in db.execute("PRAGMA table_info(links)")]
    assert db.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0


def test_files_with_other_names_are_ignored(tmp_path):
    write(tmp_path, "notes.sql", "DROP TABLE links;")
    assert apply_migrations(make_db(), tmp_path) == []


def test_missing_directory_is_a_noop(tmp_path):
    assert apply_migrations(make_db(), tmp_path / "nope") == []


def test_two_processes_starting_together_apply_once(tmp_path):
    write(tmp_path, "001_add_a.sql", "ALTER TABLE links ADD COLUMN a TEXT;")
    path = str(tmp_path / "shared.db")
    make_db(path).close()
    results: list[list[str]] = []
    errors: list[Exception] = []

    def start():
        try:
            db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
            results.append(apply_migrations(db, tmp_path))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert sorted(len(r) for r in results) == [0, 0, 0, 1]


def test_shipped_first_migration_adds_title_only(tmp_path):
    from pathlib import Path

    src = Path(__file__).resolve().parent.parent / "migrations"
    db = make_db()
    db.execute("INSERT INTO links VALUES ('abc', 'https://x.example')")
    apply_migrations(db, src)
    assert [r[1] for r in db.execute("PRAGMA table_info(links)")][-1] == "title"
    assert db.execute("SELECT code, title FROM links").fetchone() == ("abc", None)
