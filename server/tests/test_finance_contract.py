"""The Finance fields Natro relies on are still in Finance Planner's connector contract (its
internal/connect/testdata/v1_fields.txt). The connector only ever adds fields, and its own test fails a removal; this
one catches the other side: Natro (finance.py, finance_events.py, FINANCIST.md) starting to rely on a field Finance
doesn't have. The file is found at NATRO_FINANCE_FIELDS, or in a checkout of Finance beside this repo (CI checks one
out); without either it's skipped."""
import os
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2]
CANDIDATES = [os.environ.get("NATRO_FINANCE_FIELDS", ""),
              HERE.parent / "Finance Planner" / "internal/connect/testdata/v1_fields.txt",
              HERE.parent / "natro-finance" / "internal/connect/testdata/v1_fields.txt"]

# question: field, as v1_fields.txt writes them.
RELIED_ON = [
    # finance_events.py
    "events: cursor", "events: events[].id", "events: events[].kind", "events: events[].line", "events: events[].text",
    # finance.py's writes
    "actions/cash: said", "actions/cash: undo", "actions/note: said", "actions/undo: said",
    # FINANCIST.md
    "position: spendable_gel", "position: set_aside_gel", "position: as_of",
    "afford: typical.net_gel", "afford: until_pay.free_after_gel", "afford: salary.late",
    "purchase: transaction.id", "purchase: transaction.merchant_id",
]


def fields():
    for candidate in CANDIDATES:
        if candidate and Path(candidate).is_file():
            return set(Path(candidate).read_text(encoding="utf-8").splitlines())
    pytest.skip("Finance Planner's v1_fields.txt isn't here (NATRO_FINANCE_FIELDS)")


def test_what_natro_relies_on_is_in_the_contract():
    have = fields()
    assert [field for field in RELIED_ON if field not in have] == []
