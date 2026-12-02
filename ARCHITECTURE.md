# Architecture

## Modules and interfaces

- `src/schemas.py`: Pydantic v2 validation boundary for user inputs, parsed portfolio, database records, engine outputs, tool outputs, traces and model responses.
- `src/data_access.py`: local JSON reads (`load_funds`, `load_profiles`); no network by default.
- `src/parsing.py`: `parse_portfolio(text, filename, funds) -> ParsedPortfolio`; normalizes CSV, JSON and CAS-like text; resolves names using RapidFuzz.
- `src/engine/overlap.py`: `analyze_overlap(resolved, profile) -> OverlapAnalysis`; all stock, sector, pair and HHI math is deterministic.
- `src/engine/tax.py`: `estimate_tax(positions, funds, ...) -> TaxAnalysis`; uses dated lots and a shared annual equity-LTCG exemption.
- `src/engine/rebalance.py`: `build_plan(...) -> RebalancePlan`; calculates target values, transactions, post-plan concentrations and exact tax/exit-load estimates.
- `src/agent.py`: LangGraph nodes implement parse/resolve → conditional safe failure → analyze → tax → plan → verify/simulate; one retry, then deterministic fallback.
- `src/llm.py`: optional prose-only provider adapter, returns a Pydantic `AdvisorResponse`; offline rules are the default fallback.
- `app.py`: Streamlit controller; invokes the same workflow as tests and renders its validated outputs.

## Flows

1. Uploaded/sample input → parser and resolver → safe-failure halt or verified-slice audit → tax and deterministic rebalance → allowlist/weight verification → UI + downloadable report.
2. Computed validated JSON → optional model explanation → validated text response; provider errors fall back to deterministic prose and do not change any numbers.

## Vendor choice

| Need | Choice | Tier / limit | Fallback |
|---|---|---|---|
| Holdings data | Bundled illustrative JSON | No service or quota | Same bundled file |
| NAV | Optional `mfapi.in` lookup, 3 s timeout | Public API; may be unavailable | Continue with uploaded current values |
| LLM | Gemini OpenAI-compatible endpoint or OpenAI SDK | Existing user key/quota; no plan or billing changes | Deterministic offline advisor |
| UI hosting | None | Local-only demo | Run Streamlit locally |
| Storage | No portfolio persistence | No stored client holdings | Session-only UI state |
