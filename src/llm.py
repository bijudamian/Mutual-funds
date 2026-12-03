"""Optional prose-only LLM adapter with typed validation and deterministic offline fallback."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from src.schemas import AdvisorResponse, AdvisorTextResponse, OverlapAnalysis, RebalancePlan, TaxAnalysis

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_MODEL = "gemini-2.5-flash"

# Any OpenAI-compatible endpoint works. Order matters: the first key found wins.
# Big Pickle is the OpenCode Zen default; set OPENCODE_API_KEY (or LLM_* below) to use it.
PROVIDERS: tuple[tuple[str, str, str, str], ...] = (
    ("bigpickle", "OPENCODE_API_KEY", "https://opencode.ai/zen/v1", "big-pickle"),
    ("numes", "NUMES_API_KEY", "https://api.numes.ai/api/v1", "deepseek/deepseek-v4.1-flash:free"),
    ("gemini", "GEMINI_API_KEY", GEMINI_BASE_URL, GEMINI_MODEL),
    ("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    ("openai", "OPENAI_API_KEY", "", "gpt-4o-mini"),
)
_DOTENV_NAMES = {"LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"} | {entry[1] for entry in PROVIDERS}


def _dotenv_path() -> Path:
    return Path(__file__).resolve().parents[1] / ".env"


def _load_dotenv() -> None:
    path = _dotenv_path()
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        if name.strip() in _DOTENV_NAMES and value.strip():
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def provider_mode(api_key_override: str | None = None) -> tuple[str, str | None, str | None]:
    """Return (mode, api_key, base_url). Mode offline means the deterministic advisor."""
    _load_dotenv()
    if api_key_override:
        return "custom", api_key_override, os.environ.get("LLM_BASE_URL") or GEMINI_BASE_URL
    # Explicit generic override beats the named registry.
    if os.environ.get("LLM_API_KEY") and os.environ.get("LLM_BASE_URL"):
        return "custom", os.environ["LLM_API_KEY"], os.environ["LLM_BASE_URL"]
    for mode, key_name, base_url, _model in PROVIDERS:
        key = os.environ.get(key_name)
        if key:
            return mode, key, base_url or None
    return "offline", None, None


def provider_model(mode: str) -> str:
    """Model id for a provider; LLM_MODEL overrides any provider default."""
    if os.environ.get("LLM_MODEL"):
        return os.environ["LLM_MODEL"]
    for name, _key_name, _base_url, model in PROVIDERS:
        if name == mode:
            return model
    return GEMINI_MODEL


def offline_advisor(overlap: OverlapAnalysis | None, tax: TaxAnalysis | None, plan: RebalancePlan | None, *, halted: bool = False, reason: str | None = None) -> AdvisorResponse:
    if halted:
        return AdvisorResponse(summary="Analysis safely halted.", explanation=reason or "Verified holdings coverage is below the 50% safety threshold. Resolve the fund names before considering a rebalance.", next_steps=["Confirm exact scheme names and add verified holdings before rerunning."], mode="offline")
    if overlap is None:
        return AdvisorResponse(summary="No computed audit is available.", explanation="The portfolio could not be analyzed from verified local holdings.", next_steps=["Check the uploaded file and holdings catalogue."], mode="offline")
    high = [breach for breach in overlap.breaches if breach.severity == "high"]
    summary = f"Verified slice: ₹{overlap.total_value:,.0f}; diversification score {overlap.diversification_score:.0f}/100."
    points = [f"{b.subject} exceeds its {b.kind.replace('_', ' ')} guardrail." for b in high[:4]]
    if not points:
        points = ["No high-severity stock or sector breach appears in the verified slice."]
    explanation = " ".join(points)
    if tax and tax.unknown_lot_count:
        explanation += f" Tax remains unknown for {tax.unknown_lot_count} lot(s) with missing purchase details or unsupported classification."
    if plan:
        explanation += " The target mix is a deterministic simulation; review tax, exit load, scheme suitability and client facts before acting."
    next_steps = ["Confirm the illustrative holdings against current scheme disclosures.", "Review the computed tax and exit-load rows with the investor's complete tax facts."]
    return AdvisorResponse(summary=summary, explanation=explanation, next_steps=next_steps, mode="offline")


def explain_with_provider(
    overlap: OverlapAnalysis | None,
    tax: TaxAnalysis | None,
    plan: RebalancePlan | None,
    *,
    api_key_override: str | None = None,
    halted: bool = False,
    reason: str | None = None,
) -> AdvisorResponse:
    first_mode, first_key, first_url = provider_mode(api_key_override)
    fallback = offline_advisor(overlap, tax, plan, halted=halted, reason=reason)
    if first_mode == "offline":
        return fallback
    computed: dict[str, Any] = {
            "breaches": [item.model_dump(mode="json") for item in overlap.breaches] if overlap else [],
            "top_overlapping_stocks": [item.model_dump(mode="json") for item in overlap.top_overlapping_stocks] if overlap else [],
            "verified_coverage_pct": next((item.actual_pct for item in overlap.breaches if item.kind == "coverage"), 100.0) if overlap else None,
            "equity_allocation_pct": overlap.equity_allocation_pct if overlap else None,
            "diversification_score": overlap.diversification_score if overlap else None,
            "tax_unknown_lots": tax.unknown_lot_count if tax else None,
            "plan_warnings": plan.warnings if plan else [],
        }
    # Explicit overrides are a single deliberate provider choice. Otherwise
    # walk configured providers in priority order, then use deterministic prose.
    candidates = [(first_mode, first_key, first_url)]
    if not api_key_override and first_mode != "custom":
        candidates = []
        _load_dotenv()
        for candidate_mode, key_name, candidate_url, _model in PROVIDERS:
            candidate_key = os.environ.get(key_name)
            if candidate_key:
                candidates.append((candidate_mode, candidate_key, candidate_url or None))
    errors: list[str] = []
    try:
        from openai import OpenAI
    except Exception as exc:
        return fallback.model_copy(update={"explanation": fallback.explanation + f" Optional provider client unavailable ({type(exc).__name__}); deterministic offline text was used."})
    for mode, api_key, base_url in candidates:
        try:
            # Free-tier endpoints can take longer than 20s for a structured reply.
            client = OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0)
            response = client.chat.completions.create(
                model=provider_model(mode),
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                {"role": "system", "content": "You explain a computed Indian mutual-fund audit. Do not calculate, estimate, repeat or invent any numeric amount, rate, percentage, date, count, score, tax or target. Do not create trades. Use only facts explicitly present in the supplied computed JSON. A null or missing field must be omitted; never infer that other facts or metrics are missing. Return JSON with exactly summary (string), explanation (string), next_steps (array of strings). Keep it concise, state that holdings are illustrative, and remind the reader to validate before acting."},
                {"role": "user", "content": json.dumps(computed, ensure_ascii=False)},
                ],
            )
            content = response.choices[0].message.content or ""
            parsed = AdvisorTextResponse.model_validate_json(content)
            return AdvisorResponse(**parsed.model_dump(), mode=mode)
        except Exception as exc:
            errors.append(f"{mode} ({type(exc).__name__})")
    attempted = ", ".join(errors)
    detail = f" Configured prose providers were unavailable: {attempted}; deterministic offline text was used." if attempted else ""
    return fallback.model_copy(update={"explanation": fallback.explanation + detail})
