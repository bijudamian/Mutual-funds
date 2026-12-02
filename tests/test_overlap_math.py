from __future__ import annotations

from pathlib import Path

from src.data_access import load_funds, load_profiles
from src.engine.overlap import analyze_overlap
from src.parsing import parse_portfolio

ROOT = Path(__file__).resolve().parents[1]


def test_pairwise_overlap_matches_minimum_common_stock_weights():
    funds = load_funds()
    first, second = "UTI Nifty 50 Index Fund", "ICICI Prudential Bluechip Fund"
    text = (
        "as_of_date,scheme_name,current_value,purchase_date,purchase_cost\n"
        f"2026-12-02,{first},700000,2024-01-01,600000\n"
        f"2026-12-02,{second},300000,2024-01-01,250000\n"
    )
    parsed = parse_portfolio(text, "pair.csv", funds)
    output = analyze_overlap(parsed, load_profiles()["Moderate"])
    holdings = {f.scheme_name: {h.ticker: h.weight for h in f.holdings if h.asset_class == "equity"} for f in funds}
    expected_pair = sum(min(holdings[first][ticker], holdings[second][ticker]) for ticker in holdings[first].keys() & holdings[second].keys()) * 100
    actual_pair = next(row.overlap_pct for row in output.pairwise if {row.fund_a, row.fund_b} == {first, second})
    assert abs(actual_pair - expected_pair) < 0.001
    assert output.matrix_funds.index(first) != output.matrix_funds.index(second)
    i, j = output.matrix_funds.index(first), output.matrix_funds.index(second)
    assert output.matrix_pct[i][j] == output.matrix_pct[j][i] == actual_pair


def test_effective_stock_weight_and_sector_total_are_value_weighted():
    funds = load_funds()
    first, second = "UTI Nifty 50 Index Fund", "ICICI Prudential Bluechip Fund"
    text = (
        "as_of_date,scheme_name,current_value,purchase_date,purchase_cost\n"
        f"2026-12-02,{first},700000,2024-01-01,600000\n"
        f"2026-12-02,{second},300000,2024-01-01,250000\n"
    )
    parsed = parse_portfolio(text, "pair.csv", funds)
    output = analyze_overlap(parsed, load_profiles()["Moderate"])
    weights = {f.scheme_name: {h.ticker: h.weight for h in f.holdings} for f in funds}
    expected = (0.7 * weights[first]["HDFCBANK"] + 0.3 * weights[second]["HDFCBANK"]) * 100
    actual = next(row.weight_pct for row in output.stocks if row.ticker == "HDFCBANK")
    assert abs(actual - expected) < 0.001
    assert abs(sum(row.weight_pct for row in output.sectors) - 100) < 0.01
    assert all(row.fund_count >= 2 for row in output.top_overlapping_stocks)
