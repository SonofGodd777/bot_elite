from __future__ import annotations

from bot_champions.core.config import JUDGE_MIN_ODDS
from bot_champions.core.enums import Family, Period, Scope
from bot_champions.core.models import MarketPick


def _line_bucket(line: float | None, preferred: list[float]) -> int:
    if line is None:
        return len(preferred) + 1
    try:
        return preferred.index(float(line))
    except ValueError:
        return len(preferred)


def _pick_key(pick: MarketPick) -> tuple:
    return (
        pick.scope.value,
        pick.period.value,
        pick.family.value,
        pick.selection.value,
        pick.line,
        pick.side_label,
        pick.player_name or "",
    )


def _dedupe(picks: list[MarketPick]) -> list[MarketPick]:
    seen: set[tuple] = set()
    result: list[MarketPick] = []
    for pick in picks:
        key = _pick_key(pick)
        if key in seen:
            continue
        seen.add(key)
        result.append(pick)
    return result


def shortlist_for_judge(picks: list[MarketPick]) -> list[MarketPick]:
    base = [
        pick for pick in picks
        if pick.scope != Scope.PLAYER
        and pick.period == Period.FULL_TIME
        and JUDGE_MIN_ODDS <= float(pick.odds) <= 6.5
    ]

    selected: list[MarketPick] = []

    goals_match = sorted(
        [pick for pick in base if pick.family == Family.GOALS and pick.scope == Scope.MATCH],
        key=lambda pick: (_line_bucket(pick.line, [2.5, 1.5, 3.5]), pick.selection.value, pick.odds),
    )
    selected.extend(goals_match[:6])

    goals_team = sorted(
        [pick for pick in base if pick.family == Family.GOALS and pick.scope in {Scope.HOME, Scope.AWAY}],
        key=lambda pick: (pick.scope.value, _line_bucket(pick.line, [0.5, 1.5, 2.5]), pick.selection.value, pick.odds),
    )
    selected.extend(goals_team[:4])

    btts = sorted(
        [pick for pick in base if pick.family == Family.BTTS and pick.scope == Scope.MATCH],
        key=lambda pick: (pick.selection.value, pick.odds),
    )
    selected.extend(btts[:2])

    outcome = sorted(
        [pick for pick in base if pick.family in {Family.WINNER, Family.DOUBLE_CHANCE}],
        key=lambda pick: (pick.family.value, pick.selection.value, pick.odds),
    )
    selected.extend(outcome[:4])

    corners = sorted(
        [pick for pick in base if pick.family == Family.CORNERS and pick.scope == Scope.MATCH],
        key=lambda pick: (_line_bucket(pick.line, [9.5, 8.5, 10.5]), pick.selection.value, pick.odds),
    )
    selected.extend(corners[:3])

    cards = sorted(
        [pick for pick in base if pick.family == Family.CARDS and pick.scope == Scope.MATCH],
        key=lambda pick: (_line_bucket(pick.line, [4.5, 3.5, 5.5]), pick.selection.value, pick.odds),
    )
    selected.extend(cards[:3])

    return _dedupe(selected)[:12]
