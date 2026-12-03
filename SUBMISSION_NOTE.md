# Submission note - Ziro.digital FDE assignment

Draft for the portal. Fact-checked against `pytest` and `scripts/audit_samples.py`; edit the live link after deploy.

**Live demo:** [add Hugging Face Space URL after deploy]

**How it works**

I built a hybrid deterministic + agentic system for Indian IFAs. A CAS export (CSV, JSON or text) is parsed and scheme names are fuzzy-matched with RapidFuzz against a bundled illustrative Indian MF catalogue. A pure Python/Pandas engine computes effective underlying stock weights, pairwise fund overlap as the sum of minimum weights, sector concentration against risk-profile guardrails, HHI and a 0-100 diversification score, and post-July-2024 Indian capital gains estimates (20% STCG, 12.5% LTCG above the shared 1,25,000 exemption, debt at the chosen slab, plus exit loads). A LangGraph agent orchestrates those tools, treats missing or unverified data as a first-class outcome, and grounds its rebalancing explanation in computed JSON only. An optional OpenAI-compatible model writes prose; all arithmetic stays local. A verification node checks the fund allowlist, that targets sum to 100% within 0.5%, and that value is conserved; it retries once with feedback, then falls back to a deterministic hold template. The Streamlit UI shows the audit, overlap heatmap, tax table, before/after sector chart, agent trace and a downloadable HTML report.

**How I tested it**

`pytest`: 18 tests covering exact stock weights, symmetric pairwise overlap, HHI and thresholds, STCG/LTCG exemption boundaries, debt slab, exit load, malformed inputs, provider selection, and end-to-end runs. `scripts/audit_samples.py` asserts the expected outcome for all four sample portfolios: three analyze and verify, one halts at 10% verified coverage. The UI was run headlessly and the agent was exercised in both offline and provider modes. All bundled holdings and sample values are labelled illustrative. The tax figures implement the assignment assumptions, not certified current law.

**Case where it fails safely**

The `safe_failure_unknown_funds.csv` fixture contains two unlisted schemes holding 90% of portfolio value. RapidFuzz returns no match above 75%, so the schemes are marked `UNVERIFIED_HOLDINGS`. Verified coverage is 10%, below the 50% gate: the graph routes to `safe_failure`, halts before overlap, tax and rebalance nodes, lists the unresolved scheme names, and reports coverage. No holdings are invented, no capital is silently dropped, and no exit recommendations are emitted. For coverage between 50% and 99%, the audit runs only on the verified slice with a disclaimer, and unverified funds are held unchanged. Missing purchase dates or cost basis mark tax as unknown rather than assigning zero tax.
