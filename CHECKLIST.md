# Build checklist

Blueprint: `C:/Users/Biju Damian/OpenBot/Shared/Transfers/28a4e042-8871-4244-899a-3c0219f551ec/pasted-text.txt`.
Build order from blueprint section 7; deliverables from section 8. Last updated 2026-12-03.

## Step 1 - data, schemas, config
- [x] `requirements.txt`, `.env.example`, `src/config.py` (constants kept in `src/engine/tax.py` and `src/schemas.py`)
- [x] `src/schemas.py` Pydantic v2 models
- [x] `data/mf_holdings_db.json` 25 illustrative schemes, holdings, sectors, category, expense ratio, exit load
- [x] `data/risk_profiles.json` Conservative / Moderate / Aggressive guardrails
- [x] Four sample portfolios in `data/sample_portfolios/`

## Step 2 - deterministic engine and tests
- [x] Parser: CSV / JSON / CAS-like text, RapidFuzz >=75, safe unresolved funds (`src/parsing.py`)
- [x] Effective stock weight, top 10 overlap, pairwise sum-min, HHI, diversification score (`src/engine/overlap.py`)
- [x] Sector exposure and threshold breaches (`src/engine/overlap.py`)
- [x] Post-July-2024 tax: STCG 20%, LTCG 12.5% above shared 1,25,000, debt slab, exit load (`src/engine/tax.py`)
- [x] Rebalancer math, before/after simulation, 100% verification (`src/engine/rebalance.py`, `src/engine/before_after.py`)
- [x] `pytest` green: 18 passed
- [x] `python scripts/audit_samples.py`: 4/4 expected outcomes

## Step 3 - agent layer
- [x] LangGraph graph: parse -> coverage route -> analyze -> tax -> plan -> verify -> retry/fallback -> advisor -> end
- [x] Safe failure below 50% coverage: halt, no plan, no invented holdings
- [x] 50-99% coverage: verified slice only, disclaimer, unknown funds held
- [x] Missing purchase date/cost: tax marked unknown, never zero
- [x] Verify node: allowlist + 100% +-0.5 + value conservation, one retry, deterministic fallback
- [x] Optional LLM prose only, no arithmetic; offline deterministic advisor
- [x] Provider registry: Big Pickle via OpenCode Zen key, NUMES, Gemini, Groq, OpenAI, generic `LLM_*` override

## Step 4 - UI
- [x] Sidebar: upload or sample, risk profile, slab, key override, offline indicator
- [x] Tab 1 Executive health audit: score, value, SIP, breaches, pairwise heatmap
- [x] Tab 2 Top 10 overlapping stocks table + chart
- [x] Tab 3 Rebalance and tax plan + glide path
- [x] Tab 4 Before vs after sector chart + HTML report download
- [x] Tab 5 Agent execution trace

## Step 5 - docs and submission
- [x] README: Mermaid diagram, run commands, formulas, tests, safe failure, current-law caveat
- [x] `ARCHITECTURE.md`, `SCOPE.md`
- [x] `CHECKLIST.md`, `SUBMISSION_NOTE.md`, `DEMO_SCRIPT.md`, `INTERVIEW_PREP.md`
- [ ] 2.5-minute demo video recorded (user action)

## Deploy and live check
- [x] GitHub repo under `bijudamian`, code pushed (`https://github.com/bijudamian/Mutual-funds`)
- [x] Hugging Face Space built and health-checked (`https://huggingface.co/spaces/KiriTodoroki/mf-portfolio-rebalancer`)
- [ ] Streamlit Community Cloud app created and health-checked
- [x] Vercel preview page deployed and health-checked (`https://mutualfunds-biju-damians-projects.vercel.app`)
- [ ] Live link clicked through: sample run, charts, report download, safe-failure run
- [ ] Incognito check of live link (user or agent browser)
