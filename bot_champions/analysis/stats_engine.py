from __future__ import annotations

from datetime import datetime
from typing import Any

from bot_champions.core.models import HardContext, MatchContextPack, SportingContext, TacticalContext


def _safe_date(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def calculate_rest_days(form: list[dict[str, Any]], kickoff_iso: str) -> int | None:
    kickoff_dt = _safe_date(kickoff_iso)
    if not kickoff_dt:
        return None
    dates = []
    for item in form:
        dt = _safe_date(str(item.get("fecha", "")))
        if dt:
            dates.append(dt)
    if not dates:
        return None
    latest = max(dates)
    return max((kickoff_dt.date() - latest.date()).days, 0)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _infer_leg_label(stage: str, has_previous_leg: bool) -> str:
    stage_l = stage.lower().strip()
    if not stage_l:
        return "Serie sin fase detectada"
    if any(token in stage_l for token in ("round of 16", "quarter", "semi", "play-off", "playoff", "knockout", "octavos", "cuartos", "semif")):
        return "Vuelta" if has_previous_leg else "Ida o llave sin ida detectada"
    return stage


def _find_previous_leg(
    h2h: list[dict[str, Any]],
    kickoff_iso: str,
    stage: str,
    home_name: str,
    away_name: str,
) -> dict[str, Any] | None:
    kickoff_dt = _safe_date(kickoff_iso)
    if not kickoff_dt:
        return None

    stage_l = stage.lower().strip()
    candidates: list[tuple[datetime, dict[str, Any]]] = []
    for item in h2h:
        fixture = item.get("fixture", {}) or {}
        league = item.get("league", {}) or {}
        teams = item.get("teams", {}) or {}
        item_dt = _safe_date(str(fixture.get("date", "")))
        if not item_dt or item_dt.date() >= kickoff_dt.date():
            continue
        if int(league.get("id") or 0) != 2:
            continue

        item_stage = str(league.get("round", "")).lower().strip()
        if stage_l and item_stage and item_stage != stage_l:
            continue

        home_prev = str((teams.get("home", {}) or {}).get("name", ""))
        away_prev = str((teams.get("away", {}) or {}).get("name", ""))
        pair_names = {home_prev.lower(), away_prev.lower()}
        if {home_name.lower(), away_name.lower()} != pair_names:
            continue

        days_gap = (kickoff_dt.date() - item_dt.date()).days
        if days_gap < 0 or days_gap > 21:
            continue
        candidates.append((item_dt, item))

    if not candidates:
        return None
    candidates.sort(key=lambda entry: entry[0], reverse=True)
    return candidates[0][1]


def _aggregate_for_current_fixture(previous_leg: dict[str, Any], home_name: str, away_name: str) -> tuple[int | None, int | None]:
    teams = previous_leg.get("teams", {}) or {}
    goals = previous_leg.get("goals", {}) or {}

    prev_home = str((teams.get("home", {}) or {}).get("name", ""))
    prev_away = str((teams.get("away", {}) or {}).get("name", ""))
    prev_home_goals = goals.get("home")
    prev_away_goals = goals.get("away")

    if prev_home_goals is None or prev_away_goals is None:
        return None, None

    agg_home = prev_home_goals if prev_home.lower() == home_name.lower() else prev_away_goals
    agg_away = prev_home_goals if prev_home.lower() == away_name.lower() else prev_away_goals
    return int(agg_home), int(agg_away)


def _form_score(form: list[dict[str, Any]]) -> int:
    weights = {"W": 3, "D": 1, "L": 0}
    return sum(weights.get(str(item.get("resultado", "")).upper(), 0) for item in form[:5])


def _build_tactical_context(
    detail: dict[str, Any],
    h2h: list[dict[str, Any]],
    home_name: str,
    away_name: str,
    kickoff_iso: str,
    rest_days_home: int | None,
    rest_days_away: int | None,
    form_home: list[dict[str, Any]],
    form_away: list[dict[str, Any]],
    avg_home: dict[str, Any],
    avg_away: dict[str, Any],
) -> TacticalContext:
    stage = str(detail.get("round_id") or "").strip()
    previous_leg = _find_previous_leg(h2h, kickoff_iso, stage, home_name, away_name)
    if not stage and previous_leg:
        stage = str(((previous_leg.get("league", {}) or {}).get("round")) or "").strip()
    leg = _infer_leg_label(stage, has_previous_leg=previous_leg is not None)
    aggregate_score = ""
    pressure_side = ""
    rest_edge = ""
    tactical_signal = ""
    notes: list[str] = []

    if previous_leg:
        agg_home, agg_away = _aggregate_for_current_fixture(previous_leg, home_name, away_name)
        if agg_home is not None and agg_away is not None:
            aggregate_score = f"{home_name} {agg_home}-{agg_away} {away_name}"
            if agg_home < agg_away:
                diff = agg_away - agg_home
                pressure_side = home_name
                tactical_signal = "local obligado a remontar"
                notes.append(f"{home_name} llega a la vuelta obligado a remontar {diff} gol(es).")
                if diff >= 2:
                    notes.append(f"{away_name} puede proteger ventaja y bajar el ritmo si el partido se le acomoda.")
            elif agg_away < agg_home:
                diff = agg_home - agg_away
                pressure_side = away_name
                tactical_signal = "visitante obligado a remontar"
                notes.append(f"{away_name} llega obligado a remontar {diff} gol(es).")
                if diff >= 2:
                    notes.append(f"{home_name} tiene margen para priorizar control sobre intercambio.")
            else:
                pressure_side = "ambos"
                tactical_signal = "serie abierta"
                notes.append("La serie aparece igualada; ambos conservan incentivo real para atacar.")

    if rest_days_home is not None and rest_days_away is not None:
        diff = rest_days_home - rest_days_away
        if abs(diff) >= 2:
            better_rest = home_name if diff > 0 else away_name
            gap = abs(diff)
            rest_edge = better_rest
            notes.append(f"{better_rest} llega con {gap} dia(s) mas de descanso.")

    form_gap = _form_score(form_home) - _form_score(form_away)
    if abs(form_gap) >= 4:
        stronger = home_name if form_gap > 0 else away_name
        notes.append(f"La forma reciente favorece a {stronger} en esta ventana corta.")

    shots_home = _safe_float(avg_home.get("disparos_arco_avg"))
    shots_away = _safe_float(avg_away.get("disparos_arco_avg"))
    corners_home = _safe_float(avg_home.get("corners_total_avg"))
    corners_away = _safe_float(avg_away.get("corners_total_avg"))

    if not tactical_signal:
        total_shots = (shots_home or 0.0) + (shots_away or 0.0)
        total_corners = (corners_home or 0.0) + (corners_away or 0.0)
        if total_shots >= 4.5 or total_corners >= 10.5:
            tactical_signal = "ritmo con volumen"
            notes.append("Los promedios base sugieren un partido con volumen suficiente para no ser pasivo.")
        else:
            tactical_signal = "ritmo mas contenido"
            notes.append("Los promedios base apuntan a un guion mas controlado que explosivo.")

    return TacticalContext(
        leg=leg,
        aggregate_score=aggregate_score,
        pressure_side=pressure_side,
        rest_edge=rest_edge,
        tactical_signal=tactical_signal,
        notes=notes[:5],
    )


def build_context_pack(
    fixture_id: int,
    detail: dict[str, Any],
    fotmob_ctx: dict[str, Any],
    form_home: list[dict[str, Any]],
    form_away: list[dict[str, Any]],
    h2h: list[dict[str, Any]],
    avg_home: dict[str, Any],
    avg_away: dict[str, Any],
) -> MatchContextPack:
    home_name = detail.get("home_name", "")
    away_name = detail.get("away_name", "")
    kickoff_iso = detail.get("starting_at") or detail.get("fecha") or ""
    unavailable_by_team = fotmob_ctx.get("unavailable_by_team", {}) or {}
    fallback_stage = ""
    if h2h:
        fallback_stage = str((((h2h[0].get("league", {}) or {}).get("round")) or "")).strip()
    stage = str(detail.get("round_id") or fallback_stage or "")

    hard_context = HardContext(
        tournament=detail.get("liga_nombre", ""),
        stage=stage,
        kickoff=str(kickoff_iso),
        venue=detail.get("venue", "") or fotmob_ctx.get("venue", ""),
        referee=detail.get("referee", ""),
        rest_days_home=calculate_rest_days(form_home, str(kickoff_iso)),
        rest_days_away=calculate_rest_days(form_away, str(kickoff_iso)),
    )

    sporting_context = SportingContext(
        form_home=[item.get("resultado", "") for item in form_home[:5]],
        form_away=[item.get("resultado", "") for item in form_away[:5]],
        h2h_recent=[
            f"{item.get('teams', {}).get('home', {}).get('name', '?')} "
            f"{item.get('goals', {}).get('home', '?')}-"
            f"{item.get('goals', {}).get('away', '?')} "
            f"{item.get('teams', {}).get('away', {}).get('name', '?')}"
            for item in h2h[:3]
        ],
        missing_home=unavailable_by_team.get(home_name, [])[:6],
        missing_away=unavailable_by_team.get(away_name, [])[:6],
        shots_on_target_avg_home=avg_home.get("disparos_arco_avg"),
        shots_on_target_avg_away=avg_away.get("disparos_arco_avg"),
        corners_avg_home=avg_home.get("corners_total_avg"),
        corners_avg_away=avg_away.get("corners_total_avg"),
        cards_avg_home=avg_home.get("tarjetas_avg"),
        cards_avg_away=avg_away.get("tarjetas_avg"),
    )

    tactical_context = _build_tactical_context(
        detail=detail,
        h2h=h2h,
        home_name=home_name,
        away_name=away_name,
        kickoff_iso=str(kickoff_iso),
        rest_days_home=hard_context.rest_days_home,
        rest_days_away=hard_context.rest_days_away,
        form_home=form_home,
        form_away=form_away,
        avg_home=avg_home,
        avg_away=avg_away,
    )

    return MatchContextPack(
        fixture_id=fixture_id,
        home_name=home_name,
        away_name=away_name,
        hard_context=hard_context,
        sporting_context=sporting_context,
        tactical_context=tactical_context,
    )
