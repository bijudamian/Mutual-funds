"""Tax and exit-load estimates computed from supplied lot dates and cost basis."""
from __future__ import annotations

from calendar import monthrange
from datetime import date

from src.schemas import ParsedPortfolio, TaxAnalysis, TaxLotResult

LTCG_EQUITY_EXEMPTION_RUPEES = 125_000.0
EQUITY_STCG_RATE = 0.20
EQUITY_LTCG_RATE = 0.125
DEBT_RECLASSIFICATION_DATE = date(2023, 4, 1)


def _under_twelve_months(purchase_date: date, as_of: date) -> bool:
    year = purchase_date.year + 1
    day = min(purchase_date.day, monthrange(year, purchase_date.month)[1])
    return as_of < purchase_date.replace(year=year, day=day)


def estimate_tax(
    parsed: ParsedPortfolio,
    income_tax_slab_pct: float = 30.0,
    sell_by_fund: dict[str, float] | None = None,
) -> TaxAnalysis:
    """Estimate tax on all positions or on requested partial sales.

    If a lot lacks its date or cost, its tax remains unknown. When `sell_by_fund` is
    provided, each lot's value and cost are scaled pro rata to that fund's sale amount.
    """
    if not 0 <= income_tax_slab_pct <= 100:
        raise ValueError("Income tax slab must be between 0 and 100 percent")
    as_of = parsed.portfolio.as_of_date
    provisional: list[dict] = []
    for resolved in parsed.resolved:
        if resolved.fund is None:
            continue
        position, fund = resolved.position, resolved.fund
        requested_sale = position.current_value if sell_by_fund is None else sell_by_fund.get(fund.scheme_name, 0.0)
        sale_value = min(max(float(requested_sale), 0.0), position.current_value)
        if sale_value <= 0:
            continue
        fraction = sale_value / position.current_value if position.current_value else 0.0
        lots = position.lots
        if not lots:
            provisional.append({"name": fund.scheme_name, "index": 0, "days": None, "gain": None, "tax": None, "load": None, "type": "unknown", "status": "unknown", "note": "No dated purchase lots were supplied."})
            continue
        for index, lot in enumerate(lots, start=1):
            if lot.purchase_date is None:
                provisional.append({"name": fund.scheme_name, "index": index, "days": None, "gain": None, "tax": None, "load": None, "type": "unknown", "status": "unknown", "note": "Purchase date is required for holding period, tax and exit-load estimates."})
                continue
            days = (as_of - lot.purchase_date).days
            if days < 0:
                provisional.append({"name": fund.scheme_name, "index": index, "days": days, "gain": None, "tax": None, "load": None, "type": "unknown", "status": "unknown", "note": "Purchase date is after the portfolio as-of date."})
                continue
            current_value = lot.current_value * fraction
            if lot.purchase_cost is None:
                load = current_value * fund.exit_load_pct / 100.0 if days < fund.exit_load_days else 0.0
                provisional.append({"name": fund.scheme_name, "index": index, "days": days, "gain": None, "tax": None, "load": round(load, 2), "type": "unknown", "status": "unknown", "note": "Purchase cost is required for a tax estimate; exit load is calculated separately from the known date."})
                continue
            cost_basis = lot.purchase_cost * fraction
            gain = max(0.0, current_value - cost_basis)
            if fund.asset_class == "equity" and fund.equity_pct >= 65:
                tax_type = "equity_STCG" if _under_twelve_months(lot.purchase_date, as_of) else "equity_LTCG"
            elif fund.asset_class == "debt" and lot.purchase_date >= DEBT_RECLASSIFICATION_DATE:
                tax_type = "debt_slab"
            elif fund.asset_class == "debt":
                tax_type = "debt_pre_2023_unknown"
            else:
                tax_type = "unsupported_classification"
            load = current_value * fund.exit_load_pct / 100.0 if days < fund.exit_load_days else 0.0
            provisional.append({"name": fund.scheme_name, "index": index, "days": days, "gain": gain, "tax": None, "load": round(load, 2), "type": tax_type, "status": "estimated", "note": None})

    ltcg_remaining = LTCG_EQUITY_EXEMPTION_RUPEES
    ltcg_rows = sorted(
        (row for row in provisional if row["type"] == "equity_LTCG" and row["gain"] is not None),
        key=lambda row: (row["days"], row["name"], row["index"]), reverse=True,
    )
    eligible_ltcg_gains = sum(row["gain"] for row in ltcg_rows)
    for row in ltcg_rows:
        exempt = min(row["gain"], ltcg_remaining)
        ltcg_remaining -= exempt
        row["tax"] = round((row["gain"] - exempt) * EQUITY_LTCG_RATE, 2)
    for row in provisional:
        if row["status"] == "unknown":
            continue
        if row["type"] == "equity_STCG":
            row["tax"] = round(row["gain"] * EQUITY_STCG_RATE, 2)
        elif row["type"] == "debt_slab":
            row["tax"] = round(row["gain"] * income_tax_slab_pct / 100.0, 2)
        elif row["type"] in {"debt_pre_2023_unknown", "unsupported_classification"}:
            row["tax"] = None
            row["status"] = "unknown"
            row["note"] = "Tax treatment for this asset class/date combination is outside this demo's supported assumptions."

    items = [TaxLotResult(
        scheme_name=row["name"], lot_index=row["index"], holding_period_days=row["days"],
        gain_rupees=None if row["gain"] is None else round(row["gain"], 2), tax_rupees=row["tax"],
        exit_load_rupees=row["load"], tax_type=row["type"], status=row["status"], note=row["note"],
    ) for row in provisional]
    known_tax = round(sum(item.tax_rupees or 0.0 for item in items), 2)
    unknown_count = sum(item.status == "unknown" for item in items)
    tax_total = None if unknown_count else known_tax
    loads_known = [item.exit_load_rupees for item in items if item.exit_load_rupees is not None]
    loads_total = round(sum(loads_known), 2) if len(loads_known) == len(items) else None
    used_exemption = round(LTCG_EQUITY_EXEMPTION_RUPEES - ltcg_remaining, 2)
    assumptions = [
        "Indicative estimate only; surcharge, cess, tax-loss set-off, grandfathering and individual facts are not modeled.",
        "Equity-oriented classification uses local illustrative equity_pct; the model uses a 65% threshold.",
        "The ₹1,25,000 equity LTCG exemption is shared across eligible known lots in this analysis, ordered by holding period.",
        "Debt bought before 1 Apr 2023 is marked unknown pending the historical tax regime; do not use a fabricated figure.",
        "Exit load uses illustrative local fund metadata and is shown separately from tax.",
    ]
    return TaxAnalysis(
        items=items, estimated_tax_rupees=tax_total, known_tax_rupees=known_tax,
        estimated_exit_load_rupees=loads_total, unknown_lot_count=unknown_count,
        annual_ltcg_exemption_used_rupees=used_exemption,
        eligible_equity_ltcg_gains_rupees=round(eligible_ltcg_gains, 2),
        income_tax_slab_pct=income_tax_slab_pct, assumptions=assumptions,
    )
