"""Pure accounting helpers: CSV formula-injection defence and GL mapping lookup."""

from __future__ import annotations

from app.core.csvutil import csv_safe
from app.modules.accounting.service import gl_account
from app.modules.cost_codes.models import CostCode


def test_csv_safe_neutralises_formulas() -> None:
    for dangerous in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\tx", "\rx"):
        assert csv_safe(dangerous).startswith("'")
    assert csv_safe("ABC Steel Supply") == "ABC Steel Supply"
    assert csv_safe(None) == ""
    assert csv_safe(1200) == "1200"


def test_gl_account_mapping() -> None:
    assert gl_account(None) is None
    assert gl_account(CostCode(external_mapping_json={})) is None
    assert gl_account(CostCode(external_mapping_json={"gl_account": "  "})) is None
    assert gl_account(CostCode(external_mapping_json={"gl_account": " 5100 "})) == "5100"
