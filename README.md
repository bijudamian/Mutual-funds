---
title: MF Overlap and Rebalance Agent
emoji: ":bar_chart:"
colorFrom: green
colorTo: blue
sdk: docker
app_port: 8501
pinned: false
---

# Mutual Fund Portfolio Overlap & Tax-Aware Rebalancing Agent

An offline-first Python 3.12 demo for Indian IFAs. It parses CSV, JSON or CAS-like text, resolves scheme names against a bundled catalogue, audits verified holdings overlap, estimates supported lot-level tax and exit load, and simulates target weights. LangGraph coordinates the flow. Optional Gemini/OpenAI-compatible calls can explain computed findings; they never calculate portfolio weights, taxes or rupees.

> **Illustrative data only.** The 25 catalogue records contain synthetic 18-position holding sets, expense ratios and exit-load metadata. Scheme names are examples; `amfi_code` is deliberately `null` because no numeric scheme identifier was verified for this bundle. Sample values are not client data. Do not use the catalogue or output to advise or trade on real portfolios.

## Run locally

```powershell
cd R:\AI-HUB\Projects\mf-portfolio-rebalancer-agent
& 'C:\Users\Biju Damian\AppData\Local\Programs\Python\Python312\python.exe' -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pytest
python scripts\audit_samples.py
python -m streamlit run app.py
```

Open the local Streamlit URL printed in the terminal. No account, API key, network access or portfolio persistence is required for the sample flows. To use the optional prose adapter, copy `.env.example` to `.env` and set one key. The first key found wins: `OPENCODE_API_KEY` (OpenCode Zen, model `big-pickle`), `NUMES_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`. For any other OpenAI-compatible endpoint, set `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` together; this is how Big Pickle is enabled when an OpenCode Zen key is available. If no provider is configured or a call fails, the validated deterministic advisor runs and the trace records offline/fallback mode. Keep keys out of source, screenshots and shared folders.

Docker/Hugging Face Space: `docker build -t mf-rebalance . && docker run -p 8501:8501 mf-rebalance`. The Space serves on port 8501 and needs no key for the offline path; set a provider key as a Space secret for prose explanations.

## Inputs

CSV columns: `scheme_name,current_value`; optional `monthly_sip,purchase_date,purchase_cost,target_weight_pct,as_of_date`. JSON accepts `{"as_of_date":"YYYY-MM-DD","positions":[...]}` with optional `lots` for separate purchase tranches. Text accepts labelled rows such as `Scheme: ... | Current Value: ₹... | Purchase Date: YYYY-MM-DD | Cost: ₹...`. Negative/non-finite values and explicit target weights outside 100% ±0.5 are rejected.

Bundled cases:

- `overlapping_retail_cas.csv`: five overlapping equity funds, ₹18 lakh total, with SIPs.
- `aggressive_sip_cas.json`: mid/small-cap positions with recent and older tax lots.
- `messy_cas_text.txt`: labelled, CAS-like free text, including an older debt lot whose tax class is intentionally unknown.
- `safe_failure_unknown_funds.csv`: two unknown schemes account for 90% of value; verified coverage is below 50%, so the graph halts before overlap, tax or rebalance nodes.

## Architecture

```mermaid
flowchart LR
  A[CSV JSON or CAS text] --> B[Parse and fuzzy resolve]
  B -->|coverage below 50%| C[Safe failure]
  B -->|coverage at least 50%| D[Deterministic overlap audit]
  D --> E[Tax and exit-load engine]
  E --> F[Deterministic target plan]
  F --> G{Allowlist and 100% checks}
  G -->|one feedback retry| F
  G -->|pass| H[Optional prose explanation]
  G -->|retry fails| I[Hold-only template]
  H --> J[Streamlit audit and HTML report]
  I --> J
  C --> J
```

The UI and tests call `src.agent.run_audit()`. Public boundaries use Pydantic v2 models in `src/schemas.py`. Local inputs resolve at RapidFuzz score ≥75. The graph audits only matched schemes; at 50–99% verified coverage, it displays the unresolved names, analyzes the matched slice and holds unknown schemes at their current value. Below 50%, no rebalancing is emitted.

## Deterministic formulas

For the verified slice, let `V_f` be a fund's current value, `V_v` total verified value and `w_fs` a catalogue weight for security `s` in fund `f`:

- Effective security exposure: `W_s = Σ_f (V_f / V_v × w_fs)`. Rupee exposure is `W_s × V_v`. The overlap list includes equity securities present in at least two verified funds and ranks them by `W_s`.
- Pairwise overlap: `O(A,B) = Σ_{s∈A∩B} min(w_As,w_Bs)`. It is symmetric and displayed as a percent. The heatmap diagonal is 100% self-overlap.
- Sector exposure: sum of fund-value-weighted local holdings weights by sector.
- HHI: `Σ_s q_s²`, where `q_s` is each equity security's share of the verified equity sleeve. Diversification score: `50×(1−HHI) + 25×(1−average_pairwise_overlap) + 25×asset_fit`, clamped to 0–100. `asset_fit` is 1 inside the profile's equity band and otherwise falls by 1 point per percentage point outside it.
- Breach limits: Conservative 6% stock / 25% sector; Moderate 8% / 30%; Aggressive 10% / 35%. Equity/debt target bands are in `data/risk_profiles.json`.
- Rebalance: if both verified equity and debt funds are present, first move toward the profile's equity target and preserve within-sleeve proportions. Then deterministically move value only between existing verified equity funds when a recipient has a lower exposure to the largest stock/sector breach. No fund is added from outside the current portfolio. If no suitable alternative exists, the residual breach is reported. Before/after holdings are recomputed from the resulting values; target weights and rupee changes are checked.

## Tax model and limits

The demo applies the approved assignment assumptions: equity-oriented funds are those with `equity_pct >= 65`; equity lots held for less than 12 calendar months use 20% STCG, while lots held at least 12 months use 12.5% LTCG after one shared annual ₹1,25,000 exemption. The exemption is allocated to the longest-held known eligible lots first. Debt lots acquired on/after 1 April 2023 use the selected slab (30% default). Debt lots acquired before that date are **unknown** in this demo rather than assigned a potentially wrong historical rate. Exit load is calculated separately from synthetic local metadata (1% under each scheme's configured 365-day threshold). Unknown date/cost means unknown tax; missing data never becomes a zero-tax estimate.

These are simplified assignment rules, not a tax opinion. The engine does not model cess, surcharge, grandfathering, losses, holding-period edge cases outside the configured classes, scheme-specific tax events, trust/entity tax status or the investor's full annual gains. Verify applicable Finance Act/Income Tax rules and the investor's records before using any output. No transaction execution is implemented.

**Current-law limit (checked 2 Dec 2026):** the Income-tax Act, 2025 took effect on 1 Apr 2026 ([official amended Act](https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf)). This assignment prototype intentionally implements the specified post-July-2024 assumptions rather than a verified mapping to the 2025 Act and Finance Act 2026. It is not a current-law tax calculator; a tax professional must validate the applicable provisions before any client use.

## Optional NAV lookup

`src.data_access.fetch_latest_nav(amfi_code, timeout_seconds=3)` can query `mfapi.in` for a caller-supplied numeric code. The timeout is capped at three seconds; any timeout, network error, invalid response or non-numeric code returns a typed unavailable result. The bundled records have no verified numeric AMFI codes and the UI does not call this function. Current values always come from the supplied portfolio input.

## Checks

```powershell
python -m pytest
python scripts\audit_samples.py
```

The first command covers overlap math, tax rates/exemption/exit load, unsafe inputs and end-to-end samples. The second asserts all four sample outcomes and prints a compact JSON audit summary. `streamlit run` is local only; this repository does not deploy to any public host.
