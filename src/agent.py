"""LangGraph orchestration for the deterministic parser → audit → tax → plan flow."""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph

from src.data_access import load_funds, load_profiles
from src.engine.overlap import analyze_overlap
from src.engine.rebalance import build_plan
from src.engine.tax import estimate_tax
from src.llm import explain_with_provider, offline_advisor
from src.parsing import parse_portfolio
from src.schemas import AuditResult, OverlapAnalysis, ParsedPortfolio, RebalancePlan, RiskProfile, TaxAnalysis, TraceEntry


class AgentState(TypedDict, total=False):
    text: str
    filename: str
    risk_profile: RiskProfile
    income_tax_slab_pct: float
    api_key_override: str | None
    parsed: ParsedPortfolio
    overlap: OverlapAnalysis
    tax: TaxAnalysis
    plan: RebalancePlan
    trace: list[TraceEntry]
    halted: bool
    halt_reason: str | None
    retry_count: int
    verification_feedback: str
    result: AuditResult


def _append(state: AgentState, entry: TraceEntry) -> list[TraceEntry]:
    return [*state.get("trace", []), entry]


def _parse_node(state: AgentState) -> dict:
    parsed = parse_portfolio(state["text"], state["filename"], load_funds())
    entry = TraceEntry(node="parse_and_resolve", status="ok" if parsed.verified_coverage_pct >= 50 else "warning", summary=f"Resolved {sum(r.fund is not None for r in parsed.resolved)} of {len(parsed.resolved)} positions; verified coverage {parsed.verified_coverage_pct:.1f}%.", output={"coverage_pct": round(parsed.verified_coverage_pct, 2), "resolved_count": sum(r.fund is not None for r in parsed.resolved), "unverified_names": [r.position.scheme_name for r in parsed.resolved if r.fund is None]})
    return {"parsed": parsed, "trace": _append(state, entry)}


def _coverage_route(state: AgentState) -> str:
    return "safe_failure" if state["parsed"].verified_coverage_pct < 50.0 else "analyze_portfolio"


def _safe_failure_node(state: AgentState) -> dict:
    parsed = state["parsed"]
    names = [r.position.scheme_name for r in parsed.resolved if r.fund is None]
    reason = f"Verified holdings cover only {parsed.verified_coverage_pct:.1f}% of portfolio value, below the 50% rebalancing gate. Unverified positions: {', '.join(names)}. No rebalancing recommendation was generated."
    advisor = offline_advisor(None, None, None, halted=True, reason=reason)
    trace = _append(state, TraceEntry(node="safe_failure", status="halt", summary=reason, output={"coverage_pct": round(parsed.verified_coverage_pct, 2), "unverified_names": names, "rebalance_recommendation": False}))
    result = AuditResult(parsed=parsed, advisor=advisor, trace=trace, halted=True, halt_reason=reason, offline_mode=True)
    return {"halted": True, "halt_reason": reason, "trace": trace, "result": result}


def _analyze_node(state: AgentState) -> dict:
    parsed, profile = state["parsed"], state["risk_profile"]
    overlap = analyze_overlap(parsed, profile)
    entry = TraceEntry(node="analyze_portfolio", status="ok", summary=f"Computed {len(overlap.stocks)} equity stock exposures, {len(overlap.pairwise)} fund pairs, HHI {overlap.hhi:.4f}.", output={"total_value_rupees": overlap.total_value, "breaches": [b.model_dump(mode="json") for b in overlap.breaches], "diversification_score": overlap.diversification_score})
    return {"overlap": overlap, "trace": _append(state, entry)}


def _tax_node(state: AgentState) -> dict:
    tax = estimate_tax(state["parsed"], state.get("income_tax_slab_pct", 30.0))
    entry = TraceEntry(node="tax_impact_analysis", status="warning" if tax.unknown_lot_count else "ok", summary=f"Tax known for {len(tax.items) - tax.unknown_lot_count} lot(s); {tax.unknown_lot_count} lot(s) remain unknown.", output={"known_tax_rupees": tax.known_tax_rupees, "estimated_tax_rupees": tax.estimated_tax_rupees, "estimated_exit_load_rupees": tax.estimated_exit_load_rupees, "unknown_lots": tax.unknown_lot_count, "ltcg_exemption_used_rupees": tax.annual_ltcg_exemption_used_rupees})
    return {"tax": tax, "trace": _append(state, entry)}


def _plan_node(state: AgentState) -> dict:
    feedback = state.get("verification_feedback") if state.get("retry_count", 0) else None
    plan = build_plan(state["parsed"], state["overlap"], state["risk_profile"], state.get("income_tax_slab_pct", 30.0), correction_hint=feedback)
    mode = "warning" if plan.warnings else "ok"
    summary = "Built a deterministic fund-level target and simulated the verified slice."
    if feedback:
        summary = "Retried once using verification feedback; emitted a conservative hold plan for deterministic re-check."
    entry = TraceEntry(node="generate_rebalance_plan", status=mode, summary=summary, output={"target_weight_total_pct": plan.target_weight_total_pct, "fund_actions": len(plan.targets), "estimated_tax_rupees": plan.estimated_tax_rupees, "estimated_exit_load_rupees": plan.estimated_exit_load_rupees, "feedback": feedback})
    return {"plan": plan, "trace": _append(state, entry)}


def _verify_node(state: AgentState) -> dict:
    plan = state["plan"]
    allowlist = {row.fund.scheme_name for row in state["parsed"].resolved if row.fund is not None}
    messages: list[str] = []
    for target in plan.targets:
        if target.is_verified and target.scheme_name not in allowlist:
            messages.append(f"Verified target {target.scheme_name} is not in the holdings allowlist.")
        if not target.is_verified and (abs(target.transaction_rupees) > 0.01 or abs(target.target_value_rupees - target.current_value_rupees) > 0.01):
            messages.append(f"Unverified fund {target.scheme_name} must remain unchanged.")
    if abs(plan.target_weight_total_pct - 100.0) > 0.5:
        messages.append(f"Target weights total {plan.target_weight_total_pct:.3f}%, outside 100% ±0.5%.")
    if abs(plan.total_after_rupees - plan.total_before_rupees) > 0.02:
        messages.append("Simulated target values do not preserve the verified portfolio total.")
    passed = not messages
    checked = plan.model_copy(update={"verification_passed": passed, "verification_messages": messages})
    status = "ok" if passed else "warning"
    entry = TraceEntry(node="verify_and_simulate", status=status, summary="Plan passed allowlist, unverified-fund hold and 100% weight checks." if passed else "; ".join(messages), output={"passed": passed, "messages": messages, "target_weight_total_pct": checked.target_weight_total_pct, "total_before_rupees": checked.total_before_rupees, "total_after_rupees": checked.total_after_rupees})
    trace = _append(state, entry)
    if passed:
        advisor = explain_with_provider(state["overlap"], state["tax"], checked, api_key_override=state.get("api_key_override"))
        if advisor.mode == "offline" and state.get("api_key_override"):
            trace = _append({**state, "trace": trace}, TraceEntry(node="advisor_explanation", status="fallback", summary="Optional provider unavailable; deterministic offline explanation used.", output={"mode": advisor.mode}))
        else:
            trace = _append({**state, "trace": trace}, TraceEntry(node="advisor_explanation", status="ok", summary=f"Explanation mode: {advisor.mode}; no model-generated arithmetic.", output={"mode": advisor.mode}))
        result = AuditResult(parsed=state["parsed"], overlap=state["overlap"], tax=state["tax"], plan=checked, advisor=advisor, trace=trace, halted=False, offline_mode=advisor.mode == "offline")
        return {"plan": checked, "trace": trace, "result": result}
    retry_count = state.get("retry_count", 0)
    if retry_count == 0:
        return {"plan": checked, "trace": trace, "retry_count": 1, "verification_feedback": "; ".join(messages)}
    return {"plan": checked, "trace": trace, "verification_feedback": "; ".join(messages)}


def _verify_route(state: AgentState) -> str:
    if state["plan"].verification_passed:
        return "done"
    if state.get("retry_count", 0) == 0:
        return "retry"
    return "fallback"


def _fallback_node(state: AgentState) -> dict:
    plan = build_plan(state["parsed"], state["overlap"], state["risk_profile"], state.get("income_tax_slab_pct", 30.0), correction_hint="Verification failed twice; deterministic hold template.")
    allowlist = {row.fund.scheme_name for row in state["parsed"].resolved if row.fund is not None}
    messages = []
    for target in plan.targets:
        if target.is_verified and target.scheme_name not in allowlist:
            messages.append(f"Target outside allowlist: {target.scheme_name}")
        if not target.is_verified and abs(target.transaction_rupees) > 0.01:
            messages.append(f"Unverified target changed: {target.scheme_name}")
    if abs(plan.target_weight_total_pct - 100.0) > 0.5:
        messages.append(f"Fallback weights total {plan.target_weight_total_pct:.3f}%.")
    checked = plan.model_copy(update={"verification_passed": not messages, "verification_messages": messages})
    entry = TraceEntry(node="deterministic_template_fallback", status="fallback", summary="Used a hold-only deterministic template after the single repair retry." + (" Fallback checks still need review." if messages else ""), output={"passed": not messages, "messages": messages})
    trace = _append(state, entry)
    advisor = offline_advisor(state["overlap"], state["tax"], checked)
    result = AuditResult(parsed=state["parsed"], overlap=state["overlap"], tax=state["tax"], plan=checked, advisor=advisor, trace=trace, halted=False, offline_mode=True)
    return {"plan": checked, "trace": trace, "result": result}


def _build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("parse_and_resolve", _parse_node)
    graph.add_node("safe_failure", _safe_failure_node)
    graph.add_node("analyze_portfolio", _analyze_node)
    graph.add_node("tax_impact_analysis", _tax_node)
    graph.add_node("generate_rebalance_plan", _plan_node)
    graph.add_node("verify_and_simulate", _verify_node)
    graph.add_node("deterministic_template_fallback", _fallback_node)
    graph.set_entry_point("parse_and_resolve")
    graph.add_conditional_edges("parse_and_resolve", _coverage_route, {"safe_failure": "safe_failure", "analyze_portfolio": "analyze_portfolio"})
    graph.add_edge("safe_failure", END)
    graph.add_edge("analyze_portfolio", "tax_impact_analysis")
    graph.add_edge("tax_impact_analysis", "generate_rebalance_plan")
    graph.add_edge("generate_rebalance_plan", "verify_and_simulate")
    graph.add_conditional_edges("verify_and_simulate", _verify_route, {"done": END, "retry": "generate_rebalance_plan", "fallback": "deterministic_template_fallback"})
    graph.add_edge("deterministic_template_fallback", END)
    return graph.compile()


def run_audit(
    text: str,
    filename: str,
    risk_profile_name: str = "Moderate",
    income_tax_slab_pct: float = 30.0,
    api_key_override: str | None = None,
) -> AuditResult:
    profiles = load_profiles()
    if risk_profile_name not in profiles:
        raise ValueError(f"Unknown risk profile: {risk_profile_name}")
    state: AgentState = {
        "text": text, "filename": filename, "risk_profile": profiles[risk_profile_name],
        "income_tax_slab_pct": income_tax_slab_pct, "api_key_override": api_key_override,
        "trace": [], "retry_count": 0,
    }
    completed = _build_graph().invoke(state)
    return completed["result"]
