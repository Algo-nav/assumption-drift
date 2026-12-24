"""db/migrations/0003_release_view.sql and the end of db/schema.sql are the same statements. Reads the two files only."""

from __future__ import annotations

from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "db"


def statements(path: Path) -> list[str]:
    """The file's SQL statements in order, without comments and with runs of whitespace as one space. Good for these
    two files: neither has `--` or `;` inside a string."""
    sql = "\n".join(line.split("--", 1)[0] for line in path.read_text(encoding="utf-8").splitlines())
    return [" ".join(s.split()) for s in sql.split(";") if s.strip()]


def test_the_migration_is_the_tail_of_the_schema() -> None:
    migration = statements(DB / "migrations" / "0003_release_view.sql")
    assert [s.split(" WITH ")[0] for s in migration[:1]] == ["CREATE OR REPLACE VIEW release_rows"]
    assert len(migration) == 3 and all(s.startswith("ALTER TABLE company_requests ADD COLUMN IF NOT EXISTS ") for s in migration[1:])
    assert statements(DB / "schema.sql")[-len(migration):] == migration
