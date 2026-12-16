from agentflow.migrations import destructive_statements, is_migration_path, migration_summary


def test_additive_migration_is_not_flagged():
    assert destructive_statements("ALTER TABLE links ADD COLUMN title TEXT;") == []


def test_destructive_statements_are_named():
    assert "DROP" in destructive_statements("DROP TABLE links;")
    assert "DELETE" in destructive_statements("delete from clicks;")
    assert "TRUNCATE" in destructive_statements("TRUNCATE clicks;")
    assert "ALTER ... DROP" in destructive_statements("ALTER TABLE links DROP COLUMN url;")
    assert "UPDATE without WHERE" in destructive_statements("UPDATE links SET url = 'x';")


def test_comments_are_ignored():
    assert destructive_statements("-- DROP TABLE x;\n/* DELETE FROM y */ SELECT 1;") == []


def test_paths():
    assert is_migration_path("migrations/001.sql")
    assert is_migration_path("db/x.sql")
    assert not is_migration_path("app/store.py")


def test_summary_marks_destructive():
    s = migration_summary({"m/1.sql": "DROP TABLE a;", "m/2.sql": "CREATE TABLE b (x);"})
    assert "m/1.sql [DESTRUCTIVE: DROP]" in s and "m/2.sql [additive]" in s
