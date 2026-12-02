# Scope

**Core goal:** turn an imported or sample Indian mutual-fund portfolio into a reproducible holdings-overlap audit, lot-aware tax estimate, and deterministic target-weight simulation; a language model may explain the computed JSON but never performs financial arithmetic.

**In scope:** local illustrative holdings DB; CSV/JSON/CAS-text parsing; fuzzy resolution with a 75% floor; coverage-gated analysis; pure Python/Pandas overlap and risk math; deterministic rebalancing; post-July-2024 tax assumptions; LangGraph orchestration; optional Gemini/OpenAI-compatible explanation; Streamlit audit UI; offline demo and tests.

**Out of scope:** live holdings discovery, transaction execution, account linking, personalized regulated advice, authentication, portfolio persistence, paid deployment, and automated WhatsApp/email.

**Completion evidence:** unit tests for math, tax and safe failure; scripted outcomes over all four samples; headless Streamlit startup; deterministic no-key run; optional provider smoke check where credentials/quota permit; clean initial git commit.

**Data boundary:** all included holdings, returns, prices, fund attributes and sample positions are marked illustrative. They are not current scheme disclosures and must not be used for real trades or client recommendations.
