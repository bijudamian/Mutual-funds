"""Pandas-backed deterministic look-through exposure, overlap, HHI and threshold math."""
from __future__ import annotations

import pandas as pd

from src.schemas import OverlapAnalysis, ParsedPortfolio, PairwiseOverlap, RiskBreach, RiskProfile, SectorExposure, StockExposure


def _exposure_rows(parsed: ParsedPortfolio, total_value: float) -> pd.DataFrame:
    rows = []
    for resolved in parsed.resolved:
        if resolved.fund is None:
            continue
        for holding in resolved.fund.holdings:
            rows.append({
                "fund": resolved.fund.scheme_name,
                "fund_value": resolved.position.current_value,
                "ticker": holding.ticker,
                "sector": holding.sector,
                "asset_class": holding.asset_class,
                "fund_weight": holding.weight,
                "portfolio_weight": resolved.position.current_value / total_value * holding.weight,
            })
    return pd.DataFrame(rows)


def _stock_rows(frame: pd.DataFrame, total_value: float) -> list[StockExposure]:
    equity = frame[frame["asset_class"] == "equity"]
    if equity.empty:
        return []
    grouped = equity.groupby("ticker", as_index=False).agg(
        weight=("portfolio_weight", "sum"),
        sector=("sector", "first"),
        funds=("fund", lambda values: sorted(set(values))),
    )
    grouped = grouped.sort_values(["weight", "ticker"], ascending=[False, True])
    return [StockExposure(
        ticker=row.ticker,
        sector=row.sector,
        weight_pct=round(float(row.weight) * 100, 4),
        rupee_exposure=round(float(row.weight) * total_value, 2),
        contributing_funds=row.funds,
        fund_count=len(row.funds),
    ) for row in grouped.itertuples(index=False)]


def analyze_overlap(parsed: ParsedPortfolio, profile: RiskProfile) -> OverlapAnalysis:
    """Analyze the verified slice only; unverified capital is never assigned invented holdings."""
    resolved = [item for item in parsed.resolved if item.fund is not None]
    total_value = sum(item.position.current_value for item in resolved)
    if total_value <= 0:
        raise ValueError("No verified portfolio value is available for overlap analysis")
    frame = _exposure_rows(parsed, total_value)
    stock_rows = _stock_rows(frame, total_value)
    overlapping = [stock for stock in stock_rows if stock.fund_count >= 2][:10]

    funds = [item.fund for item in resolved]
    fund_values = {item.fund.scheme_name: item.position.current_value for item in resolved}
    equity_value = sum(fund_values[fund.scheme_name] for fund in funds if fund.asset_class == "equity")
    debt_value = total_value - equity_value
    fund_names = sorted(fund_values)
    fund_weights: dict[str, dict[str, float]] = {}
    for row in frame[frame["asset_class"] == "equity"].itertuples(index=False):
        fund_weights.setdefault(row.fund, {})[row.ticker] = float(row.fund_weight)

    pairwise: list[PairwiseOverlap] = []
    matrix = [[0.0 for _ in fund_names] for _ in fund_names]
    for i, a in enumerate(fund_names):
        matrix[i][i] = 100.0
        for j in range(i + 1, len(fund_names)):
            b = fund_names[j]
            wa, wb = fund_weights.get(a, {}), fund_weights.get(b, {})
            overlap = sum(min(wa[ticker], wb[ticker]) for ticker in wa.keys() & wb.keys())
            pct = round(overlap * 100, 4)
            pairwise.append(PairwiseOverlap(fund_a=a, fund_b=b, overlap_pct=pct))
            matrix[i][j] = matrix[j][i] = pct
    avg_pairwise = sum(item.overlap_pct for item in pairwise) / len(pairwise) if pairwise else 0.0

    sector_frame = frame.copy()
    sectors = sector_frame.groupby("sector", as_index=False)["portfolio_weight"].sum().sort_values("portfolio_weight", ascending=False)
    sector_rows = [SectorExposure(sector=row.sector, weight_pct=round(float(row.portfolio_weight) * 100, 4), rupee_exposure=round(float(row.portfolio_weight) * total_value, 2)) for row in sectors.itertuples(index=False)]
    stock_weights = [stock.weight_pct / 100 for stock in stock_rows]
    equity_stock_weight = sum(stock_weights)
    normalized = [weight / equity_stock_weight for weight in stock_weights] if equity_stock_weight else []
    hhi = sum(weight * weight for weight in normalized)
    equity_pct = equity_value / total_value * 100.0
    if profile.equity_min_pct <= equity_pct <= profile.equity_max_pct:
        fit = 1.0
    else:
        gap = profile.equity_min_pct - equity_pct if equity_pct < profile.equity_min_pct else equity_pct - profile.equity_max_pct
        fit = max(0.0, 1.0 - gap / 100.0)
    diversification_score = max(0.0, min(100.0, 50.0 * (1.0 - hhi) + 25.0 * (1.0 - min(avg_pairwise / 100.0, 1.0)) + 25.0 * fit))

    breaches: list[RiskBreach] = []
    for stock in stock_rows:
        if stock.weight_pct > profile.max_single_stock_pct:
            breaches.append(RiskBreach(kind="single_stock", subject=stock.ticker, actual_pct=stock.weight_pct, threshold_pct=profile.max_single_stock_pct, excess_pct=round(stock.weight_pct - profile.max_single_stock_pct, 4), severity="high" if stock.weight_pct >= profile.max_single_stock_pct * 1.25 else "medium"))
    for sector in sector_rows:
        if sector.sector != "Debt" and sector.weight_pct > profile.max_sector_pct:
            breaches.append(RiskBreach(kind="sector", subject=sector.sector, actual_pct=sector.weight_pct, threshold_pct=profile.max_sector_pct, excess_pct=round(sector.weight_pct - profile.max_sector_pct, 4), severity="high" if sector.weight_pct >= profile.max_sector_pct * 1.2 else "medium"))
    if equity_pct < profile.equity_min_pct or equity_pct > profile.equity_max_pct:
        boundary = profile.equity_min_pct if equity_pct < profile.equity_min_pct else profile.equity_max_pct
        breaches.append(RiskBreach(kind="equity_allocation", subject="Equity allocation", actual_pct=round(equity_pct, 4), threshold_pct=boundary, excess_pct=round(abs(equity_pct - boundary), 4), severity="high" if abs(equity_pct - boundary) > 15 else "medium"))
    if parsed.verified_coverage_pct < 100:
        breaches.append(RiskBreach(kind="coverage", subject="Verified holdings coverage", actual_pct=round(parsed.verified_coverage_pct, 4), threshold_pct=100.0, excess_pct=round(100.0 - parsed.verified_coverage_pct, 4), severity="high" if parsed.verified_coverage_pct < 80 else "medium"))

    return OverlapAnalysis(
        total_value=round(total_value, 2), equity_value=round(equity_value, 2), debt_value=round(debt_value, 2),
        equity_allocation_pct=round(equity_pct, 4), average_pairwise_overlap_pct=round(avg_pairwise, 4),
        hhi=round(hhi, 6), diversification_score=round(diversification_score, 2), stocks=stock_rows,
        top_overlapping_stocks=overlapping, pairwise=pairwise, sectors=sector_rows, breaches=breaches,
        matrix_funds=fund_names, matrix_pct=matrix,
        monthly_sip=round(sum(item.position.monthly_sip for item in resolved), 2),
    )
