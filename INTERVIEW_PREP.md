# Zoya voice interview prep

Five likely FDE questions, short answers grounded in the code. Say "illustrative catalogue" whenever holdings come up.

**1. Why not let the LLM calculate overlap?** Floating-point aggregation over 100+ holdings is not auditable or unit-testable. In regulated wealth, arithmetic belongs in Python/Pandas with tests; the LLM only orchestrates, interprets breaches and writes prose from the computed JSON.

**2. How handle messy real CAS PDFs?** Current build parses CSV, JSON and labelled text, with RapidFuzz scheme matching above 75%. Production would add `casparser` for password-protected CAMS/KFintech PDFs and ISIN-based exact mapping instead of name matching.

**3. Why a local holdings DB instead of scraping?** Mutual fund portfolios update monthly (SEBI disclosure by the 10th). Live scraping adds latency and breakage at inference time. Production: async monthly ETL into Postgres or a vector store for holdings; live NAVs from an API. The bundled `mfapi.in` helper is a three-second, non-blocking enrichment path and is not used by default because the sample catalogue has no verified AMFI codes.

**4. How does the tax engine prevent bad rebalancing?** It reads holding period and cost basis from supplied lots first. Recent equity lots are marked STCG at 20%, older eligible gains use 12.5% above the shared 1,25,000 exemption, debt uses the selected slab, and exit load is separate. When dates or cost are missing it reports unknown tax, not zero. The plan compares immediate exit with a SIP redirect plus LTCG harvesting.

**5. What if the LLM invents a fund or weights miss 100%?** The `verify_and_simulate` node checks every target against the verified allowlist, requires targets to sum to 100% within 0.5%, and checks value conservation. On failure it retries once with the exact error, then uses a deterministic hold template. The LLM never sets fund weights in this build.

**Extra candour.** The tax rates are the assignment's post-July-2024 assumptions; the README records that the Income-tax Act 2025 came into force on 1 Apr 2026 and these rules are not certified current law. State that limit before claiming tax accuracy.
