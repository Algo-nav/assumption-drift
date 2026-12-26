"""One-off: take the machine tier off the rows the verifier said no to, so no page shows them until a person decides.

    python scripts/untier_verifier_no.py            print the record_ids and change nothing
    python scripts/untier_verifier_no.py --apply    clear review_tier on them, and print them

The worker no longer gives such a row a tier (research_record.store.mark_machine_tier); this is for rows marked before that.
Only rows with review_tier = 'machine', aid_verify = 'no' and no decision are touched: on a row a person has decided the
tier only says where the row came from. Needs DATABASE_URL (the environment, or .env at the repo root); STORE_SCHEMA picks
the schema (default public). Running it twice changes nothing more.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_record import store  # noqa: E402

WHERE = "review_tier = 'machine' AND aid_verify = 'no' AND review_decision IS NULL"


def untier(db: Any, *, apply: bool) -> list[str]:
    """The record_ids of the rows, in order; with `apply` their review_tier is cleared."""
    if apply:
        return sorted(r for (r,) in db.conn.execute(f"UPDATE statements SET review_tier = NULL WHERE {WHERE} RETURNING record_id").fetchall())
    return [r for (r,) in db.conn.execute(f"SELECT record_id FROM statements WHERE {WHERE} ORDER BY record_id").fetchall()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clear the machine tier on undecided rows the verifier said no to.")
    parser.add_argument("--apply", action="store_true", help="write the change; without it this is a dry run")
    args = parser.parse_args(argv)
    db = store.PostgresBackend()
    try:
        ids = untier(db, apply=args.apply)
    finally:
        db.close()
    for record_id in ids:
        print(record_id)
    print(f"{len(ids)} row(s) untiered" if args.apply else f"dry run: {len(ids)} row(s) would be untiered; add --apply to write")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
