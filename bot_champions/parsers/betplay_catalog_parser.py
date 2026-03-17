from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any

from bot_champions.core.enums import EntityType, Family, Period, Scope, Selection
from bot_champions.core.models import BetplayCatalogRow


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    return " ".join(text.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


def _pick_first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping:
            return mapping.get(key)
    return None


def _norm(*parts: str) -> str:
    cleaned_parts: list[str] = []
    for part in parts:
        text = _clean_text(part).lower()
        if not text:
            continue
        normalized = unicodedata.normalize("NFKD", text)
        normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
        cleaned_parts.append(normalized)
    return " ".join(cleaned_parts)


def _has_first_half_marker(text: str) -> bool:
    if any(token in text for token in ("first half", "1st half", "1sthalf", "primer tiempo", "primera parte", "primera mitad")):
        return True
    return bool(
        re.search(r"\b1(?:\s*[\.\-]?\s*a)?\s*parte\b", text)
        or re.search(r"\b1(?:\s*[\.\-]?\s*a)?\s*mitad\b", text)
        or re.search(r"\b1(?:er)?\s*tiempo\b", text)
        or re.search(r"\b1\s*parte\b", text)
    )


def _has_second_half_marker(text: str) -> bool:
    if any(token in text for token in ("second half", "2nd half", "2ndhalf", "segunda parte", "segunda mitad", "segundo tiempo")):
        return True
    return bool(
        re.search(r"\b2(?:\s*[\.\-]?\s*a)?\s*parte\b", text)
        or re.search(r"\b2(?:\s*[\.\-]?\s*a)?\s*mitad\b", text)
        or re.search(r"\b2(?:do)?\s*tiempo\b", text)
        or re.search(r"\b2\s*parte\b", text)
    )


def _has_htft_marker(text: str) -> bool:
    return (
        ("descanso" in text and "tiempo reglamentario" in text)
        or "half time full time" in text
        or "half time/full time" in text
    )


def _has_time_window_marker(text: str) -> bool:
    return bool(re.search(r"\b\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}\b", text))


def _to_decimal(odds_raw: Any) -> float | None:
    if odds_raw is None:
        return None
    try:
        return round(float(odds_raw) / 1000.0, 3)
    except Exception:
        return None


def _infer_period(offer_name: str, offer_label: str, criterion_label: str) -> Period:
    text = _norm(offer_name, offer_label, criterion_label)
    if _has_htft_marker(text):
        return Period.FULL_TIME
    if _has_first_half_marker(text):
        return Period.FIRST_HALF
    if _has_second_half_marker(text):
        return Period.SECOND_HALF
    if _has_time_window_marker(text):
        return Period.UNKNOWN
    if text:
        return Period.FULL_TIME
    return Period.UNKNOWN


def _is_combo_market(offer_name: str, offer_label: str, criterion_label: str, outcome_label: str) -> bool:
    text = _norm(offer_name, offer_label, criterion_label, outcome_label)
    combo_markers = (
        " to score and ",
        " both teams to score and ",
        "result/btts",
        "win and ",
        "double result",
        "clean sheet and ",
        "score in both halves",
        "player to score or assist",
        "marcara o dara una asistencia",
        "marcara o asistira",
        "marca o asiste",
        "odd/even",
        "draw no bet and ",
    )
    return any(marker in text for marker in combo_markers)


def _is_corners_text(text: str) -> bool:
    return any(
        token in text
        for token in (
            "corner",
            "corners",
            "tiros de esquina",
            "tiro de esquina",
            "esquina",
        )
    )


def _is_goalkeeper_saves_text(text: str) -> bool:
    return any(
        token in text
        for token in (
            "goalkeeper saves",
            "paradas del portero",
            "atajadas del portero",
            "atajadas portero",
        )
    )


def _is_shots_on_target_text(text: str) -> bool:
    return any(
        token in text
        for token in (
            "shots on target",
            "disparos al arco",
            "disparos a puerta",
            "numero total de disparos a puerta",
            "tiros a puerta",
            "numero total de tiros a puerta",
            "remates a puerta",
        )
    )


def _is_shots_text(text: str) -> bool:
    if _is_corners_text(text) or _is_shots_on_target_text(text) or _is_goalkeeper_saves_text(text):
        return False
    return any(
        token in text
        for token in (
            "shots",
            "disparos",
            "attempts",
            "numero total de tiros",
            "total de tiros",
            "remates",
        )
    )


def _is_player_goal_prop(text: str, participant: str) -> bool:
    if not _clean_text(participant):
        return False
    return any(
        token in text
        for token in (
            "marcara",
            "marca al menos",
            "anotara",
            "goleador",
            "to score",
            "goalscorer",
            "first scorer",
            "last scorer",
            "anytime scorer",
        )
    )


def _is_plain_period_result_header(text: str) -> bool:
    normalized = _norm(text)
    if normalized in {"descanso", "half time", "1st half", "2nd half", "first half", "second half"}:
        return True
    return bool(
        re.fullmatch(r"(1|2)(?:\s*[\.\-]?\s*a)?\s*(parte|mitad)", normalized)
        or re.fullmatch(r"1(?:er)?\s*tiempo", normalized)
        or re.fullmatch(r"2(?:do)?\s*tiempo", normalized)
    )


def _infer_family(offer_name: str, offer_label: str, criterion_label: str, outcome_label: str) -> Family:
    text = _norm(offer_name, offer_label, criterion_label, outcome_label)
    if _is_combo_market(offer_name, offer_label, criterion_label, outcome_label):
        return Family.COMBO
    if _is_player_goal_prop(text, outcome_label) or _is_player_goal_prop(text, criterion_label):
        return Family.GOALSCORER
    if any(token in text for token in ("goalscorer", "to score", "first scorer", "last scorer", "anytime scorer", "marcara", "goleador")):
        return Family.GOALSCORER
    if "assist" in text or "asistencia" in text:
        return Family.ASSISTS
    if _is_corners_text(text):
        return Family.CORNERS
    if _is_shots_on_target_text(text):
        return Family.SHOTS_ON_TARGET
    if _is_goalkeeper_saves_text(text):
        return Family.SHOTS
    if _is_shots_text(text):
        return Family.SHOTS
    if "correct score" in text or "resultado exacto" in text or "resultado correcto" in text:
        return Family.CORRECT_SCORE
    if "double chance" in text or "doble oportunidad" in text:
        return Family.DOUBLE_CHANCE
    if "both teams to score" in text or "ambos anotan" in text or "btts" in text:
        return Family.BTTS
    if "booking" in text or "card" in text or "tarjeta" in text:
        return Family.CARDS
    if "offside" in text or "fuera de lugar" in text or "fueras de juego" in text:
        return Family.OFFSIDES
    if "foul" in text or "falta" in text:
        return Family.FOULS
    if "handicap" in text or "handicap asiatico" in text:
        return Family.HANDICAP
    if "clean sheet" in text or "porteria a cero" in text:
        return Family.CLEAN_SHEET
    if "match winner" in text or "winner" in text or "1x2" in text or "resultado final" in text:
        return Family.WINNER
    if "goal" in text or "gol" in text or "total - home" in text or "total - away" in text:
        return Family.GOALS
    if text:
        return Family.SPECIAL
    return Family.UNKNOWN


def _infer_scope(
    offer_name: str,
    offer_label: str,
    criterion_label: str,
    participant: str,
    home_name: str,
    away_name: str,
    family: Family,
) -> Scope:
    text = _norm(offer_name, offer_label, criterion_label)
    participant_norm = _norm(participant)
    home_norm = _norm(home_name)
    away_norm = _norm(away_name)

    if participant_norm and participant_norm == home_norm:
        return Scope.HOME
    if participant_norm and participant_norm == away_norm:
        return Scope.AWAY
    if home_norm and home_norm in text:
        return Scope.HOME
    if away_norm and away_norm in text:
        return Scope.AWAY

    if participant and family in {
        Family.GOALSCORER,
        Family.ASSISTS,
        Family.SHOTS_ON_TARGET,
        Family.SHOTS,
        Family.CARDS,
        Family.FOULS,
    }:
        return Scope.PLAYER
    if participant and family == Family.COMBO and any(
        token in text for token in ("asistencia", "assist", "marcara", "goleador", "jugador")
    ):
        return Scope.PLAYER
    if any(token in text for token in ("player", "goalscorer", "scorer", "assist", "shots on target", "player shots", "jugador")):
        return Scope.PLAYER
    if any(token in text for token in ("home team", "home corners", "total - home", "local")):
        return Scope.HOME
    if any(token in text for token in ("away team", "away corners", "total - away", "visitante")):
        return Scope.AWAY
    if family in {
        Family.WINNER,
        Family.DOUBLE_CHANCE,
        Family.BTTS,
        Family.CORRECT_SCORE,
        Family.HANDICAP,
        Family.COMBO,
    }:
        return Scope.MATCH
    if text:
        return Scope.MATCH
    return Scope.UNKNOWN


def _infer_selection(outcome_label: str, participant: str, home_name: str, away_name: str) -> Selection:
    label = _norm(outcome_label)
    if not label:
        return Selection.UNKNOWN

    over_under = re.match(r"^(over|under|mas de|menos de)\s+\d+(?:\.\d+)?$", label)
    if over_under:
        return Selection.OVER if over_under.group(1) in {"over", "mas de"} else Selection.UNDER
    if label == "mas de":
        return Selection.OVER
    if label == "menos de":
        return Selection.UNDER

    if label in {"yes", "si"}:
        return Selection.YES
    if label == "no":
        return Selection.NO

    compact = label.replace(" ", "")
    if compact in {"1", "home"}:
        return Selection.HOME
    if compact in {"x", "draw"}:
        return Selection.DRAW
    if compact in {"2", "away"}:
        return Selection.AWAY
    if compact in {"1x", "home/draw"}:
        return Selection.HOME_DRAW
    if compact in {"12", "home/away"}:
        return Selection.HOME_AWAY
    if compact in {"x2", "draw/away"}:
        return Selection.DRAW_AWAY

    if re.match(r"^\d+\s*-\s*\d+$", label):
        return Selection.EXACT
    if re.match(r"^\d+\+$", label) or re.match(r"^\d+\s*or\s*\d+$", label) or re.match(r"^\d+\s*-\s*\d+$", label):
        return Selection.RANGE

    home_norm = _norm(home_name)
    away_norm = _norm(away_name)
    part_norm = _norm(participant)
    if label == home_norm or part_norm == home_norm:
        return Selection.HOME
    if label == away_norm or part_norm == away_norm:
        return Selection.AWAY

    return Selection.OTHER


def _entity_name(scope: Scope, participant: str, home_name: str, away_name: str) -> str:
    if scope == Scope.PLAYER:
        return _clean_text(participant) or "Jugador"
    if scope == Scope.HOME:
        return home_name
    if scope == Scope.AWAY:
        return away_name
    if scope == Scope.MATCH:
        return "Partido"
    return _clean_text(participant)


def _entity_type(scope: Scope) -> EntityType:
    if scope == Scope.PLAYER:
        return EntityType.PLAYER
    if scope in {Scope.HOME, Scope.AWAY}:
        return EntityType.TEAM
    if scope == Scope.MATCH:
        return EntityType.MATCH
    return EntityType.UNKNOWN


def _infer_market_bucket(
    offer_name: str,
    offer_label: str,
    criterion_label: str,
    outcome_label: str,
    family: Family,
    scope: Scope,
    period: Period,
) -> str:
    text = _norm(offer_name, offer_label, criterion_label, outcome_label)
    header_text = _norm(offer_name, offer_label, criterion_label)
    compact_outcome = _norm(outcome_label)

    if _has_htft_marker(text):
        return "result_ht_ft"
    if period in {Period.FIRST_HALF, Period.SECOND_HALF} and compact_outcome in {"1", "x", "2"} and _is_plain_period_result_header(header_text):
        return "result_period_winner"
    if "resultado final" in text or "match winner" in text:
        return "result_1x2"
    if "double chance" in text or "doble oportunidad" in text:
        return "result_double_chance"
    if "apuesta sin empate" in text or "draw no bet" in text:
        return "result_draw_no_bet"
    if "equipo que se clasificara" in text or "to qualify" in text:
        return "result_to_qualify"
    if family == Family.WINNER and (
        text == "descanso"
        or "ganador del periodo" in text
        or "period winner" in text
        or (period in {Period.FIRST_HALF, Period.SECOND_HALF} and "winner" in text)
    ):
        return "result_period_winner"
    if "gana al menos una mitad" in text:
        return "result_win_either_half"

    if family == Family.CORRECT_SCORE:
        return "score_correct"
    if family == Family.DOUBLE_CHANCE:
        return "result_double_chance"
    if family == Family.WINNER:
        return "result_1x2"

    if family == Family.BTTS:
        return "goals_btts"
    if family == Family.GOALS:
        if "total asiatico" in text:
            return "goals_asian_total"
        if scope in {Scope.HOME, Scope.AWAY}:
            return "goals_team_total"
        return "goals_match_total"

    if family == Family.CORNERS:
        if "handicap" in text:
            return "corners_handicap"
        if "siguiente tiro de esquina" in text:
            return "corners_next"
        if (
            "mas tiros de esquina" in text
            or "mayor numero de tiros de esquina" in text
            or "mas corners" in text
            or "primero en alcanzar" in text
        ):
            return "corners_most"
        if scope in {Scope.HOME, Scope.AWAY}:
            return "corners_team_total"
        return "corners_match_total"

    if family == Family.CARDS:
        if "tarjeta roja" in text:
            return "cards_player_red" if scope == Scope.PLAYER else "cards_red"
        if "recibira una tarjeta" in text:
            return "cards_player"
        if "handicap" in text:
            return "cards_handicap"
        if "mas tarjetas" in text or "mayor numero de tarjetas" in text:
            return "cards_most"
        if scope in {Scope.HOME, Scope.AWAY}:
            return "cards_team_total"
        return "cards_match_total"

    if family == Family.SHOTS_ON_TARGET:
        if "mas tiros a puerta" in text:
            return "shots_on_target_most"
        if "numero total de tiros a puerta por parte de" in text and scope in {Scope.HOME, Scope.AWAY}:
            return "team_shots_on_target_total"
        if scope == Scope.PLAYER:
            return "player_shots_on_target"
        return "shots_on_target_total"

    if family == Family.SHOTS:
        if "paradas del portero" in text:
            return "goalkeeper_saves"
        if "mas tiros" in text or "mayor numero de tiros" in text:
            return "shots_most"
        if "numero total de tiros por parte de" in text and scope in {Scope.HOME, Scope.AWAY}:
            return "team_shots_total"
        if scope == Scope.PLAYER:
            return "player_shots_total"
        return "shots_total"

    if family == Family.GOALSCORER:
        if "marcara o dara una asistencia" in text or "marcara o asistira" in text:
            return "combo_goal_or_assist"
        if "marca al menos" in text:
            return "player_to_score"
        if "marcara de cabeza" in text:
            return "player_to_score_header"
        if "marcara desde fuera el area" in text:
            return "player_to_score_outside_box"
        return "player_to_score"

    if family == Family.ASSISTS:
        return "player_assist"

    if family == Family.HANDICAP:
        if "asiatico" in text:
            return "match_handicap_asian"
        return "match_handicap"

    if family == Family.FOULS:
        if scope in {Scope.HOME, Scope.AWAY}:
            return "team_fouls_total"
        return "fouls_total"

    if family == Family.OFFSIDES:
        if scope in {Scope.HOME, Scope.AWAY}:
            return "team_offsides_total"
        return "offsides_total"

    if family == Family.COMBO:
        if "ambos equipos marcan" in text and ("victoria de" in text or "gana" in text):
            return "combo_win_btts"
        if "marcara o dara una asistencia" in text or "marcara o asistira" in text or "player to score or assist" in text:
            return "combo_goal_or_assist"
        return "combo_misc"

    if "penalti senalado" in text:
        return "special_penalty_awarded"
    if "marca de penalti" in text:
        return "special_team_penalty_goal"
    if "al palo durante el partido" in text:
        return "special_hit_woodwork"

    if family == Family.SPECIAL:
        return "special_misc"
    if family == Family.UNKNOWN:
        return "unknown"
    return f"{family.value}_misc"


def flatten_betplay_offers(
    source_layer: str,
    event_id: Any,
    offers: list[dict[str, Any]],
    home_name: str,
    away_name: str,
    line_extractor,
) -> list[BetplayCatalogRow]:
    rows: list[BetplayCatalogRow] = []
    for offer in offers or []:
        offer_type = offer.get("betOfferType", {}) or {}
        criterion = offer.get("criterion", {}) or {}
        outcomes = offer.get("outcomes", []) or []

        offer_id = _clean_text(_pick_first(offer, "id", "betOfferId"))
        criterion_id = _clean_text(_pick_first(criterion, "id"))
        offer_label = _clean_text(_pick_first(offer_type, "label", "englishLabel"))
        offer_name = _clean_text(_pick_first(offer_type, "englishLabel", "label"))
        criterion_label = _clean_text(_pick_first(criterion, "label", "englishLabel"))

        for outcome in outcomes:
            outcome_id = _clean_text(_pick_first(outcome, "id", "outcomeId"))
            outcome_label = _clean_text(_pick_first(outcome, "label", "englishLabel"))
            participant = _clean_text(_pick_first(outcome, "participant", "participantName"))
            family = _infer_family(offer_name, offer_label, criterion_label, outcome_label)
            scope = _infer_scope(offer_name, offer_label, criterion_label, participant, home_name, away_name, family)
            period = _infer_period(offer_name, offer_label, criterion_label)
            line = line_extractor(offer, outcome)
            line_guess = "" if line is None else str(line).rstrip("0").rstrip(".")

            rows.append(
                BetplayCatalogRow(
                    market_uid=f"{_clean_text(event_id)}:{source_layer}:{offer_id}:{criterion_id}:{outcome_id}",
                    source_layer=source_layer,
                    event_id=_clean_text(event_id),
                    offer_id=offer_id,
                    criterion_id=criterion_id,
                    outcome_id=outcome_id,
                    offer_label=offer_label,
                    offer_name=offer_name,
                    criterion_label=criterion_label,
                    outcome_label=outcome_label,
                    participant=participant,
                    odds_decimal=_to_decimal(outcome.get("odds")),
                    line_guess=line_guess,
                    cashout_available=_clean_text(
                        _pick_first(outcome, "cashOutAvailable", "cashoutAvailable", "cashOut", "cashout")
                    ),
                    suspended=_clean_text(_pick_first(outcome, "suspended", "isSuspended")),
                    family=family,
                    scope=scope,
                    period=period,
                    entity_type=_entity_type(scope),
                    entity_name=_entity_name(scope, participant, home_name, away_name),
                    selection=_infer_selection(outcome_label, participant, home_name, away_name),
                    market_bucket=_infer_market_bucket(
                        offer_name,
                        offer_label,
                        criterion_label,
                        outcome_label,
                        family,
                        scope,
                        period,
                    ),
                    is_combo=_is_combo_market(offer_name, offer_label, criterion_label, outcome_label),
                    duplicate_multilayer=False,
                )
            )
    return rows


def mark_multilayer_duplicates(rows: list[BetplayCatalogRow]) -> list[BetplayCatalogRow]:
    grouped_layers: dict[tuple[str, str, str, str, str, str], set[str]] = defaultdict(set)
    for row in rows:
        key = (
            row.event_id,
            row.offer_id,
            row.criterion_id,
            row.outcome_id,
            row.outcome_label,
            row.participant,
        )
        grouped_layers[key].add(row.source_layer)

    for row in rows:
        key = (
            row.event_id,
            row.offer_id,
            row.criterion_id,
            row.outcome_id,
            row.outcome_label,
            row.participant,
        )
        row.duplicate_multilayer = len(grouped_layers[key]) > 1
    return rows
