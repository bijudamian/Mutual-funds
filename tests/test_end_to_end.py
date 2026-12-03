from __future__ import annotations

from pathlib import Path

from src.agent import run_audit

ROOT = Path(__file__).resolve().parents[1]


def test_all_four_sample_workflows_and_offline_advisor(monkeypatch):
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "OPENCODE_API_KEY", "NUMES_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("src.llm._load_dotenv", lambda: None)
    folder = ROOT / "data/sample_portfolios"
    cases = [
        ("overlapping_retail_cas.csv", False),
        ("aggressive_sip_cas.json", False),
        ("messy_cas_text.txt", False),
        ("safe_failure_unknown_funds.csv", True),
    ]
    for name, halted in cases:
        result = run_audit((folder / name).read_text(encoding="utf-8-sig"), name, "Moderate")
        assert result.halted is halted
        assert result.advisor.mode == "offline"
        assert result.offline_mode
        if not halted:
            assert result.plan and result.plan.verification_passed
            assert abs(result.plan.target_weight_total_pct - 100) <= 0.5
            if name == "overlapping_retail_cas.csv":
                assert any("No verified debt funds are available" in warning for warning in result.plan.warnings)
        else:
            assert result.plan is None
