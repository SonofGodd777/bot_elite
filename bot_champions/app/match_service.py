from __future__ import annotations

import asyncio
from time import perf_counter
from typing import Any

from bot_champions.analysis.data_history_engine import enrich_candidate_board_with_history
from bot_champions.analysis.stats_engine import build_context_pack
from bot_champions.core.config import JUDGE_MIN_ODDS
from bot_champions.core.models import MatchLabBundle
from bot_champions.parsers.market_parser import parse_api_football_markets
from bot_champions.providers.api_football_provider import (
    find_match_locally,
    get_fotmob_context,
    get_h2h,
    get_match_detail,
    get_match_odds_raw,
    get_prediction_snapshot,
    get_recent_form,
    get_team_averages,
    list_champions_matches,
)
from bot_champions.providers.betplay_provider import get_candidate_board_for_match
from bot_champions.utils.trace import trace, trace_elapsed


def list_matches(day_key: str) -> list[dict[str, Any]]:
    return list_champions_matches(day_key)


def find_match(matches: list[dict[str, Any]], fixture_id: int) -> dict[str, Any] | None:
    for match in matches:
        if int(match.get("fixture_id") or 0) == int(fixture_id):
            return match
    return None


def _fallback_detail(fixture_id: int, seed_match: dict[str, Any] | None = None) -> dict[str, Any]:
    base = seed_match or find_match_locally(fixture_id)
    pred = get_prediction_snapshot(fixture_id)
    pred_home = (pred.get("teams", {}) or {}).get("home", {}) or {}
    pred_away = (pred.get("teams", {}) or {}).get("away", {}) or {}
    pred_h2h = (pred.get("h2h") or [{}])[0] if isinstance(pred.get("h2h"), list) and pred.get("h2h") else {}
    pred_round = str((((pred_h2h.get("league", {}) or {}).get("round")) or "")).strip()
    if not base:
        if not pred:
            return {}
        return {
            "fixture_id": fixture_id,
            "home_name": pred_home.get("name", ""),
            "away_name": pred_away.get("name", ""),
            "liga_nombre": ((pred.get("league", {}) or {}).get("name", "Champions League")),
            "hora": "--:--",
            "estado": "",
            "fecha": "",
            "starting_at": "",
            "venue": "",
            "referee": "",
            "home_id": int(pred_home.get("id") or 0),
            "away_id": int(pred_away.get("id") or 0),
            "round_id": pred_round,
        }
    return {
        "fixture_id": fixture_id,
        "home_name": base.get("home_name", "") or pred_home.get("name", ""),
        "away_name": base.get("away_name", "") or pred_away.get("name", ""),
        "liga_nombre": base.get("liga_nombre", "Champions League") or ((pred.get("league", {}) or {}).get("name", "Champions League")),
        "hora": base.get("hora", "--:--"),
        "estado": base.get("estado", ""),
        "fecha": base.get("fecha", ""),
        "starting_at": base.get("starting_at", ""),
        "venue": base.get("venue", ""),
        "referee": base.get("referee", ""),
        "home_id": int(base.get("home_id") or pred_home.get("id") or 0),
        "away_id": int(base.get("away_id") or pred_away.get("id") or 0),
        "round_id": base.get("round_id", "") or pred_round,
    }


async def _timed_thread_call(label: str, func, *args, extra_builder=None):
    started = perf_counter()
    result = await asyncio.to_thread(func, *args)
    extra = ""
    if callable(extra_builder):
        try:
            extra = str(extra_builder(result) or "")
        except Exception:
            extra = ""
    elif extra_builder:
        extra = str(extra_builder)
    trace_elapsed(label, started, extra)
    return result


async def _gather_bundle_inputs(
    fixture_id: int,
    detail: dict[str, Any],
) -> dict[str, Any]:
    home_name = detail.get("home_name", "")
    away_name = detail.get("away_name", "")
    kickoff_iso = detail.get("starting_at") or detail.get("fecha") or ""
    home_id = int(detail.get("home_id") or 0)
    away_id = int(detail.get("away_id") or 0)
    league_name = detail.get("liga_nombre", "Champions League")

    tasks: dict[str, asyncio.Task] = {
        "fotmob_ctx": asyncio.create_task(
            _timed_thread_call(
                "FotMob context",
                get_fotmob_context,
                home_name,
                away_name,
                str(kickoff_iso)[:10],
                extra_builder=lambda value: f"keys={len(value) if isinstance(value, dict) else 0}",
            )
        )
        if home_name and away_name
        else asyncio.create_task(asyncio.sleep(0, result={})),
        "form_home": asyncio.create_task(
            _timed_thread_call(
                "Forma local",
                get_recent_form,
                home_id,
                5,
                extra_builder=lambda value: f"rows={len(value) if isinstance(value, list) else 0}",
            )
        )
        if home_id
        else asyncio.create_task(asyncio.sleep(0, result=[])),
        "form_away": asyncio.create_task(
            _timed_thread_call(
                "Forma visitante",
                get_recent_form,
                away_id,
                5,
                extra_builder=lambda value: f"rows={len(value) if isinstance(value, list) else 0}",
            )
        )
        if away_id
        else asyncio.create_task(asyncio.sleep(0, result=[])),
        "h2h": asyncio.create_task(
            _timed_thread_call(
                "H2H",
                get_h2h,
                home_id,
                away_id,
                5,
                extra_builder=lambda value: f"rows={len(value) if isinstance(value, list) else 0}",
            )
        )
        if home_id and away_id
        else asyncio.create_task(asyncio.sleep(0, result=[])),
        "avg_home": asyncio.create_task(
            _timed_thread_call(
                "Promedios local",
                get_team_averages,
                home_id,
                10,
                extra_builder=lambda value: f"keys={len(value) if isinstance(value, dict) else 0}",
            )
        )
        if home_id
        else asyncio.create_task(asyncio.sleep(0, result={})),
        "avg_away": asyncio.create_task(
            _timed_thread_call(
                "Promedios visitante",
                get_team_averages,
                away_id,
                10,
                extra_builder=lambda value: f"keys={len(value) if isinstance(value, dict) else 0}",
            )
        )
        if away_id
        else asyncio.create_task(asyncio.sleep(0, result={})),
        "raw_odds": asyncio.create_task(
            _timed_thread_call(
                "Odds API-Football",
                get_match_odds_raw,
                fixture_id,
                extra_builder=lambda value: f"items={len((value or {}).get('odds', []) or [])}",
            )
        ),
        "betplay": asyncio.create_task(
            _timed_thread_call(
                "BetPlay board fetch",
                get_candidate_board_for_match,
                home_name,
                away_name,
                league_name,
                JUDGE_MIN_ODDS,
                extra_builder=lambda value: f"has_board={'yes' if isinstance(value, tuple) and value[1] is not None else 'no'}",
            )
        ),
    }

    results = await asyncio.gather(*tasks.values())
    return dict(zip(tasks.keys(), results))


def build_match_bundle(fixture_id: int, seed_match: dict[str, Any] | None = None) -> MatchLabBundle:
    total_started = perf_counter()
    trace(f"Bundle start | fixture_id={fixture_id}")

    started = perf_counter()
    detail = get_match_detail(fixture_id)
    if not detail:
        detail = _fallback_detail(fixture_id, seed_match)
    if not detail:
        raise ValueError("No se pudo obtener el detalle del partido.")
    trace_elapsed("Detalle partido", started, f"home={detail.get('home_name', '')} | away={detail.get('away_name', '')}")

    home_name = detail.get("home_name", "")
    away_name = detail.get("away_name", "")
    started = perf_counter()
    gathered = asyncio.run(_gather_bundle_inputs(fixture_id, detail))
    trace_elapsed("Parallel data block", started)

    fotmob_ctx = gathered["fotmob_ctx"]
    form_home = gathered["form_home"]
    form_away = gathered["form_away"]
    h2h = gathered["h2h"]
    avg_home = gathered["avg_home"]
    avg_away = gathered["avg_away"]
    raw_odds = gathered["raw_odds"]
    betplay_payload, candidate_board = gathered["betplay"]

    started = perf_counter()
    picks = parse_api_football_markets(raw_odds, home_name, away_name)
    trace_elapsed("Parser API-Football", started, f"picks={len(picks)}")

    raw_goals_markets = []
    started = perf_counter()
    for item in raw_odds.get("odds", []):
        for bookmaker in item.get("bookmakers", []):
            for bet in bookmaker.get("bets", []):
                name = str(bet.get("name", ""))
                if "Goal" in name or "Total - Home" == name or "Total - Away" == name or "Both Teams" in name:
                    raw_goals_markets.append(
                        {
                            "bookmaker": bookmaker.get("name"),
                            "market_id": bet.get("id"),
                            "market_name": bet.get("name"),
                            "values": bet.get("values", []),
                        }
                    )
    trace_elapsed("Raw goals snapshot", started, f"markets={len(raw_goals_markets)}")

    started = perf_counter()
    context = build_context_pack(
        fixture_id=fixture_id,
        detail=detail,
        fotmob_ctx=fotmob_ctx,
        form_home=form_home,
        form_away=form_away,
        h2h=h2h,
        avg_home=avg_home,
        avg_away=avg_away,
    )
    trace_elapsed("Context pack", started, f"signal={context.tactical_context.tactical_signal or 'na'}")

    bundle = MatchLabBundle(
        fixture_id=fixture_id,
        home_name=home_name,
        away_name=away_name,
        league_name=detail.get("liga_nombre", "Champions League"),
        kickoff_label=f"{detail.get('hora', '--:--')} | {detail.get('estado', '')}".strip(" |"),
        context=context,
        picks=picks,
        raw_goals_markets=raw_goals_markets or (betplay_payload.get("offers_root", []) if isinstance(betplay_payload, dict) else []),
        candidate_board=candidate_board,
    )

    started = perf_counter()
    bundle.candidate_board = enrich_candidate_board_with_history(
        bundle=bundle,
        detail=detail,
        avg_home=avg_home,
        avg_away=avg_away,
    )
    supported = 0
    if bundle.candidate_board is not None:
        supported = sum(1 for item in bundle.candidate_board.unique_candidates if item.support and item.support.model_probability is not None)
    trace_elapsed("History enrich", started, f"supported={supported}")
    trace_elapsed("Bundle done", total_started, f"fixture_id={fixture_id}")
    return bundle
