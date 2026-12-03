# 2.5-minute demo script

Record with OBS or Loom, then upload unlisted to YouTube. Read the exact numbers from the live screen; the figures below came from `overlapping_retail_cas.csv` with Moderate and a 30% slab on 2026-12-02 and may shift if the sample changes.

**0:00-0:25 - problem.** Show the app. Retail investors buy five popular funds thinking they are diversified; IFAs spend hours reading CAS statements. Say: all holdings and values shown are illustrative sample data.

**0:25-0:55 - input and run.** Select `Overlapping retail CAS (CSV)`, risk profile `Moderate`, slab `30`, leave the key field blank so the offline advisor runs, click `Run portfolio audit`. Point to the trace: `parse_and_resolve`, `analyze_portfolio`, `tax_impact_analysis`, `generate_rebalance_plan`, `verify_and_simulate`, `advisor_explanation`.

**0:55-1:35 - core outputs.** Tab 1: diversification score 72.7/100, total value about 18 lakh, red-flag breaches. Heatmap shows large-cap overlap. Tab 2: top overlapping stocks INFY 7.4%, TCS 7.1%, HCLTECH 6.4%, with rupee exposure and contributing funds. State the formula: effective weight is fund value share times holding weight, summed; pairwise overlap is the sum of minimum weights.

**1:35-2:10 - extra credit.** Tab 3: action table HOLD / TRIM / EXIT / ADD / REDIRECT_SIP, tax and exit load in rupees, and the glide-path panel comparing immediate exit against redirecting SIPs with LTCG harvesting inside the 1,25,000 exemption. Tab 4: before vs after sector bars; click `Download standalone HTML report`. Say the LLM wrote no numbers.

**2:10-2:40 - safe failure.** Select `Unknown funds safe-failure (CSV)` and run. Show the halt banner, 10% verified coverage, the unresolved scheme names, and the trace ending at `safe_failure:halt`. No plan, no fabricated holdings. Close with the GitHub link and live demo link.

Do not claim the tax engine is current law; say it implements the assignment rules and the README records the caveat.
