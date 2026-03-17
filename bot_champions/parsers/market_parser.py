from __future__ import annotations

import re
from typing import Any, Iterable

from bot_champions.core.enums import Family, Period, Scope, Selection
from bot_champions.core.models import MarketPick


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_ou_label(label: str) -> tuple[Selection, float] | None:
    match = re.match(r"^(Over|Under)\s+(\d+(?:\.\d+)?)$", label, re.IGNORECASE)
    if not match:
        return None
    sel = Selection.OVER if match.group(1).lower() == "over" else Selection.UNDER
    return sel, float(match.group(2))


def _parse_player_line(label: str) -> tuple[str, float] | None:
    match = re.match(r"^(.+?)\s*-\s*(\d+(?:\.\d+)?)$", label)
    if not match:
        return None
    return match.group(1).strip(), float(match.group(2))


def _market_meta(name: str, market_id: int | None) -> tuple[Family, Scope, Period] | None:
    key = (name or "").strip().lower()
    if market_id == 1 or key == "match winner":
        return Family.WINNER, Scope.MATCH, Period.FULL_TIME
    if market_id == 5 or key == "goals over/under":
        return Family.GOALS, Scope.MATCH, Period.FULL_TIME
    if key == "goals over/under first half":
        return Family.GOALS, Scope.MATCH, Period.FIRST_HALF
    if key == "goals over/under - second half":
        return Family.GOALS, Scope.MATCH, Period.SECOND_HALF
    if key == "goal line":
        return Family.GOALS, Scope.MATCH, Period.FULL_TIME
    if key == "total - home":
        return Family.GOALS, Scope.HOME, Period.FULL_TIME
    if key == "total - away":
        return Family.GOALS, Scope.AWAY, Period.FULL_TIME
    if "both teams" in key:
        return Family.BTTS, Scope.MATCH, Period.FULL_TIME
    if key == "double chance":
        return Family.DOUBLE_CHANCE, Scope.MATCH, Period.FULL_TIME
    if key == "cards over/under":
        return Family.CARDS, Scope.MATCH, Period.FULL_TIME
    if key == "home team total cards":
        return Family.CARDS, Scope.HOME, Period.FULL_TIME
    if key == "away team total cards":
        return Family.CARDS, Scope.AWAY, Period.FULL_TIME
    if key == "home player shots on target total":
        return Family.SHOTS_ON_TARGET, Scope.PLAYER, Period.FULL_TIME
    if key == "away player shots on target total":
        return Family.SHOTS_ON_TARGET, Scope.PLAYER, Period.FULL_TIME
    if key in {"total corners", "total corners (3 way)", "corners. total (range)", "total corners (1st half)"}:
        return Family.CORNERS, Scope.MATCH, Period.FULL_TIME
    if key == "home corners over/under":
        return Family.CORNERS, Scope.HOME, Period.FULL_TIME
    if key == "away corners over/under":
        return Family.CORNERS, Scope.AWAY, Period.FULL_TIME
    return None


def _side_label(scope: Scope, home_name: str, away_name: str, player_name: str | None = None) -> str:
    if scope == Scope.MATCH:
        return "Partido"
    if scope == Scope.HOME:
        return home_name
    if scope == Scope.AWAY:
        return away_name
    if scope == Scope.PLAYER:
        return player_name or "Jugador"
    return "Partido"


def _iter_bookmakers(raw_odds: dict[str, Any]) -> Iterable[tuple[str, list[dict[str, Any]]]]:
    odds_items = raw_odds.get("odds", []) if isinstance(raw_odds, dict) else []
    for item in odds_items:
        for bookmaker in item.get("bookmakers", []):
            yield bookmaker.get("name", "Unknown"), bookmaker.get("bets", [])


def parse_api_football_markets(raw_odds: dict[str, Any], home_name: str, away_name: str) -> list[MarketPick]:
    picks: list[MarketPick] = []
    seen: set[tuple] = set()

    for bookmaker_name, bets in _iter_bookmakers(raw_odds):
        for bet in bets:
            market_id = bet.get("id")
            market_name = bet.get("name", "")
            meta = _market_meta(market_name, market_id)
            if not meta:
                continue

            family, scope, period = meta
            for value in bet.get("values", []):
                label = str(value.get("value", "")).strip()
                odds = _to_float(value.get("odd"))
                if not label or not odds or odds <= 1.0:
                    continue

                selection: Selection | None = None
                line: float | None = None
                player_name: str | None = None

                if family in {Family.GOALS, Family.CORNERS, Family.CARDS}:
                    parsed = _parse_ou_label(label)
                    if not parsed:
                        continue
                    selection, line = parsed
                elif family == Family.BTTS:
                    if label.lower() == "yes":
                        selection = Selection.YES
                    elif label.lower() == "no":
                        selection = Selection.NO
                    else:
                        continue
                elif family == Family.WINNER:
                    mapping = {"home": Selection.HOME, "draw": Selection.DRAW, "away": Selection.AWAY}
                    selection = mapping.get(label.lower())
                    if not selection:
                        continue
                elif family == Family.DOUBLE_CHANCE:
                    mapping = {
                        "home/draw": Selection.HOME_DRAW,
                        "home/away": Selection.HOME_AWAY,
                        "draw/away": Selection.DRAW_AWAY,
                    }
                    selection = mapping.get(label.lower())
                    if not selection:
                        continue
                elif family == Family.SHOTS_ON_TARGET:
                    parsed = _parse_player_line(label)
                    if not parsed:
                        continue
                    player_name, line = parsed
                    selection = Selection.OVER

                pick = MarketPick(
                    provider="api_football",
                    bookmaker=bookmaker_name,
                    raw_market_id=int(market_id) if market_id is not None else None,
                    raw_market_name=market_name,
                    raw_outcome_label=label,
                    scope=scope,
                    period=period,
                    family=family,
                    selection=selection,
                    line=line,
                    side_label=_side_label(scope, home_name, away_name, player_name),
                    odds=odds,
                    player_name=player_name,
                )

                key = (
                    pick.bookmaker,
                    pick.raw_market_id,
                    pick.raw_outcome_label,
                    pick.side_label,
                    pick.player_name,
                )
                if key not in seen:
                    seen.add(key)
                    picks.append(pick)

    return picks
