from __future__ import annotations

from src.data_access import load_funds
from src.engine.tax import estimate_tax
from src.parsing import parse_portfolio

AS_OF = "2026-12-02"


def tax_for(csv_rows: str):
    header = "as_of_date,scheme_name,current_value,monthly_sip,purchase_date,purchase_cost\n"
    parsed = parse_portfolio(header + csv_rows, "tax.csv", load_funds())
    return estimate_tax(parsed, 30.0)


def test_equity_stcg_is_twenty_percent_and_exit_load_is_separate():
    result = tax_for(f"{AS_OF},HDFC Flexi Cap Fund,110000,0,2026-10-01,100000\n")
    assert result.estimated_tax_rupees == 2000.0
    assert result.estimated_exit_load_rupees == 1100.0
    assert result.items[0].tax_type == "equity_STCG"


def test_equity_ltcg_uses_shared_125000_exemption_boundary():
    result = tax_for(
        f"{AS_OF},HDFC Flexi Cap Fund,200000,0,2024-01-01,100000\n"
        f"{AS_OF},HDFC Flexi Cap Fund,300000,0,2024-02-01,175000\n"
    )
    assert result.eligible_equity_ltcg_gains_rupees == 225000.0
    assert result.annual_ltcg_exemption_used_rupees == 125000.0
    assert result.estimated_tax_rupees == 12500.0


def test_debt_slab_and_exit_load_are_applied_separately():
    result = tax_for(f"{AS_OF},HDFC Corporate Bond Fund,110000,0,2026-10-01,100000\n")
    assert result.estimated_tax_rupees == 3000.0
    assert result.estimated_exit_load_rupees == 1100.0
    assert result.items[0].tax_type == "debt_slab"


def test_missing_purchase_details_never_produce_a_fake_tax_number():
    result = tax_for(f"{AS_OF},HDFC Flexi Cap Fund,110000,0,,100000\n")
    assert result.estimated_tax_rupees is None
    assert result.estimated_exit_load_rupees is None
    assert result.unknown_lot_count == 1
    assert result.items[0].tax_rupees is None


def test_missing_cost_keeps_tax_unknown_but_computes_known_exit_load():
    result = tax_for(f"{AS_OF},HDFC Flexi Cap Fund,110000,0,2026-10-01,\n")
    assert result.estimated_tax_rupees is None
    assert result.estimated_exit_load_rupees == 1100.0
    assert result.items[0].tax_rupees is None
    assert result.items[0].exit_load_rupees == 1100.0
