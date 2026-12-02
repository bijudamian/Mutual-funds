"""CSV, JSON and CAS-like text parsing with fail-closed scheme matching."""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz, process

from src.schemas import FundRecord, ParsedPortfolio, PortfolioInput, PortfolioLot, PortfolioPosition, ResolvedPosition


class PortfolioParseError(ValueError):
    """Input is empty, malformed, or fails numeric and portfolio validation."""


def _number(value: Any, field: str, default: float | None = None) -> float | None:
    if value is None or str(value).strip() == "":
        return default
    cleaned = re.sub(r"[₹,\s]", "", str(value))
    cleaned = re.sub(r"(?i)(INR|Rs\.?|rupees?)", "", cleaned)
    try:
        number = float(cleaned)
    except (TypeError, ValueError) as exc:
        raise PortfolioParseError(f"{field} must be a number") from exc
    if not math.isfinite(number):
        raise PortfolioParseError(f"{field} must be finite")
    if number < 0:
        raise PortfolioParseError(f"{field} cannot be negative")
    return number


def _date(value: Any) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise PortfolioParseError("Dates must use YYYY-MM-DD") from exc


def _rows_from_json(text: str) -> tuple[list[dict[str, Any]], date | None]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PortfolioParseError(f"Invalid JSON: {exc.msg}") from exc
    if isinstance(payload, list):
        return payload, None
    if not isinstance(payload, dict) or not isinstance(payload.get("positions"), list):
        raise PortfolioParseError("JSON must be a list or an object with a positions list")
    return payload["positions"], _date(payload.get("as_of_date"))


def _rows_from_csv(text: str) -> tuple[list[dict[str, Any]], date | None]:
    try:
        rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    except csv.Error as exc:
        raise PortfolioParseError(f"Invalid CSV: {exc}") from exc
    if not rows or not rows[0]:
        raise PortfolioParseError("The CSV has no portfolio rows")
    as_of = next((_date(row.get("as_of_date")) for row in rows if row.get("as_of_date")), None)
    return rows, as_of


def _rows_from_text(text: str) -> tuple[list[dict[str, Any]], date | None]:
    rows: list[dict[str, Any]] = []
    as_of = None
    for line in text.splitlines():
        if not line.strip():
            continue
        date_match = re.search(r"(?i)as of\s*[:=]?\s*(\d{4}-\d{2}-\d{2})", line)
        if date_match:
            as_of = _date(date_match.group(1))
        scheme = re.search(r"(?i)(?:scheme|fund)\s*:\s*([^|;]+)", line)
        if not scheme:
            continue
        fields: dict[str, Any] = {"scheme_name": scheme.group(1).strip()}
        patterns = {
            "current_value": r"(?i)(?:current\s+value|value)\s*:\s*([^|;]+)",
            "purchase_date": r"(?i)(?:purchase\s+date|date)\s*:\s*([^|;]+)",
            "purchase_cost": r"(?i)(?:purchase\s+cost|cost|invested)\s*:\s*([^|;]+)",
            "monthly_sip": r"(?i)(?:monthly\s+sip|sip)\s*:\s*([^|;]+)",
        }
        for key, pattern in patterns.items():
            match = re.search(pattern, line)
            if match:
                fields[key] = match.group(1).strip()
        if "current_value" in fields:
            rows.append(fields)
    if not rows:
        raise PortfolioParseError("No labelled Scheme/Current Value rows were found in the text")
    return rows, as_of


def _normalise_rows(rows: list[dict[str, Any]], as_of: date | None, today: date) -> PortfolioInput:
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("scheme_name") or row.get("scheme") or row.get("fund") or "").strip()
        if not name:
            raise PortfolioParseError("Every row needs scheme_name")
        value = _number(row.get("current_value", row.get("current_value_rupees")), "current_value")
        if value is None:
            raise PortfolioParseError(f"current_value is required for {name}")
        sip = _number(row.get("monthly_sip"), "monthly_sip", 0.0) or 0.0
        cost = _number(row.get("purchase_cost", row.get("cost_basis")), "purchase_cost")
        pdate = _date(row.get("purchase_date"))
        raw_lots = row.get("lots")
        if raw_lots is not None:
            try:
                lots = [PortfolioLot.model_validate(lot) for lot in raw_lots]
            except Exception as exc:
                raise PortfolioParseError(f"Invalid lots for {name}: {exc}") from exc
            if abs(sum(lot.current_value for lot in lots) - value) > 0.02:
                raise PortfolioParseError(f"Lot values do not equal current_value for {name}")
        else:
            lots = [PortfolioLot(purchase_date=pdate, purchase_cost=cost, current_value=value)]
        target = _number(row.get("target_weight_pct"), "target_weight_pct")
        entry = grouped.setdefault(name, {"value": 0.0, "sip": 0.0, "lots": [], "target": target})
        if entry["target"] != target and (entry["target"] is not None or target is not None):
            raise PortfolioParseError(f"Conflicting target weights for {name}")
        entry["value"] += value
        entry["sip"] += sip
        entry["lots"].extend(lots)
    positions = [PortfolioPosition(scheme_name=name, current_value=data["value"], monthly_sip=data["sip"], lots=data["lots"], target_weight_pct=data["target"]) for name, data in grouped.items()]
    try:
        return PortfolioInput(positions=positions, as_of_date=as_of or today)
    except Exception as exc:
        raise PortfolioParseError(str(exc)) from exc


def resolve_portfolio(portfolio: PortfolioInput, funds: list[FundRecord], threshold_pct: float = 75.0) -> ParsedPortfolio:
    names = [fund.scheme_name for fund in funds]
    fund_by_name = {fund.scheme_name: fund for fund in funds}
    resolved: list[ResolvedPosition] = []
    total = sum(item.current_value for item in portfolio.positions)
    if total <= 0:
        raise PortfolioParseError("Total portfolio value must be greater than zero")
    verified = 0.0
    for position in portfolio.positions:
        match = process.extractOne(position.scheme_name, names, scorer=fuzz.WRatio)
        if match and match[1] >= threshold_pct:
            fund = fund_by_name[match[0]]
            resolved.append(ResolvedPosition(position=position, fund=fund, similarity_pct=float(match[1]), status="VERIFIED"))
            verified += position.current_value
        else:
            resolved.append(ResolvedPosition(position=position, fund=None, similarity_pct=float(match[1]) if match else 0.0, status="UNVERIFIED_HOLDINGS"))
    coverage = verified / total * 100.0
    warnings = []
    if coverage < 100.0:
        unknown = [r.position.scheme_name for r in resolved if r.fund is None]
        warnings.append("Holdings unresolved for: " + ", ".join(unknown))
    if coverage < 100.0:
        warnings.append(f"Analysis coverage is {coverage:.1f}% of portfolio value; do not recommend exiting unverified funds.")
    return ParsedPortfolio(portfolio=portfolio, resolved=resolved, verified_coverage_pct=coverage, warnings=warnings)


def parse_portfolio(text: str, filename: str, funds: list[FundRecord], *, today: date | None = None) -> ParsedPortfolio:
    if not text or not text.strip():
        raise PortfolioParseError("Input file is empty")
    ext = Path(filename).suffix.lower()
    try:
        if ext == ".json":
            rows, as_of = _rows_from_json(text)
        elif ext == ".csv":
            rows, as_of = _rows_from_csv(text)
        elif ext in {".txt", ".cas"}:
            rows, as_of = _rows_from_text(text)
        else:
            stripped = text.lstrip()
            if stripped.startswith("{") or stripped.startswith("["):
                rows, as_of = _rows_from_json(text)
            elif "," in text.splitlines()[0]:
                rows, as_of = _rows_from_csv(text)
            else:
                rows, as_of = _rows_from_text(text)
        portfolio = _normalise_rows(rows, as_of, today or date.today())
    except PortfolioParseError:
        raise
    except Exception as exc:
        raise PortfolioParseError(f"Could not parse portfolio: {exc}") from exc
    return resolve_portfolio(portfolio, funds)
