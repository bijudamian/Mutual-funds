"""Smoke every bundled scenario through the same LangGraph used by Streamlit."""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.agent import run_audit

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "sample_portfolios"


def main() -> None:
    reports = []
    expectations = {
        "overlapping_retail_cas.csv": False,
        "aggressive_sip_cas.json": False,
        "messy_cas_text.txt": False,
        "safe_failure_unknown_funds.csv": True,
    }
    for filename, should_halt in expectations.items():
        path = SAMPLES / filename
        result = run_audit(path.read_text(encoding="utf-8-sig"), filename, "Moderate")
        assert result.halted is should_halt, f"{filename}: halted={result.halted}, expected {should_halt}"
        if should_halt:
            assert result.plan is None and result.overlap is None
            assert result.parsed.verified_coverage_pct < 50.0
        else:
            assert result.overlap is not None and result.plan is not None
            assert abs(result.plan.target_weight_total_pct - 100.0) <= 0.5
            assert result.plan.verification_passed
        reports.append({
            "sample": filename,
            "halted": result.halted,
            "coverage_pct": round(result.parsed.verified_coverage_pct, 2),
            "positions": len(result.parsed.resolved),
            "offline_mode": result.offline_mode,
            "plan_verified": result.plan.verification_passed if result.plan else False,
            "unknown_tax_lots": result.tax.unknown_lot_count if result.tax else None,
        })
    print(json.dumps({"sample_count": len(reports), "results": reports}, indent=2))


if __name__ == "__main__":
    main()
