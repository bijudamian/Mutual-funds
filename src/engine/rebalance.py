"""Constrained deterministic target allocation and simulated post-trade exposures."""
from __future__ import annotations

import math

from src.engine.overlap import analyze_overlap
from src.engine.tax import estimate_tax
from src.schemas import FundTarget, GlidePathComparison, ParsedPortfolio, RebalancePlan, RiskProfile


def _with_values(parsed: ParsedPortfolio, values: dict[str, float]) -> ParsedPortfolio:
    updated = []
    for resolved in parsed.resolved:
        if resolved.fund is None:
            updated.append(resolved)
            continue
        name = resolved.fund.scheme_name
        position = resolved.position.model_copy(update={"current_value": round(values.get(name, resolved.position.current_value), 2)})
        updated.append(resolved.model_copy(update={"position": position}))
    return parsed.model_copy(update={"resolved": updated})


def _weight_maps(parsed: ParsedPortfolio) -> tuple[dict[str, str], dict[str, dict[str, float]]]:
    classes: dict[str, str] = {}
    weights: dict[str, dict[str, float]] = {}
    for resolved in parsed.resolved:
        if resolved.fund is None:
            continue
        name = resolved.fund.scheme_name
        classes[name] = resolved.fund.asset_class
        for holding in resolved.fund.holdings:
            if holding.asset_class == "equity":
                weights.setdefault(name, {})[holding.ticker] = holding.weight
    return classes, weights


def _spread_class(values: dict[str, float], names: list[str], target_total: float) -> None:
    current_total = sum(values[name] for name in names)
    if current_total <= 0 or not names:
        return
    for name in names:
        values[name] = target_total * values[name] / current_total


def _reduce_concentration(parsed: ParsedPortfolio, values: dict[str, float], profile: RiskProfile) -> tuple[dict[str, float], list[str]]:
    classes, weights = _weight_maps(parsed)
    equity_names = [name for name, asset in classes.items() if asset == "equity"]
    warnings: list[str] = []
    for _ in range(160):
        metrics = analyze_overlap(_with_values(parsed, values), profile)
        actionable = [b for b in metrics.breaches if b.kind in {"single_stock", "sector"}]
        if not actionable:
            return values, warnings
        breach = max(actionable, key=lambda b: (b.excess_pct, b.kind, b.subject))
        if breach.kind == "single_stock":
            factor = {name: weights.get(name, {}).get(breach.subject, 0.0) for name in equity_names}
        else:
            factor = {}
            for name in equity_names:
                factor[name] = sum(h.weight for h in next(r.fund for r in parsed.resolved if r.fund and r.fund.scheme_name == name).holdings if h.asset_class == "equity" and h.sector == breach.subject)
        donors = sorted(equity_names, key=lambda name: (-factor.get(name, 0.0) * values[name], name))
        receivers = sorted(equity_names, key=lambda name: (factor.get(name, 0.0), name))
        move = None
        total = sum(values.values())
        for donor in donors:
            for receiver in receivers:
                delta_factor = factor.get(donor, 0.0) - factor.get(receiver, 0.0)
                if donor != receiver and values[donor] > 0 and delta_factor > 0.002:
                    required = breach.excess_pct / 100.0 * total / delta_factor
                    amount = min(values[donor], required)
                    if amount >= 0.01:
                        move = (donor, receiver, amount)
                        break
            if move:
                break
        if not move:
            warnings.append(f"Could not fully reduce {breach.kind} breach for {breach.subject}: no lower-exposure verified equity fund is available.")
            return values, warnings
        donor, receiver, amount = move
        values[donor] -= amount
        values[receiver] += amount
    warnings.append("Concentration adjustment reached its deterministic 160-step limit; residual breaches remain in the simulation.")
    return values, warnings


def build_plan(parsed: ParsedPortfolio, before, profile: RiskProfile, income_tax_slab_pct: float = 30.0, correction_hint: str | None = None) -> RebalancePlan:
    """Create fund targets, exact sale/buy values, and before/after look-through exposures."""
    all_value = sum(item.position.current_value for item in parsed.resolved)
    verified = [item for item in parsed.resolved if item.fund is not None]
    verified_value = sum(item.position.current_value for item in verified)
    if all_value <= 0 or verified_value <= 0:
        raise ValueError("A positive verified portfolio value is required for a rebalancing plan")
    values = {item.fund.scheme_name: item.position.current_value for item in verified}
    unknown_value = sum(item.position.current_value for item in parsed.resolved if item.fund is None)
    warnings = list(parsed.warnings)
    explicit = all(item.position.target_weight_pct is not None for item in parsed.resolved)
    if correction_hint:
        warnings.append("Verification feedback: " + correction_hint)
    elif explicit:
        desired = {item.fund.scheme_name: float(item.position.target_weight_pct or 0.0) for item in verified}
        desired_total = sum(desired.values())
        if desired_total <= 0:
            raise ValueError("Verified target weights must total more than zero")
        for name in desired:
            values[name] = (verified_value * desired[name] / desired_total)
        if unknown_value:
            warnings.append("Unverified funds are fixed at current values; verified target weights were normalized to the remaining verified slice.")
    else:
        classes, _ = _weight_maps(parsed)
        equity_names = [name for name, asset in classes.items() if asset == "equity"]
        debt_names = [name for name, asset in classes.items() if asset == "debt"]
        if equity_names and debt_names:
            equity_target = verified_value * profile.equity_target_pct / 100.0
            _spread_class(values, equity_names, equity_target)
            _spread_class(values, debt_names, verified_value - equity_target)
        elif equity_names:
            current_equity_pct = sum(values[name] for name in equity_names) / verified_value * 100.0
            if current_equity_pct > profile.equity_max_pct:
                warnings.append("No verified debt funds are available; the profile equity allocation target cannot be met without introducing an out-of-portfolio fund.")
        values, concentration_warnings = _reduce_concentration(parsed, values, profile)
        warnings.extend(concentration_warnings)
    # Correct floating-point drift without changing unverified positions.
    residual = verified_value - sum(values.values())
    if abs(residual) > 0.001:
        values[verified[-1].fund.scheme_name] += residual

    after = analyze_overlap(_with_values(parsed, values), profile)
    sale_by_fund = {item.fund.scheme_name: max(0.0, item.position.current_value - values[item.fund.scheme_name]) for item in verified}
    sale_tax = estimate_tax(parsed, income_tax_slab_pct, sell_by_fund=sale_by_fund)
    tax_by_fund: dict[str, float | None] = {}
    load_by_fund: dict[str, float | None] = {}
    for item in verified:
        rows = [row for row in sale_tax.items if row.scheme_name == item.fund.scheme_name]
        tax_by_fund[item.fund.scheme_name] = None if any(row.tax_rupees is None for row in rows) else round(sum(row.tax_rupees or 0.0 for row in rows), 2)
        load_by_fund[item.fund.scheme_name] = None if any(row.exit_load_rupees is None for row in rows) else round(sum(row.exit_load_rupees or 0.0 for row in rows), 2)

    targets: list[FundTarget] = []
    redirect_from, redirect_to = [], []
    sale_total = 0.0
    monthly_redirect = 0.0
    for resolved in parsed.resolved:
        position = resolved.position
        name = resolved.fund.scheme_name if resolved.fund else position.scheme_name
        current = position.current_value
        target = values.get(name, current)
        delta = target - current
        sale = max(0.0, -delta)
        sale_total += sale
        if delta < -1.0 and target <= 0.01:
            action = "EXIT"
        elif delta < -1.0:
            action = "TRIM"
        elif delta > 1.0:
            action = "ADD"
        else:
            action = "HOLD"
        if delta < -1.0 and position.monthly_sip > 0:
            sip_action = "REDIRECT_SIP"
            redirect_from.append(name)
            monthly_redirect += position.monthly_sip
        elif target <= 0.01 and position.monthly_sip > 0:
            sip_action = "STOP"
        elif position.monthly_sip > 0:
            sip_action = "CONTINUE"
        else:
            sip_action = "STOP"
        if delta > 1.0:
            redirect_to.append(name)
        targets.append(FundTarget(
            scheme_name=name,
            current_weight_pct=round(current / all_value * 100.0, 4),
            target_weight_pct=round(target / all_value * 100.0, 4),
            current_value_rupees=round(current, 2), target_value_rupees=round(target, 2),
            transaction_rupees=round(delta, 2), action=action, sip_action=sip_action,
            is_verified=resolved.fund is not None,
            estimated_tax_rupees=tax_by_fund.get(name, None) if resolved.fund is not None else None,
            estimated_exit_load_rupees=load_by_fund.get(name, None) if resolved.fund is not None else None,
        ))
    target_sum = sum(item.target_weight_pct for item in targets)
    months = math.ceil(sale_total / monthly_redirect) if monthly_redirect > 0 and sale_total > 0 and redirect_to else (0 if sale_total <= 1 else None)
    glide = GlidePathComparison(
        immediate_tax_rupees=sale_tax.estimated_tax_rupees,
        immediate_exit_load_rupees=sale_tax.estimated_exit_load_rupees,
        estimated_months_to_target=months,
        annual_ltcg_exemption_used_rupees=sale_tax.annual_ltcg_exemption_used_rupees,
        eligible_ltcg_gain_in_sales_rupees=sale_tax.eligible_equity_ltcg_gains_rupees,
        redirect_from_schemes=redirect_from, redirect_to_schemes=redirect_to,
        explanation="Immediate-sale tax and exit load use known lots and the shared ₹1,25,000 equity LTCG exemption. SIP redirect assumes no interim return, price movement, tax realization or exit load; months are a simple sale-value ÷ redirected SIP estimate, not a forecast.",
    )
    if sale_tax.unknown_lot_count:
        warnings.append(f"Tax is unknown for {sale_tax.unknown_lot_count} planned-sale lot(s) because dates/costs or a supported classification are missing.")
    total_after = sum(item.target_value_rupees for item in targets)
    return RebalancePlan(
        targets=targets, before_sectors=before.sectors, after_sectors=after.sectors,
        before_top_stocks=before.stocks[:10], after_top_stocks=after.stocks[:10],
        total_before_rupees=round(all_value, 2), total_after_rupees=round(total_after, 2),
        target_weight_total_pct=round(target_sum, 4), estimated_tax_rupees=sale_tax.estimated_tax_rupees,
        estimated_exit_load_rupees=sale_tax.estimated_exit_load_rupees, warnings=warnings,
        glide_path=glide,
    )
