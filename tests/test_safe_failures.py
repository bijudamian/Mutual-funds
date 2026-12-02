from __future__ import annotations

from pathlib import Path

import pytest

from src.agent import run_audit
from src.data_access import fetch_latest_nav, load_funds
from src.parsing import PortfolioParseError, parse_portfolio
from src.schemas import NavLookupResult

ROOT = Path(__file__).resolve().parents[1]


def test_unknown_funds_below_fifty_percent_halt_rebalancing():
    path = ROOT / "data/sample_portfolios/safe_failure_unknown_funds.csv"
    result = run_audit(path.read_text(encoding="utf-8-sig"), path.name)
    assert result.halted is True
    assert result.plan is None and result.overlap is None
    assert result.parsed.verified_coverage_pct < 50
    assert "Unknown Alpha Equity Strategy" in result.halt_reason


def test_empty_file_fails_closed():
    with pytest.raises(PortfolioParseError, match="empty"):
        parse_portfolio(" \n", "empty.csv", load_funds())


def test_negative_values_fail_closed():
    text = "as_of_date,scheme_name,current_value\n2026-12-02,UTI Nifty 50 Index Fund,-100\n"
    with pytest.raises(PortfolioParseError, match="cannot be negative"):
        parse_portfolio(text, "negative.csv", load_funds())


def test_explicit_weights_not_summing_to_one_hundred_fail_closed():
    text = (
        "as_of_date,scheme_name,current_value,target_weight_pct\n"
        "2026-12-02,UTI Nifty 50 Index Fund,60000,60\n"
        "2026-12-02,ICICI Prudential Bluechip Fund,40000,30\n"
    )
    with pytest.raises(PortfolioParseError, match="sum to"):
        parse_portfolio(text, "weights.csv", load_funds())


def test_partial_coverage_holds_unknown_fund_unchanged():
    text = (
        "as_of_date,scheme_name,current_value,purchase_date,purchase_cost,monthly_sip\n"
        "2026-12-02,UTI Nifty 50 Index Fund,700000,2024-01-01,600000,10000\n"
        "2026-12-02,Unknown Alpha Equity Strategy,300000,2024-01-01,250000,5000\n"
    )
    result = run_audit(text, "partial.csv", "Moderate")
    assert not result.halted
    unknown = next(row for row in result.plan.targets if not row.is_verified)
    assert unknown.current_value_rupees == unknown.target_value_rupees == 300000
    assert unknown.action == "HOLD"


def test_nav_lookup_rejects_unverified_code_without_network():
    result = fetch_latest_nav("not-a-code")
    assert isinstance(result, NavLookupResult)
    assert result.status == "unavailable"
    assert result.nav is None
