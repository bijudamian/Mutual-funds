"""Validated boundary types shared by parsers, engines, tools, UI and LLM adapter."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Holding(StrictModel):
    ticker: str = Field(min_length=1)
    weight: float = Field(gt=0, le=1, description="Fractional holding weight")
    sector: str = Field(min_length=1)
    asset_class: Literal["equity", "debt", "cash"] = "equity"


class FundRecord(StrictModel):
    scheme_name: str = Field(min_length=3)
    category: str = Field(min_length=1)
    asset_class: Literal["equity", "debt"]
    equity_pct: float = Field(ge=0, le=100)
    expense_ratio: float = Field(ge=0, le=10)
    exit_load_pct: float = Field(ge=0, le=100)
    exit_load_days: int = Field(ge=0, le=3650)
    amfi_code: str | None = None
    illustrative: bool = True
    holdings: list[Holding] = Field(min_length=15, max_length=20)

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> "FundRecord":
        total = sum(h.weight for h in self.holdings)
        if abs(total - 1.0) > 0.002:
            raise ValueError(f"holding weights for {self.scheme_name} sum to {total:.4f}, expected 1.0")
        return self


class PortfolioLot(StrictModel):
    purchase_date: date | None = None
    purchase_cost: float | None = Field(default=None, ge=0)
    current_value: float = Field(ge=0)
    units: float | None = Field(default=None, ge=0)


class PortfolioPosition(StrictModel):
    scheme_name: str = Field(min_length=1)
    current_value: float = Field(ge=0)
    monthly_sip: float = Field(default=0, ge=0)
    lots: list[PortfolioLot] = Field(default_factory=list)
    target_weight_pct: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def lot_values_match_position(self) -> "PortfolioPosition":
        if self.lots and abs(sum(l.current_value for l in self.lots) - self.current_value) > 0.02:
            raise ValueError(f"lot values do not equal current value for {self.scheme_name}")
        return self


class PortfolioInput(StrictModel):
    positions: list[PortfolioPosition] = Field(min_length=1)
    as_of_date: date
    currency: Literal["INR"] = "INR"

    @model_validator(mode="after")
    def explicit_weights_sum(self) -> "PortfolioInput":
        weights = [p.target_weight_pct for p in self.positions if p.target_weight_pct is not None]
        if weights and len(weights) != len(self.positions):
            raise ValueError("target_weight_pct must be supplied for every position or none")
        if weights and abs(sum(weights) - 100.0) > 0.5:
            raise ValueError(f"target fund weights sum to {sum(weights):.2f}%, expected 100% ± 0.5%")
        return self


class ResolvedPosition(StrictModel):
    position: PortfolioPosition
    fund: FundRecord | None = None
    similarity_pct: float = Field(ge=0, le=100)
    status: Literal["VERIFIED", "UNVERIFIED_HOLDINGS"]


class ParsedPortfolio(StrictModel):
    portfolio: PortfolioInput
    resolved: list[ResolvedPosition]
    verified_coverage_pct: float = Field(ge=0, le=100)
    warnings: list[str] = Field(default_factory=list)


class RiskProfile(StrictModel):
    name: Literal["Conservative", "Moderate", "Aggressive"]
    equity_min_pct: float = Field(ge=0, le=100)
    equity_max_pct: float = Field(ge=0, le=100)
    equity_target_pct: float = Field(ge=0, le=100)
    debt_min_pct: float = Field(ge=0, le=100)
    debt_max_pct: float = Field(ge=0, le=100)
    max_single_stock_pct: float = Field(gt=0, le=100)
    max_sector_pct: float = Field(gt=0, le=100)
    target_cash_pct: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def valid_bounds(self) -> "RiskProfile":
        if self.equity_min_pct > self.equity_target_pct or self.equity_target_pct > self.equity_max_pct:
            raise ValueError("equity target must be inside its bounds")
        if self.debt_min_pct > self.debt_max_pct:
            raise ValueError("debt bounds are reversed")
        return self


class NavLookupResult(StrictModel):
    """Validated result from the optional, bounded NAV lookup."""
    amfi_code: str = Field(min_length=1)
    nav: float | None = Field(default=None, gt=0)
    date_text: str | None = None
    status: Literal["ok", "unavailable"]
    note: str | None = None


class StockExposure(StrictModel):
    ticker: str
    sector: str
    weight_pct: float
    rupee_exposure: float
    contributing_funds: list[str]
    fund_count: int


class PairwiseOverlap(StrictModel):
    fund_a: str
    fund_b: str
    overlap_pct: float


class SectorExposure(StrictModel):
    sector: str
    weight_pct: float
    rupee_exposure: float


class RiskBreach(StrictModel):
    kind: Literal["single_stock", "sector", "equity_allocation", "coverage"]
    subject: str
    actual_pct: float
    threshold_pct: float
    excess_pct: float
    severity: Literal["high", "medium", "low"]


class OverlapAnalysis(StrictModel):
    total_value: float
    equity_value: float
    debt_value: float
    equity_allocation_pct: float
    average_pairwise_overlap_pct: float
    hhi: float
    diversification_score: float = Field(ge=0, le=100)
    stocks: list[StockExposure]
    top_overlapping_stocks: list[StockExposure]
    pairwise: list[PairwiseOverlap]
    sectors: list[SectorExposure]
    breaches: list[RiskBreach]
    matrix_funds: list[str]
    matrix_pct: list[list[float]]
    monthly_sip: float


class TaxLotResult(StrictModel):
    scheme_name: str
    lot_index: int
    holding_period_days: int | None
    gain_rupees: float | None
    tax_rupees: float | None
    exit_load_rupees: float | None
    tax_type: str
    status: Literal["estimated", "unknown", "not_applicable"]
    note: str | None = None


class TaxAnalysis(StrictModel):
    items: list[TaxLotResult]
    estimated_tax_rupees: float | None
    known_tax_rupees: float
    estimated_exit_load_rupees: float | None
    unknown_lot_count: int
    annual_ltcg_exemption_used_rupees: float
    eligible_equity_ltcg_gains_rupees: float
    income_tax_slab_pct: float
    assumptions: list[str]


class FundTarget(StrictModel):
    scheme_name: str
    current_weight_pct: float
    target_weight_pct: float
    current_value_rupees: float
    target_value_rupees: float
    transaction_rupees: float
    action: Literal["HOLD", "TRIM", "EXIT", "ADD"]
    sip_action: Literal["CONTINUE", "REDIRECT_SIP", "STOP"]
    is_verified: bool
    estimated_tax_rupees: float | None = None
    estimated_exit_load_rupees: float | None = None


class GlidePathComparison(StrictModel):
    immediate_tax_rupees: float | None
    immediate_exit_load_rupees: float | None
    sip_redirect_tax_now_rupees: float = 0.0
    sip_redirect_exit_load_now_rupees: float = 0.0
    estimated_months_to_target: int | None
    annual_ltcg_exemption_used_rupees: float
    eligible_ltcg_gain_in_sales_rupees: float
    redirect_from_schemes: list[str]
    redirect_to_schemes: list[str]
    explanation: str


class RebalancePlan(StrictModel):
    targets: list[FundTarget]
    before_sectors: list[SectorExposure]
    after_sectors: list[SectorExposure]
    before_top_stocks: list[StockExposure]
    after_top_stocks: list[StockExposure]
    total_before_rupees: float
    total_after_rupees: float
    target_weight_total_pct: float
    estimated_tax_rupees: float | None
    estimated_exit_load_rupees: float | None
    warnings: list[str]
    glide_path: GlidePathComparison
    verification_passed: bool = False
    verification_messages: list[str] = Field(default_factory=list)


class AdvisorTextResponse(StrictModel):
    """Structured text-only model output; all metrics are rendered by deterministic code."""
    summary: str = Field(min_length=1, max_length=1200)
    explanation: str = Field(min_length=1, max_length=4000)
    next_steps: list[str] = Field(default_factory=list, max_length=8)

class AdvisorResponse(StrictModel):
    """Prose only; numeric portfolio results are rendered from deterministic outputs."""
    summary: str = Field(min_length=1, max_length=1200)
    explanation: str = Field(min_length=1, max_length=4000)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    mode: Literal["gemini", "openai", "offline", "bigpickle", "numes", "groq", "custom"]
    grounded_in_computed_data: bool = True


class TraceEntry(StrictModel):
    node: str
    status: Literal["ok", "warning", "halt", "fallback"]
    summary: str
    output: dict[str, Any] = Field(default_factory=dict)


class AuditResult(StrictModel):
    parsed: ParsedPortfolio
    overlap: OverlapAnalysis | None = None
    tax: TaxAnalysis | None = None
    plan: RebalancePlan | None = None
    advisor: AdvisorResponse
    trace: list[TraceEntry]
    halted: bool = False
    halt_reason: str | None = None
    offline_mode: bool
