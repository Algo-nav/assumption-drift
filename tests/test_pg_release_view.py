"""release_rows, the view the web app reads, against scripts/export_release.py; and the columns 0003 adds to company_requests.

The dataset is the one tests/test_pg_load.py loads: the published companies in this checkout, in a schema of their own.
"""

from __future__ import annotations

import importlib
import json
from datetime import date

import pytest

from pipeline import common
from research_record import store
from research_record.schema import ResearchRecord
from test_pg_load import REPO, export_release, loaded, loaded_once  # noqa: F401 - the two fixtures are used by name

review = importlib.import_module("pipeline.05_review")

pytestmark = pytest.mark.postgres

MIGRATION = REPO / "db" / "migrations" / "0003_release_view.sql"
RELEASE_ORDER = """ORDER BY company COLLATE "C", assumption->>'stated_at', record_id COLLATE "C" """
COMPANY = common.Company("Example Corporation", "EXMP", "0000000123")


def view_rows(db) -> list[dict]:
    cur = db.conn.execute(f"SELECT * FROM release_rows {RELEASE_ORDER}")
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def json_type(value) -> str:
    """The value's JSON type. 46 and 46.0 are one number in JSON, so int and float are not told apart."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    return type(value).__name__


def assert_same(mine, theirs, where: str) -> None:
    assert json_type(mine) == json_type(theirs), where
    if isinstance(theirs, dict):
        assert list(mine) == list(theirs), where  # the same names in the same order
        for key in theirs:
            assert_same(mine[key], theirs[key], f"{where}.{key}")
    else:
        assert mine == theirs, where


def test_the_view_has_every_exported_row_field_by_field(loaded, tmp_path) -> None:  # noqa: F811
    assert export_release.main(["--out", str(tmp_path)]) == 0
    exported = [json.loads(line) for line in (tmp_path / "assumption_drift.jsonl").read_text(encoding="utf-8").splitlines()]
    loaded.conn.execute("SET TIME ZONE 'Asia/Bangkok'")  # the dates are text: the session's settings do not reach them
    loaded.conn.execute("SET DateStyle TO 'German'")
    try:
        rows = view_rows(loaded)
    finally:
        loaded.conn.execute("RESET TIME ZONE")
        loaded.conn.execute("RESET DateStyle")
    assert len(rows) == len(exported) > 0
    for row, published in zip(rows, exported):
        assert row.pop("review_tier") == "hand"  # the one column the export does not carry
        assert_same(row, published, published["record_id"])
    assert any(r["outcome"] is None for r in exported) and any(r["outcome"] for r in exported)
    assert any(r["acknowledgement_evidence"] for r in exported)


@pytest.fixture
def queued(pg, record_data):
    """Queue rows of one company, written as stage 05 writes them: `queued({suffix: changes})` gives {suffix: record_id}."""
    pg.upsert_company(COMPANY.cik, ticker=COMPANY.ticker, name=COMPANY.name, status="built")
    record = ResearchRecord(**record_data())
    path = common.REVIEW_DIR / f"{COMPANY.cik}.csv"

    def _write(changes: dict[str, dict[str, str]]) -> dict[str, str]:
        ids, rows = {}, []
        for suffix, change in changes.items():
            ids[suffix] = record.record_id[:-1] + suffix
            draft = {"draft_id": ids[suffix], "cik": COMPANY.cik, "ticker": COMPANY.ticker, "company": COMPANY.name,
                     "assumption": record.assumption.model_dump(mode="json")}
            outcome = {"draft_id": ids[suffix], "outcome": record.outcome.model_dump(mode="json"), "acknowledgement": None}
            rows.append({**review.build_row(draft, outcome, date(2026, 9, 20)), **change})
        with store.use(pg):
            store.write_csv(path, rows, review.COLUMNS)
        return ids

    return _write


def test_a_machine_row_is_in_the_view_and_a_rejected_row_is_not(pg, queued) -> None:
    undecided = {"A": {}, "B": {}, "C": {}, "D": {"empty_block": "true"}}
    ids = queued(undecided)
    assert view_rows(pg) == []  # queued, but the build has not succeeded yet: no tier
    assert pg.mark_machine_tier(COMPANY.cik) == 3
    rows = {r["record_id"]: r for r in view_rows(pg)}
    assert set(rows) == {ids["A"], ids["B"], ids["C"]}  # an outlook-block flag is not a statement
    row = rows[ids["A"]]
    assert row["review_tier"] == "machine" and row["status"] == "missed"  # the rubric's, not the queue's "open"
    ResearchRecord.model_validate({k: v for k, v in row.items() if k != "review_tier"})  # a whole release row

    rejected = {"approved": "false", "reviewer_note": "not guidance"}
    ids = queued({**undecided, "B": rejected, "C": {"approved": "true"}, "E": rejected})
    decided = dict(pg._all("SELECT record_id, (review_tier, review_decision)::text FROM statements"))
    assert decided[ids["B"]] == "(machine,n)" and decided[ids["E"]] == "(hand,n)"  # rejected, of either tier
    assert {r["record_id"] for r in view_rows(pg)} == {ids["A"], ids["C"]}


def test_an_approved_row_the_export_leaves_out_is_not_in_the_view(pg, queued) -> None:
    ids = queued({"A": {"approved": "true"}, "B": {"approved": "true", "claim": ""}})  # B is not a valid record
    assert [r["record_id"] for r in view_rows(pg)] == [ids["A"]]
    pg.upsert_company(COMPANY.cik, publish=False)
    assert view_rows(pg) == []


def test_the_migration_brings_an_older_database_up_to_date_and_runs_twice(pg) -> None:
    pg.conn.execute("DROP VIEW release_rows")
    pg.conn.execute("ALTER TABLE company_requests DROP COLUMN token, DROP COLUMN ip_hash")
    first, second = pg.create_request(COMPANY.cik, "a@example.com"), pg.create_request(COMPANY.cik, "b@example.com")
    pg.apply_schema(MIGRATION)
    tokens = dict(pg._all("SELECT id, token FROM company_requests"))
    assert len(set(tokens.values())) == 2 and None not in tokens.values()  # rows that were there get one each
    pg.apply_schema(MIGRATION)
    assert dict(pg._all("SELECT id, token FROM company_requests")) == tokens
    columns = pg._all("SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema = %s "
                      "AND table_name = 'company_requests' AND column_name IN ('token', 'ip_hash') ORDER BY 1", (pg.schema,))
    assert columns == [("ip_hash", "text", "YES"), ("token", "uuid", "NO")]
    unique = pg._one("SELECT count(*) FROM pg_constraint WHERE conrelid = 'company_requests'::regclass AND contype = 'u'")
    assert unique == 1  # running it again adds no second constraint

    import psycopg

    with pytest.raises(psycopg.errors.UniqueViolation):
        pg.conn.execute("UPDATE company_requests SET token = %s WHERE id = %s", (tokens[first], second))


def test_the_view_does_not_open_the_table_to_other_roles(pg) -> None:
    options = pg._one("SELECT reloptions FROM pg_class WHERE oid = 'release_rows'::regclass")
    assert options == ["security_invoker=true"]
