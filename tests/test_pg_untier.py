"""The verifier's no and the machine tier: mark_machine_tier leaves such a row alone, and the one-off script undoes it."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import pilot_rows

pytestmark = pytest.mark.postgres

CIK, ACCESSION = "0000000123", "0000000123-24-000001"
_spec = importlib.util.spec_from_file_location("untier_verifier_no", Path(__file__).resolve().parent.parent / "scripts" / "untier_verifier_no.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture
def db(pg):
    pg.upsert_company(CIK, ticker="EXMP", name="Example Corporation", status="built", fiscal_year_end_month=12)
    pilot_rows.filing(pg, CIK, ACCESSION, "2024-02-01")
    return pg


def tiers(db):
    return dict(db._all("SELECT record_id, review_tier FROM statements"))


def shown(db):
    return {r for (r,) in db._all("SELECT record_id FROM release_rows")}


def test_a_row_the_verifier_said_no_to_is_never_tiered(db) -> None:
    yes = pilot_rows.statement(db, CIK, 0, ACCESSION, verify="yes")
    no = pilot_rows.statement(db, CIK, 1, ACCESSION, verify="no")
    unchecked = pilot_rows.statement(db, CIK, 2, ACCESSION)
    assert db.mark_machine_tier(CIK) == 2
    assert tiers(db) == {yes: "machine", no: None, unchecked: "machine"}
    assert db._one("SELECT review_decision FROM statements WHERE record_id = %s", (no,)) is None  # undecided: it waits for review
    assert shown(db) == {yes, unchecked}
    assert db.mark_machine_tier(CIK) == 0 and tiers(db)[no] is None  # a later build does not tier it either


def test_the_script_prints_in_a_dry_run_and_clears_only_with_apply(db, monkeypatch, capsys) -> None:
    yes = pilot_rows.statement(db, CIK, 0, ACCESSION, verify="yes", tier="machine")
    no = pilot_rows.statement(db, CIK, 1, ACCESSION, verify="no", tier="machine")
    hand = pilot_rows.statement(db, CIK, 2, ACCESSION, verify="no", tier="hand", approved=True, published="unresolved")
    rejected = pilot_rows.statement(db, CIK, 3, ACCESSION, verify="no", tier="machine", approved=False, rejected=True)
    before = tiers(db)
    monkeypatch.setenv("DATABASE_URL", db.url)
    monkeypatch.setenv("STORE_SCHEMA", db.schema)
    assert script.main([]) == 0
    assert capsys.readouterr().out == f"{no}\ndry run: 1 row(s) would be untiered; add --apply to write\n" and tiers(db) == before
    assert script.main(["--apply"]) == 0
    assert capsys.readouterr().out == f"{no}\n1 row(s) untiered\n"
    assert tiers(db) == {yes: "machine", no: None, hand: "hand", rejected: "machine"}  # a decided row keeps its tier
    assert script.main(["--apply"]) == 0 and capsys.readouterr().out == "0 row(s) untiered\n"
