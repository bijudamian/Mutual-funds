"""Local data access. Live NAV calls are optional, bounded to three seconds, and fail closed."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.request import urlopen

from src.schemas import FundRecord, NavLookupResult, RiskProfile

ROOT = Path(__file__).resolve().parents[1]


def load_funds(path: Path | None = None) -> list[FundRecord]:
    """Load and validate the bundled illustrative scheme catalogue."""
    data_path = path or ROOT / "data" / "mf_holdings_db.json"
    payload = json.loads(data_path.read_text(encoding="utf-8-sig"))
    return [FundRecord.model_validate(row) for row in payload]


def load_profiles(path: Path | None = None) -> dict[str, RiskProfile]:
    """Load all named risk profiles from local JSON."""
    data_path = path or ROOT / "data" / "risk_profiles.json"
    payload = json.loads(data_path.read_text(encoding="utf-8-sig"))
    return {key: RiskProfile.model_validate(value) for key, value in payload.items()}


def fetch_latest_nav(amfi_code: str, timeout_seconds: float = 3.0) -> NavLookupResult:
    """Optional mfapi.in lookup. Invalid codes, timeout, or network errors return a typed miss."""
    if not amfi_code.isdigit():
        return NavLookupResult(amfi_code=amfi_code, status="unavailable", note="A verified numeric AMFI code is required.")
    try:
        with urlopen(f"https://api.mfapi.in/mf/{amfi_code}/latest", timeout=min(max(timeout_seconds, 0.1), 3.0)) as response:
            payload = json.loads(response.read(1_000_000))
        row = (payload.get("data") or [{}])[0]
        return NavLookupResult(amfi_code=amfi_code, nav=float(row["nav"]), date_text=row.get("date"), status="ok")
    except Exception as exc:
        return NavLookupResult(amfi_code=amfi_code, status="unavailable", note=type(exc).__name__)
