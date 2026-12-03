"""Gradio interface for Hugging Face Spaces: runs the same LangGraph audit as app.py."""
from __future__ import annotations

import html
from pathlib import Path
import tempfile

import gradio as gr
import pandas as pd
import plotly.express as px

try:
    import spaces

    _GPU = spaces.GPU
except ImportError:
    _GPU = lambda fn: fn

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
NAVY, MINT = "#101b33", "#7bc8a4"


def _empty_fig(message: str):
    fig = px.scatter()
    fig.add_annotation(text=message, showarrow=False, font=dict(size=14))
    fig.update_layout(xaxis_visible=False, yaxis_visible=False, height=300)
    return fig


@_GPU
def run_gradio_audit(
    uploaded_file,
    sample_label: str,
    profile_name: str,
    slab: float,
    key_override: str,
):
    """Execute the deterministic portfolio audit and format outputs for Gradio tabs."""
    override = (key_override or "").strip() or None
    try:
        if uploaded_file is not None:
            file_path = Path(uploaded_file)
            raw_text = file_path.read_text(encoding="utf-8-sig")
            filename = file_path.name
            source_label = file_path.name
        else:
            path = SAMPLES[sample_label]
            raw_text = path.read_text(encoding="utf-8-sig")
            filename = path.name
            source_label = sample_label
        result = run_audit(raw_text, filename, profile_name, float(slab), override)
    except (PortfolioParseError, ValueError) as exc:
        msg = f"**Input could not be analyzed safely:** {exc}"
        return (
            msg,
            _empty_fig("No data"),
            pd.DataFrame(),
            _empty_fig("No data"),
            pd.DataFrame(),
            "",
            pd.DataFrame(),
            _empty_fig("No data"),
            pd.DataFrame(),
            None,
            [],
        )
    except Exception as exc:
        msg = f"**The audit stopped safely:** `{type(exc).__name__}: {exc}`"
        return (
            msg,
            _empty_fig("No data"),
            pd.DataFrame(),
            _empty_fig("No data"),
            pd.DataFrame(),
            "",
            pd.DataFrame(),
            _empty_fig("No data"),
            pd.DataFrame(),
            None,
            [],
        )

    total_value = sum(p.current_value for p in result.parsed.portfolio.positions)
    sip = sum(p.monthly_sip for p in result.parsed.portfolio.positions)
    div_score = f"{result.overlap.diversification_score:.0f}/100" if result.overlap else "—"
    mode_label = (
        "halted safely"
        if result.halted
        else ("offline advisor" if result.offline_mode else f"{result.advisor.mode} prose")
    )

    lines = [
        f"**Source:** {source_label} · **As of:** {result.parsed.portfolio.as_of_date.isoformat()} · **Mode:** {mode_label}",
        "",
        f"| Total portfolio | Verified slice | Monthly SIP | Diversification |",
        f"|---|---|---|---|",
        f"| ₹{total_value:,.0f} | {result.parsed.verified_coverage_pct:.1f}% | ₹{sip:,.0f} | {div_score} |",
        "",
    ]
    if result.halted:
        lines.append(f"> **Safely halted:** {result.halt_reason or 'Coverage below 50% gate.'}")
        lines.append("")
    lines.extend([
        f"### {result.advisor.summary}",
        result.advisor.explanation,
        "",
        "**Next steps:**",
        *[f"- {step}" for step in result.advisor.next_steps],
    ])
    if result.overlap:
        lines.append("")
        lines.append("**Red flags:**")
        if not result.overlap.breaches:
            lines.append("- No configured threshold breaches in the verified slice.")
        else:
            for breach in result.overlap.breaches:
                lines.append(
                    f"- **{breach.kind.replace('_', ' ').title()} · {breach.subject}:** "
                    f"{breach.actual_pct:.2f}% vs {breach.threshold_pct:.2f}% guardrail ({breach.severity})"
                )
    if result.parsed.warnings:
        lines.append("")
        lines.append("**Coverage notes:**")
        for w in result.parsed.warnings:
            lines.append(f"- {w}")
    health_md = "\n".join(lines)

    # Fund-pair overlap heatmap
    if result.overlap and result.overlap.matrix_funds:
        heatmap_fig = px.imshow(
            result.overlap.matrix_pct,
            x=result.overlap.matrix_funds,
            y=result.overlap.matrix_funds,
            color_continuous_scale=[[0, "#f3efe6"], [0.5, MINT], [1, "#bf674b"]],
            zmin=0,
            zmax=100,
            labels={"color": "Overlap %"},
            aspect="auto",
        )
        heatmap_fig.update_layout(height=420, margin=dict(l=10, r=10, t=20, b=10), xaxis_tickangle=-35)
    else:
        heatmap_fig = _empty_fig("No verified fund pairs to compare.")

    # Overlapping stocks
    if result.overlap and result.overlap.top_overlapping_stocks:
        overlap_df = pd.DataFrame([
            {
                "Stock": x.ticker,
                "Sector": x.sector,
                "Combined weight": f"{x.weight_pct:.2f}%",
                "Exposure": f"₹{x.rupee_exposure:,.0f}",
                "Funds": ", ".join(x.contributing_funds),
            }
            for x in result.overlap.top_overlapping_stocks
        ])
        overlap_bar = px.bar(
            pd.DataFrame([
                {"Stock": x.ticker, "Combined weight (%)": x.weight_pct, "Exposure (₹)": x.rupee_exposure}
                for x in result.overlap.top_overlapping_stocks
            ]),
            x="Stock",
            y="Combined weight (%)",
            hover_data={"Exposure (₹)": ":,.0f"},
        )
        overlap_bar.update_traces(marker_color=MINT)
        overlap_bar.update_layout(height=380, margin=dict(l=5, r=5, t=20, b=5))
    else:
        overlap_df = pd.DataFrame()
        overlap_bar = _empty_fig("No overlapping stocks in verified slice.")

    # Rebalance & tax
    if result.plan:
        plan_df = pd.DataFrame([
            {
                "Scheme": t.scheme_name,
                "Current wt.": f"{t.current_weight_pct:.2f}%",
                "Target wt.": f"{t.target_weight_pct:.2f}%",
                "Buy / sell": f"₹{t.transaction_rupees:+,.0f}",
                "Action": t.action,
                "SIP": t.sip_action,
                "Tax on sale": "Unknown" if t.estimated_tax_rupees is None else f"₹{t.estimated_tax_rupees:,.0f}",
                "Exit load": "Unknown" if t.estimated_exit_load_rupees is None else f"₹{t.estimated_exit_load_rupees:,.0f}",
                "Holdings": "Verified" if t.is_verified else "Unverified · held",
            }
            for t in result.plan.targets
        ])
        g = result.plan.glide_path
        glide_lines = [
            f"Targets sum to **{result.plan.target_weight_total_pct:.2f}%** · before **₹{result.plan.total_before_rupees:,.0f}** · after **₹{result.plan.total_after_rupees:,.0f}**.",
            "",
            f"- **Immediate sale tax:** {'Unknown' if g.immediate_tax_rupees is None else f'₹{g.immediate_tax_rupees:,.0f}'}",
            f"- **Immediate exit load:** {'Unknown' if g.immediate_exit_load_rupees is None else f'₹{g.immediate_exit_load_rupees:,.0f}'}",
            f"- **SIP-only time estimate:** {f'{g.estimated_months_to_target} mo' if g.estimated_months_to_target is not None else 'Unavailable'}",
            f"- **SIP redirect:** {', '.join(g.redirect_from_schemes) or 'none'} → {', '.join(g.redirect_to_schemes) or 'none'}",
            f"- **Known eligible LTCG gain:** ₹{g.eligible_ltcg_gain_in_sales_rupees:,.0f}; shared exemption used: ₹{g.annual_ltcg_exemption_used_rupees:,.0f} of ₹1,25,000",
            "",
            g.explanation,
        ]
        glide_md = "\n".join(glide_lines)

        before_map = {r.ticker: r for r in result.plan.before_top_stocks}
        after_map = {r.ticker: r for r in result.plan.after_top_stocks}
        tickers = sorted(
            set(before_map) | set(after_map),
            key=lambda tk: -max(
                before_map[tk].weight_pct if tk in before_map else 0,
                after_map[tk].weight_pct if tk in after_map else 0,
            ),
        )
        stock_shift_df = pd.DataFrame([
            {
                "Stock": tk,
                "Before (%)": before_map[tk].weight_pct if tk in before_map else 0.0,
                "After (%)": after_map[tk].weight_pct if tk in after_map else 0.0,
                "Before (₹)": before_map[tk].rupee_exposure if tk in before_map else 0.0,
                "After (₹)": after_map[tk].rupee_exposure if tk in after_map else 0.0,
            }
            for tk in tickers
        ])

        before_sec = {x.sector: x.weight_pct for x in result.plan.before_sectors}
        after_sec = {x.sector: x.weight_pct for x in result.plan.after_sectors}
        sector_names = sorted(set(before_sec) | set(after_sec))
        compare = pd.DataFrame([
            {"Sector": name, "Before (%)": before_sec.get(name, 0.0), "After (%)": after_sec.get(name, 0.0)}
            for name in sector_names
        ])
        sector_fig = px.bar(compare, x="Sector", y=["Before (%)", "After (%)"], barmode="group", color_discrete_sequence=[NAVY, MINT])
        sector_fig.update_layout(height=400, margin=dict(l=5, r=5, t=20, b=5), legend_title_text="")
        sector_df = compare.assign(**{"Change (pp)": (compare["After (%)"] - compare["Before (%)"]).round(4)})

        safe_advisor = html.escape(result.advisor.explanation)
        table_html = sector_df.to_html(index=False, escape=True, table_id="sector-exposure", border=0)
        chart_html = sector_fig.to_html(full_html=False, include_plotlyjs=True)
        report_html = (
            f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Portfolio overlap audit</title>"
            f"<style>body{{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 20px;color:#1b2940;background:#f5f2eb}}"
            f"h1{{color:#101b33}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #9aa7b5;padding:.5rem;text-align:left}}"
            f".note{{padding:14px;background:#fff8e8;border-left:4px solid #d5a64a}}</style></head>"
            f"<body><main><h1>Portfolio overlap audit</h1><p>As of {result.parsed.portfolio.as_of_date.isoformat()} · illustrative holdings</p>"
            f"<p class='note'>{safe_advisor}</p>{chart_html}<h2>Before / after sectors</h2>{table_html}</main></body></html>"
        )
        tmp = Path(tempfile.gettempdir()) / "portfolio_overlap_audit.html"
        tmp.write_text(report_html, encoding="utf-8")
        report_file = str(tmp)
    else:
        plan_df = pd.DataFrame()
        glide_md = "No rebalance plan was produced because verified holdings cover less than 50% of value."
        stock_shift_df = pd.DataFrame()
        sector_fig = _empty_fig("Sector comparison requires a verified rebalance simulation.")
        sector_df = pd.DataFrame()
        report_file = None

    trace_data = [
        {"node": entry.node, "status": entry.status, "summary": entry.summary, "output": entry.output}
        for entry in result.trace
    ]

    return (
        health_md,
        heatmap_fig,
        overlap_df,
        overlap_bar,
        plan_df,
        glide_md,
        stock_shift_df,
        sector_fig,
        sector_df,
        report_file,
        trace_data,
    )


def build_demo() -> gr.Blocks:
    mode, _, _ = provider_mode(None)
    mode_banner = "Offline advisor active · no key required" if mode == "offline" else f"{mode.title()} provider configured · numbers stay local"
    with gr.Blocks(title="MF Portfolio Lab · Overlap, Tax & Rebalance") as demo:
        gr.Markdown(
            "# Indian Mutual-Fund Portfolio Lab\n"
            "Deterministic look-through overlap, post-July-2024 tax estimate, and tax-aware rebalancing. "
            f"*{mode_banner}. All bundled holdings are illustrative.*"
        )
        with gr.Row():
            with gr.Column(scale=1):
                uploaded = gr.File(label="Upload CSV, JSON or CAS-like text", file_types=[".csv", ".json", ".txt", ".cas"])
                sample_dd = gr.Dropdown(
                    choices=list(SAMPLES),
                    value="Overlapping retail CAS (CSV)",
                    label="Or choose a sample portfolio",
                )
                profile_dd = gr.Dropdown(
                    choices=["Conservative", "Moderate", "Aggressive"],
                    value="Moderate",
                    label="Risk profile",
                )
                slab_slider = gr.Slider(0, 50, value=30, step=1, label="Income tax slab (%)")
                key_box = gr.Textbox(
                    label="API key override (optional)",
                    type="password",
                    placeholder="Leave blank for offline deterministic advisor",
                )
                run_btn = gr.Button("Run portfolio audit", variant="primary")
            with gr.Column(scale=2):
                with gr.Tabs():
                    with gr.Tab("01 · Executive health audit"):
                        health_out = gr.Markdown()
                        heatmap_out = gr.Plot(label="Fund-pair overlap")
                    with gr.Tab("02 · Overlapping stocks"):
                        overlap_df_out = gr.Dataframe(label="Top overlapping stocks")
                        overlap_bar_out = gr.Plot(label="Combined stock weights")
                    with gr.Tab("03 · Rebalance & tax"):
                        plan_df_out = gr.Dataframe(label="Fund actions · simulated verified slice")
                        glide_out = gr.Markdown()
                        stock_shift_out = gr.Dataframe(label="Top-10 stock concentration · before / after")
                    with gr.Tab("04 · Sector shift & report"):
                        sector_fig_out = gr.Plot(label="Before vs after sector exposure")
                        sector_df_out = gr.Dataframe(label="Sector comparison")
                        report_file_out = gr.File(label="Download standalone HTML report")
                    with gr.Tab("05 · Agent trace"):
                        trace_out = gr.JSON(label="LangGraph execution trace")

        run_btn.click(
            fn=run_gradio_audit,
            inputs=[uploaded, sample_dd, profile_dd, slab_slider, key_box],
            outputs=[
                health_out,
                heatmap_out,
                overlap_df_out,
                overlap_bar_out,
                plan_df_out,
                glide_out,
                stock_shift_out,
                sector_fig_out,
                sector_df_out,
                report_file_out,
                trace_out,
            ],
        )
        demo.load(
            fn=run_gradio_audit,
            inputs=[uploaded, sample_dd, profile_dd, slab_slider, key_box],
            outputs=[
                health_out,
                heatmap_out,
                overlap_df_out,
                overlap_bar_out,
                plan_df_out,
                glide_out,
                stock_shift_out,
                sector_fig_out,
                sector_df_out,
                report_file_out,
                trace_out,
            ],
        )
    return demo


if __name__ == "__main__":
    build_demo().launch()
