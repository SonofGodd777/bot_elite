from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from bot_champions.core.enums import EntityType, Family, Period, Scope, Selection


class MarketPick(BaseModel):
    provider: str
    bookmaker: str
    raw_market_id: Optional[int] = None
    raw_market_name: str
    raw_outcome_label: str
    scope: Scope
    period: Period
    family: Family
    selection: Selection
    line: Optional[float] = None
    side_label: str
    odds: float
    player_name: Optional[str] = None


class HardContext(BaseModel):
    tournament: str = ""
    stage: str = ""
    kickoff: str = ""
    venue: str = ""
    referee: str = ""
    rest_days_home: Optional[int] = None
    rest_days_away: Optional[int] = None


class SportingContext(BaseModel):
    form_home: list[str] = Field(default_factory=list)
    form_away: list[str] = Field(default_factory=list)
    h2h_recent: list[str] = Field(default_factory=list)
    missing_home: list[str] = Field(default_factory=list)
    missing_away: list[str] = Field(default_factory=list)
    shots_on_target_avg_home: Optional[float] = None
    shots_on_target_avg_away: Optional[float] = None
    corners_avg_home: Optional[float] = None
    corners_avg_away: Optional[float] = None
    cards_avg_home: Optional[float] = None
    cards_avg_away: Optional[float] = None


class TacticalContext(BaseModel):
    leg: str = ""
    aggregate_score: str = ""
    pressure_side: str = ""
    rest_edge: str = ""
    tactical_signal: str = ""
    notes: list[str] = Field(default_factory=list)


class MatchContextPack(BaseModel):
    fixture_id: int
    home_name: str
    away_name: str
    hard_context: HardContext
    sporting_context: SportingContext
    tactical_context: TacticalContext


class JudgeMarketChoice(BaseModel):
    display: str = ""
    rationale: str = ""


class JudgeStrategy(BaseModel):
    rank: int = 0
    candidate_uid: str = ""
    market_display: str = ""
    strategy_type: str = ""
    confidence: int = 0
    tactical_reason: str = ""
    risk_note: str = ""
    support_summary: str = ""
    model_probability: Optional[float] = None
    implied_probability: Optional[float] = None
    edge: Optional[float] = None


class JudgeVerdict(BaseModel):
    approved: bool = False
    strategies: list[JudgeStrategy] = Field(default_factory=list)
    summary: str = ""
    caution: str = ""
    raw_response: str = ""
    result_origin: str = ""
    request_mode: str = "fresh"


class MatchLabBundle(BaseModel):
    fixture_id: int
    home_name: str
    away_name: str
    league_name: str
    kickoff_label: str
    context: MatchContextPack
    picks: list[MarketPick] = Field(default_factory=list)
    raw_goals_markets: list[dict] = Field(default_factory=list)
    judge_verdict: Optional[JudgeVerdict] = None
    candidate_board: Optional[CandidateBoard] = None


class BetplayCatalogRow(BaseModel):
    market_uid: str
    source_layer: str
    event_id: str
    offer_id: str
    criterion_id: str
    outcome_id: str
    offer_label: str
    offer_name: str
    criterion_label: str
    outcome_label: str
    participant: str
    odds_decimal: Optional[float] = None
    line_guess: str = ""
    cashout_available: str = ""
    suspended: str = ""
    family: Family = Family.UNKNOWN
    scope: Scope = Scope.UNKNOWN
    period: Period = Period.UNKNOWN
    entity_type: EntityType = EntityType.UNKNOWN
    entity_name: str = ""
    selection: Selection = Selection.UNKNOWN
    market_bucket: str = "unknown"
    is_combo: bool = False
    duplicate_multilayer: bool = False


class CandidateSupport(BaseModel):
    source: str = ""
    sample_size: int = 0
    expected_value: Optional[float] = None
    model_probability: Optional[float] = None
    implied_probability: Optional[float] = None
    edge: Optional[float] = None
    summary: str = ""


class CandidateBoardEntry(BaseModel):
    candidate_uid: str
    market_bucket: str
    family: Family
    scope: Scope
    period: Period
    entity_type: EntityType
    entity_name: str
    selection: Selection
    line_guess: str = ""
    odds: float
    display: str
    source_layers: list[str] = Field(default_factory=list)
    raw_count: int = 1
    duplicate_multilayer: bool = False
    support: Optional[CandidateSupport] = None
    sort_score: float = 0.0


class CandidateBoard(BaseModel):
    fixture_id: str
    home_name: str
    away_name: str
    min_odds: float
    total_catalog_rows: int
    eligible_rows: int
    unique_candidates: list[CandidateBoardEntry] = Field(default_factory=list)
