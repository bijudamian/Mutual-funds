"""Streamlit controller: select/parse a portfolio, run the graph, inspect deterministic outputs."""
from __future__ import annotations

import html
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from src.agent import run_audit
from src.llm import provider_mode
from src.parsing import PortfolioParseError

ROOT = Path(__file__).resolve().parent
SAMPLES = {
    "Overlapping retail CAS (CSV)": ROOT / "data/sample_portfolios/overlapping_retail_cas.csv",
    "Aggressive SIP + recent lots (JSON)": ROOT / "data/sample_portfolios/aggressive_sip_cas.json",
    "Messy CAS-like text (TXT)": ROOT / "data/sample_portfolios/messy_cas_text.txt",
    "Unknown funds safe-failure (CSV)": ROOT / "data/sample_portfolios/safe_failure_unknown_funds.csv",
}
NAVY, INK, PAPER, MINT, GOLD = "#101b33", "#1b2940", "#f5f2eb", "#7bc8a4", "#d5a64a"

st.set_page_config(page_title="Portfolio Overlap & Rebalance", page_icon="◈", layout="wide", initial_sidebar_state="expanded")
st.markdown(f"""
<style>
:root {{ --navy:{NAVY}; --ink:{INK}; --paper:{PAPER}; --mint:{MINT}; --gold:{GOLD}; }}
.stApp {{ background:var(--paper); color:var(--ink); }}
:where(button,a,input,textarea,select,[tabindex]):focus-visible {{ outline:3px solid #145c46; outline-offset:2px; }}
@media (prefers-color-scheme: dark) {{
  :root {{ color-scheme:dark; --paper:#111827; --ink:#e7edf4; }}
  .stApp {{ background:var(--paper); color:var(--ink); }}
  .stApp [data-testid="stMetric"] {{ background:#1b2636; border-color:#465568; color:#f8f4ec; }}
  .stApp [data-testid="stMetricValue"] {{ color:#f8f4ec; }}
  :where(button,a,input,textarea,select,[tabindex]):focus-visible {{ outline-color:#f5ca63; }}
}}
@media (forced-colors: active) {{
  .hero, .notice, [data-testid="stMetric"] {{ border:1px solid CanvasText; }}
  :where(button,a,input,textarea,select,[tabindex]):focus-visible {{ outline:2px solid Highlight; }}
}}
[data-testid="stSidebar"] {{ background:var(--navy); color:#f8f4ec; }}
[data-testid="stSidebar"] * {{ color:#f8f4ec; }}
[data-testid="stMetric"] {{ background:#fffdf8; border:1px solid #ded8ca; padding:1rem; border-radius:12px; }}
[data-testid="stMetricValue"] {{ color:var(--navy); }}
.hero {{ background:var(--navy); color:#f8f4ec; padding:1.6rem 1.8rem; border-radius:16px; margin-bottom:1rem; }}
.hero small {{ color:var(--mint); text-transform:uppercase; letter-spacing:.16em; font-weight:700; }}
.hero h1 {{ color:#f8f4ec; margin:.35rem 0 .4rem; letter-spacing:-.035em; }}
.hero p {{ color:#d9dfdf; margin-bottom:0; }}
.notice {{ color:#1b2940; border-left:4px solid var(--gold); background:#fff8e8; padding:.85rem 1rem; border-radius:7px; }}
[data-testid="stTabs"] button[aria-selected="true"] {{ color:var(--navy); border-bottom-color:var(--navy); }}
</style>
<div class="hero"><small>Indian mutual-fund portfolio lab</small><h1>Overlap, tax & rebalance</h1><p>Deterministic look-through analysis. Optional AI explains the computed results; it never calculates portfolio numbers.</p></div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("## Portfolio input")
    uploaded = st.file_uploader("Upload CSV, JSON or CAS-like text", type=["csv", "json", "txt", "cas"])
    sample_label = st.selectbox("Or choose a sample portfolio", list(SAMPLES))
    profile_name = st.selectbox("Risk profile", ["Conservative", "Moderate", "Aggressive"], index=1)
    slab = st.slider("Income tax slab (%)", 0, 50, 30, 1)
    key_override = st.text_input("Gemini API key override (optional)", type="password", help="Used only for a prose explanation. Leave blank for the offline advisor.")
    mode, _, _ = provider_mode(key_override or None)
    if mode == "offline":
        st.info("Offline advisor active · no key required")
    else:
        st.success(f"{mode.title()} provider configured · numbers stay local")
    st.caption("All bundled holdings and sample positions are illustrative. Verify current scheme disclosures before advising.")
    run_clicked = st.button("Run portfolio audit", type="primary", use_container_width=True)

if run_clicked:
    try:
        if uploaded is not None:
            raw_text = uploaded.getvalue().decode("utf-8-sig")
            filename = uploaded.name
        else:
            path = SAMPLES[sample_label]
            raw_text = path.read_text(encoding="utf-8-sig")
            filename = path.name
        with st.spinner("Resolving holdings and computing the audit…"):
            st.session_state["audit_result"] = run_audit(raw_text, filename, profile_name, float(slab), key_override or None)
            st.session_state["audit_source"] = uploaded.name if uploaded else sample_label
    except (PortfolioParseError, ValueError) as exc:
        st.error(f"Input could not be analyzed safely: {exc}")
    except Exception as exc:
        st.error(f"The audit stopped safely: {type(exc).__name__}: {exc}")

result = st.session_state.get("audit_result")
if result is None:
    st.markdown('<div class="notice"><b>Start with a sample</b> to inspect the calculations, or upload a portfolio export. Nothing is sent or saved automatically.</div>', unsafe_allow_html=True)
    st.stop()

st.caption(f"Source: {st.session_state.get('audit_source','selected portfolio')} · As of {result.parsed.portfolio.as_of_date.isoformat()} · Mode: {'halted safely' if result.halted else ('offline advisor' if result.offline_mode else result.advisor.mode + ' prose')}.")
if result.halted:
    st.error(result.halt_reason or "Analysis halted by the holdings-coverage safety gate.")
    st.write("Unverified schemes are shown below; holdings were not invented and no target plan was produced.")

health, overlap_tab, plan_tab, sectors_tab, trace_tab = st.tabs([
    "01 · Executive health audit", "02 · Overlapping stocks", "03 · Rebalance & tax", "04 · Sector shift", "05 · Agent trace",
])

with health:
    verified_value = result.overlap.total_value if result.overlap else 0.0
    total_value = sum(p.current_value for p in result.parsed.portfolio.positions)
    sip = sum(p.monthly_sip for p in result.parsed.portfolio.positions)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total portfolio", f"₹{total_value:,.0f}")
    c2.metric("Verified slice", f"{result.parsed.verified_coverage_pct:.1f}%", help=f"₹{verified_value:,.0f} has locally matched holdings.")
    c3.metric("Monthly SIP", f"₹{sip:,.0f}")
    c4.metric("Diversification", f"{result.overlap.diversification_score:.0f}/100" if result.overlap else "—", help="Deterministic score from HHI, average pair overlap and profile asset-fit.")
    left, right = st.columns([1.05, 1.4])
    with left:
        st.subheader("Advisor readout")
        st.write(result.advisor.summary)
        st.write(result.advisor.explanation)
        for item in result.advisor.next_steps:
            st.markdown(f"- {item}")
        if result.overlap:
            st.subheader("Red flags")
            if not result.overlap.breaches:
                st.success("No configured threshold breaches in the verified slice.")
            else:
                for breach in result.overlap.breaches:
                    st.warning(f"{breach.kind.replace('_',' ').title()} · {breach.subject}: {breach.actual_pct:.2f}% vs {breach.threshold_pct:.2f}% guardrail ({breach.severity}).")
    with right:
        st.subheader("Fund-pair overlap")
        if result.overlap and result.overlap.matrix_funds:
            fig = px.imshow(result.overlap.matrix_pct, x=result.overlap.matrix_funds, y=result.overlap.matrix_funds, color_continuous_scale=[[0,"#f3efe6"],[0.5,"#7bc8a4"],[1,"#bf674b"]], zmin=0, zmax=100, labels={"color":"Overlap %"}, aspect="auto")
            fig.update_layout(height=420, margin=dict(l=10,r=10,t=20,b=10), xaxis_tickangle=-35)
            st.plotly_chart(fig, use_container_width=True)
            st.caption("Pairwise overlap is the sum of minimum common equity-stock weights; diagonal is self-overlap.")
        else:
            st.info("No verified fund pairs to compare.")

with overlap_tab:
    st.subheader("Top overlapping stocks")
    if result.overlap and result.overlap.top_overlapping_stocks:
        table = pd.DataFrame([{"Stock": x.ticker, "Sector": x.sector, "Combined weight": f"{x.weight_pct:.2f}%", "Exposure": f"₹{x.rupee_exposure:,.0f}", "Funds": ", ".join(x.contributing_funds)} for x in result.overlap.top_overlapping_stocks])
        st.dataframe(table, hide_index=True, use_container_width=True)
        fig = px.bar(pd.DataFrame([{"Stock": x.ticker, "Combined weight (%)": x.weight_pct, "Exposure (₹)": x.rupee_exposure} for x in result.overlap.top_overlapping_stocks]), x="Stock", y="Combined weight (%)", hover_data={"Exposure (₹)":":,.0f"})
        fig.update_traces(marker_color=MINT)
        fig.update_layout(height=390, coloraxis_showscale=False, margin=dict(l=5,r=5,t=20,b=5))
        st.plotly_chart(fig, use_container_width=True)
    elif result.overlap:
        st.info("No stock appears in at least two verified funds.")
    else:
        st.info("The holdings-coverage gate halted look-through analysis.")
    if result.parsed.warnings:
        st.markdown("**Coverage notes**")
        for warning in result.parsed.warnings:
            st.warning(warning)

with plan_tab:
    st.subheader("Fund actions · simulated verified slice")
    if result.plan:
        rows = []
        for target in result.plan.targets:
            rows.append({
                "Scheme": target.scheme_name,
                "Current wt.": f"{target.current_weight_pct:.2f}%",
                "Target wt.": f"{target.target_weight_pct:.2f}%",
                "Buy / sell": f"₹{target.transaction_rupees:+,.0f}",
                "Action": target.action,
                "SIP": target.sip_action,
                "Tax on sale": "Unknown" if target.estimated_tax_rupees is None else f"₹{target.estimated_tax_rupees:,.0f}",
                "Exit load": "Unknown" if target.estimated_exit_load_rupees is None else f"₹{target.estimated_exit_load_rupees:,.0f}",
                "Holdings": "Verified" if target.is_verified else "Unverified · held",
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        st.caption(f"Targets sum to {result.plan.target_weight_total_pct:.2f}% · before ₹{result.plan.total_before_rupees:,.0f} · after ₹{result.plan.total_after_rupees:,.0f}. Positive buy/sell values are buys; negative values are sells.")
        if result.plan.warnings:
            for warning in result.plan.warnings:
                st.warning(warning)
        st.subheader("Immediate exit vs SIP redirect")
        g = result.plan.glide_path
        gl1, gl2, gl3 = st.columns(3)
        gl1.metric("Immediate sale tax", "Unknown" if g.immediate_tax_rupees is None else f"₹{g.immediate_tax_rupees:,.0f}")
        gl2.metric("Immediate exit load", "Unknown" if g.immediate_exit_load_rupees is None else f"₹{g.immediate_exit_load_rupees:,.0f}")
        gl3.metric("SIP-only time estimate", f"{g.estimated_months_to_target} mo" if g.estimated_months_to_target is not None else "Unavailable")
        st.write(f"SIP redirect: {', '.join(g.redirect_from_schemes) or 'no over-target SIP source'} → {', '.join(g.redirect_to_schemes) or 'no target fund needing additions'}.")
        st.write(f"Known eligible LTCG gain in proposed sales: ₹{g.eligible_ltcg_gain_in_sales_rupees:,.0f}; shared annual exemption used: ₹{g.annual_ltcg_exemption_used_rupees:,.0f} of ₹1,25,000.")
        st.caption(g.explanation)
        st.subheader("Top-10 stock concentration · before / after")
        before_map = {row.ticker: row for row in result.plan.before_top_stocks}
        after_map = {row.ticker: row for row in result.plan.after_top_stocks}
        tickers = sorted(set(before_map) | set(after_map), key=lambda ticker: -max(before_map.get(ticker).weight_pct if ticker in before_map else 0, after_map.get(ticker).weight_pct if ticker in after_map else 0))
        stock_table = pd.DataFrame([{"Stock": ticker, "Before (%)": before_map[ticker].weight_pct if ticker in before_map else 0.0, "After (%)": after_map[ticker].weight_pct if ticker in after_map else 0.0, "Before exposure (₹)": before_map[ticker].rupee_exposure if ticker in before_map else 0.0, "After exposure (₹)": after_map[ticker].rupee_exposure if ticker in after_map else 0.0} for ticker in tickers])
        st.dataframe(stock_table, hide_index=True, use_container_width=True)
        if result.tax:
            with st.expander("Tax lot assumptions and unknowns"):
                st.write(result.tax.assumptions)
                st.dataframe(pd.DataFrame([item.model_dump() for item in result.tax.items]), hide_index=True, use_container_width=True)
        if result.halted:
            st.error("No rebalancing action was generated.")
    else:
        st.info("No rebalance plan was produced because verified holdings cover less than 50% of value.")

with sectors_tab:
    st.subheader("Before vs after sector exposure")
    if result.plan:
        before = {x.sector: x.weight_pct for x in result.plan.before_sectors}
        after = {x.sector: x.weight_pct for x in result.plan.after_sectors}
        sector_names = sorted(set(before) | set(after))
        compare = pd.DataFrame([{"Sector": name, "Before (%)": before.get(name, 0.0), "After (%)": after.get(name, 0.0)} for name in sector_names])
        fig = px.bar(compare, x="Sector", y=["Before (%)", "After (%)"], barmode="group", color_discrete_sequence=[NAVY, MINT])
        fig.update_layout(height=420, margin=dict(l=5,r=5,t=20,b=5), legend_title_text="")
        st.plotly_chart(fig, use_container_width=True)
        table = compare.assign(**{"Change (pp)": (compare["After (%)"] - compare["Before (%)"]).round(4)})
        st.dataframe(table, hide_index=True, use_container_width=True)
        safe_advisor = html.escape(result.advisor.explanation)
        table_html = table.to_html(index=False, escape=True, table_id="sector-exposure", border=0)
        table_html = table_html.replace("<thead>", "<caption>Sector weights before and after the simulated rebalancing</caption><thead>")
        table_html = table_html.replace("<th>", '<th scope="col">')
        table_html = f'<div role="region" aria-label="Sector exposure table" tabindex="0" style="max-width:100%;overflow-x:auto">{table_html}</div>'
        chart_html = fig.to_html(full_html=False, include_plotlyjs=True)
        report_html = f"""<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Portfolio overlap audit</title><style>body{{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 20px;color:#1b2940;background:#f5f2eb}}h1{{color:#101b33}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #9aa7b5;padding:.5rem;text-align:left}}.note{{padding:14px;background:#fff8e8;border-left:4px solid #d5a64a}}:focus-visible{{outline:3px solid #145c46;outline-offset:2px}}@media(prefers-color-scheme:dark){{body{{color:#e7edf4;background:#111827}}h1{{color:#f8f4ec}}th,td{{border-color:#627286}}.note{{color:#1b2940}}}}</style></head><body><main><h1>Portfolio overlap audit</h1><p>As of {result.parsed.portfolio.as_of_date.isoformat()} · illustrative holdings · not a trade instruction</p><p class='note'>{safe_advisor}</p><figure><figcaption>Sector exposure before and after the deterministic simulation</figcaption>{chart_html}</figure><h2>Before / after sectors</h2>{table_html}</main></body></html>"""
        st.download_button("Download standalone HTML report", report_html.encode("utf-8"), file_name="portfolio_overlap_audit.html", mime="text/html")
        st.caption("The report is generated in memory and downloads only when selected.")
    else:
        st.info("Sector comparison requires a verified rebalance simulation.")

with trace_tab:
    st.subheader("Agent execution trace")
    for entry in result.trace:
        with st.expander(f"{entry.node} · {entry.status}", expanded=entry.status in {"halt", "fallback"}):
            st.write(entry.summary)
            if entry.output:
                st.json(entry.output)
    if result.plan:
        st.markdown("**Validation checks**")
        for message in result.plan.verification_messages:
            st.error(message)
        if result.plan.verification_passed:
            st.success("Allowlist, unverified-hold and total-weight checks passed.")
        else:
            st.warning("Plan verification has unresolved findings.")
    if result.halt_reason:
        st.error(result.halt_reason)

st.markdown("---")
st.caption("Illustrative educational prototype for IFA workflow exploration. Confirm live facts, tax rules and client suitability with authoritative records before any advice or transaction.")
