from __future__ import annotations

from collections import defaultdict

from bot_champions.core.enums import Period, Scope, Selection
from bot_champions.core.models import BetplayCatalogRow, CandidateBoard, CandidateBoardEntry


def _is_truthy(value: str) -> bool:
    text = (value or "").strip().lower()
    return text in {"1", "true", "yes", "si", "suspended", "suspendido"}


def _period_label(period: Period) -> str:
    if period == Period.FULL_TIME:
        return "Partido completo"
    if period == Period.FIRST_HALF:
        return "1er Tiempo"
    if period == Period.SECOND_HALF:
        return "2do Tiempo"
    return "Periodo no detectado"


def _bucket_label(bucket: str, scope: Scope) -> str:
    labels = {
        "result_1x2": "resultado 1X2",
        "result_double_chance": "doble oportunidad",
        "result_draw_no_bet": "empate no acción",
        "result_to_qualify": "clasifica",
        "result_ht_ft": "resultado HT/FT",
        "result_period_winner": "ganador del periodo",
        "result_win_either_half": "gana alguna mitad",
        "goals_match_total": "total goles partido",
        "goals_team_total": "total goles equipo",
        "goals_btts": "ambos anotan",
        "corners_match_total": "total corners partido",
        "corners_team_total": "total corners equipo",
        "corners_most": "duelo de corners",
        "corners_handicap": "handicap de corners",
        "cards_match_total": "total tarjetas partido",
        "cards_team_total": "total tarjetas equipo",
        "cards_player": "tarjeta jugador",
        "cards_most": "duelo de tarjetas",
        "shots_total": "total tiros",
        "team_shots_total": "total tiros equipo",
        "shots_most": "duelo de tiros",
        "shots_on_target_total": "total tiros al arco",
        "team_shots_on_target_total": "tiros al arco equipo",
        "shots_on_target_most": "duelo de tiros al arco",
        "player_shots_total": "tiros jugador",
        "player_shots_on_target": "tiros al arco jugador",
        "player_to_score": "jugador anota",
        "combo_goal_or_assist": "anota o asiste",
        "player_assist": "jugador asiste",
        "goalkeeper_saves": "atajadas portero",
        "fouls_total": "faltas",
        "team_fouls_total": "faltas equipo",
        "offsides_total": "offsides",
        "team_offsides_total": "offsides equipo",
        "match_handicap": "hándicap",
        "match_handicap_asian": "hándicap asiático",
        "score_correct": "marcador exacto",
    }
    if bucket == "goalkeeper_saves":
        if scope == Scope.HOME:
            return "atajadas portero local"
        if scope == Scope.AWAY:
            return "atajadas portero visitante"
    return labels.get(bucket, bucket.replace("_", " "))


def _code_to_side(code: str, home_name: str, away_name: str) -> str:
    compact = code.strip().lower()
    if compact == "1":
        return home_name
    if compact == "2":
        return away_name
    if compact in {"x", "d", "draw"}:
        return "Empate"
    return code.strip()


def _htft_label(raw: str, home_name: str, away_name: str) -> str:
    compact = raw.replace(" ", "")
    if "/" not in compact:
        return raw
    first, second = compact.split("/", 1)
    return f"{_code_to_side(first, home_name, away_name)} / {_code_to_side(second, home_name, away_name)}"


def _selection_label(
    row: BetplayCatalogRow,
    home_name: str,
    away_name: str,
) -> str:
    if row.market_bucket == "result_ht_ft":
        return _htft_label(row.outcome_label or row.participant or row.offer_name, home_name, away_name)
    if row.selection == Selection.OVER:
        return f"Mas de {row.line_guess}".strip() if row.line_guess else (row.outcome_label or "Mas de")
    if row.selection == Selection.UNDER:
        return f"Menos de {row.line_guess}".strip() if row.line_guess else (row.outcome_label or "Menos de")
    if row.selection == Selection.YES:
        return "Si"
    if row.selection == Selection.NO:
        return "No"
    if row.selection == Selection.HOME:
        return home_name
    if row.selection == Selection.AWAY:
        return away_name
    if row.selection == Selection.DRAW:
        return "Empate"
    if row.selection == Selection.HOME_DRAW:
        return f"{home_name} o Empate"
    if row.selection == Selection.HOME_AWAY:
        return f"{home_name} o {away_name}"
    if row.selection == Selection.DRAW_AWAY:
        return f"Empate o {away_name}"
    if row.selection in {Selection.EXACT, Selection.RANGE, Selection.OTHER, Selection.UNKNOWN}:
        return row.outcome_label or row.participant or row.offer_name
    return row.outcome_label or row.participant or row.offer_name


def _target_label(row: BetplayCatalogRow) -> str:
    duel_buckets = {
        "corners_most",
        "cards_most",
        "shots_most",
        "shots_on_target_most",
        "corners_handicap",
        "match_handicap",
        "match_handicap_asian",
    }
    if row.market_bucket in duel_buckets:
        return "Partido"
    if row.market_bucket == "goalkeeper_saves":
        if row.scope == Scope.HOME:
            return "Portero local"
        if row.scope == Scope.AWAY:
            return "Portero visitante"
    return row.entity_name or "Partido"


def _display_label(row: BetplayCatalogRow, home_name: str, away_name: str) -> str:
    target = _target_label(row)
    period = _period_label(row.period)
    selection_label = _selection_label(row, home_name, away_name)
    return f"{target} | {period} | {_bucket_label(row.market_bucket, row.scope)} | {selection_label} @ {row.odds_decimal:.2f}"


def _candidate_key(row: BetplayCatalogRow) -> tuple:
    return (
        row.market_bucket,
        row.family.value,
        row.scope.value,
        row.period.value,
        row.entity_type.value,
        row.entity_name,
        row.selection.value,
        row.line_guess,
        row.outcome_label,
        row.participant,
        f"{row.odds_decimal:.3f}" if row.odds_decimal is not None else "",
    )


def build_candidate_board(
    rows: list[BetplayCatalogRow],
    home_name: str,
    away_name: str,
    min_odds: float,
) -> CandidateBoard:
    eligible = [
        row
        for row in rows
        if row.odds_decimal is not None
        and row.odds_decimal >= min_odds
        and not _is_truthy(row.suspended)
    ]

    grouped: dict[tuple, list[BetplayCatalogRow]] = defaultdict(list)
    for row in eligible:
        grouped[_candidate_key(row)].append(row)

    candidates: list[CandidateBoardEntry] = []
    for key, group in grouped.items():
        base = group[0]
        source_layers = sorted({row.source_layer for row in group})
        candidates.append(
            CandidateBoardEntry(
                candidate_uid=f"{base.event_id}:{len(candidates)+1}",
                market_bucket=base.market_bucket,
                family=base.family,
                scope=base.scope,
                period=base.period,
                entity_type=base.entity_type,
                entity_name=base.entity_name,
                selection=base.selection,
                line_guess=base.line_guess,
                odds=float(base.odds_decimal or 0.0),
                display=_display_label(base, home_name, away_name),
                source_layers=source_layers,
                raw_count=len(group),
                duplicate_multilayer=any(row.duplicate_multilayer for row in group),
            )
        )

    candidates.sort(
        key=lambda item: (
            item.market_bucket,
            item.entity_name.lower(),
            item.selection.value,
            item.line_guess,
            item.odds,
            item.display.lower(),
        )
    )

    fixture_id = rows[0].event_id if rows else ""
    return CandidateBoard(
        fixture_id=fixture_id,
        home_name=home_name,
        away_name=away_name,
        min_odds=min_odds,
        total_catalog_rows=len(rows),
        eligible_rows=len(eligible),
        unique_candidates=candidates,
    )
