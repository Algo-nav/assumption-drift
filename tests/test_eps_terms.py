"""The EPS search terms of 04_outcomes: Caterpillar's "profit" wording is found, and no other company's lines move."""

from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date
from pathlib import Path

import pytest

from pipeline import common

outcomes = importlib.import_module("pipeline.04_outcomes")
cand = importlib.import_module("pipeline.02_candidates")

FIXTURES = Path(__file__).parent / "fixtures"
CONFIG = common.load_config()
NUMBER = cand.Settings.from_config(CONFIG["candidates"]).number
SNAPSHOT = json.loads((FIXTURES / "eps_outcome_lines.json").read_text())
COMPANIES = {c.cik: c for c in common.companies(CONFIG)}
CAT = "0000018230"
RELEASE = "0000018230-20-000020"


def test_the_caterpillar_fy2019_release_offers_the_full_year_profit_sentence(tmp_path, monkeypatch) -> None:
    """The fixture is the opening of the release, verbatim as the extractor gives it, up to the first note on adjusted profit."""
    folder = tmp_path / CAT
    folder.mkdir()
    text = (FIXTURES / "cat_4q2019_release_head.txt").read_text(encoding="utf-8")
    page = "<html><body>" + "".join(f"<p>{line.replace('&', '&amp;')}</p>" for line in text.split("\n")) + "</body></html>"
    (folder / f"{RELEASE}.html").write_bytes(page.encode())
    (folder / f"{RELEASE}.meta.json").write_text(json.dumps({
        "cik": CAT, "accession": RELEASE, "filing_type": "8-K", "filed_at": "2020-01-31", "http_status": 200,
        "final_url": "https://www.sec.gov/Archives/edgar/data/18230/000001823020000020/catex9914q2019earnings.htm",
        "fetched_at": "2026-12-26T09:22:00+00:00", "content_sha256": "0" * 64}))
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    company = COMPANIES[CAT]
    row = {"draft_id": "D1", "cik": CAT, "ticker": "CAT", "company": company.name, "assumption": {
        "metric": "EPS GAAP", "unit": "USD per share", "target_period": "FY2019", "stated_at": "2019-10-23", "target_low": 10.9,
        "target_high": 11.4, "text": "Full-year profit per share outlook range lowered to $10.90 to $11.40"}}
    _, index, reasons = outcomes.build_outcome_requests({CAT: [row]}, {CAT: outcomes.DocStore(company)}, CONFIG["outcomes"], NUMBER,
                                                        today=date(2026, 12, 26))
    assert reasons == {}
    sentences = [line.sentence for line in index["o-D1"][1]]
    assert "Full-year profit was $10.74 per share in 2019, compared with profit of $10.26 per share in 2018." in sentences
    assert not any("djusted profit" in s for s in sentences)  # the adjusted figure is not a GAAP row's


@pytest.mark.parametrize("cik", sorted(SNAPSHOT["companies"]), ids=lambda cik: COMPANIES[cik].ticker)
def test_every_other_company_offers_the_lines_it_offered_before_the_profit_terms(cik) -> None:
    """The snapshot was taken with the terms as they were: for each EPS draft, a hash of the lines offered, or the reason for
    none. It needs the cached filings and drafts, which are git-ignored, so a fresh checkout skips it."""
    company, want = COMPANIES[cik], SNAPSHOT["companies"][cik]
    drafts = [d for d in outcomes.load_drafts(company) if d["draft_id"] in want]
    if not drafts or not (common.RAW_DIR / cik).exists():
        pytest.skip("needs data/drafts/ and data/raw/ (git-ignored)")
    _, index, reasons = outcomes.build_outcome_requests({cik: drafts}, {cik: outcomes.DocStore(company)}, CONFIG["outcomes"], NUMBER,
                                                        today=date.fromisoformat(SNAPSHOT["today"]))
    got = {}
    for d in drafts:
        hit = index.get(f"o-{d['draft_id']}")
        got[d["draft_id"]] = reasons[d["draft_id"]] if hit is None else hashlib.sha256(
            json.dumps([[line.accession, line.char_start, line.sentence] for line in hit[1]]).encode()).hexdigest()
    assert got == {i: want[i] for i in got}
