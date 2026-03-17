from __future__ import annotations

import sys
from time import perf_counter
from typing import Any

from bot_champions.analysis.candidate_board import build_candidate_board
from bot_champions.core.config import SCRIPTS_DIR
from bot_champions.core.models import BetplayCatalogRow, CandidateBoard
from bot_champions.parsers.betplay_catalog_parser import flatten_betplay_offers, mark_multilayer_duplicates
from bot_champions.utils.trace import trace, trace_elapsed


if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ai_engine import (  # type: ignore  # noqa: E402
    BETPLAY_EVENT_ENDPOINTS,
    _betplay_extract_line,
    _betplay_find_best_event,
    _betplay_find_betoffers_root,
    _betplay_get_json,
)


def _fetch_deep_offers(event_id: Any) -> list[dict[str, Any]]:
    started = perf_counter()
    offers_deep: list[dict[str, Any]] = []
    if not event_id:
        return offers_deep
    for path_tpl in BETPLAY_EVENT_ENDPOINTS:
        data = _betplay_get_json(path_tpl.format(event_id=event_id))
        if not data:
            continue
        found = _betplay_find_betoffers_root(data)
        if found:
            offers_deep.extend(found)
    trace_elapsed("BetPlay deep offers", started, f"event_id={event_id} | offers={len(offers_deep)}")
    return offers_deep


def get_raw_betplay_payload(home_name: str, away_name: str, league_name: str) -> dict[str, Any]:
    started = perf_counter()
    trace(f"BetPlay event match | {home_name} vs {away_name} | league={league_name}")
    item, offers = _betplay_find_best_event(home_name, away_name, league_name)
    payload: dict[str, Any] = {
        "event": item or {},
        "offers_root": offers or [],
        "offers_deep": [],
    }
    if not item:
        trace_elapsed("BetPlay payload", started, "event_not_found")
        return payload

    event = item.get("event", {}) if isinstance(item, dict) else {}
    event_id = event.get("id")
    if not event_id:
        trace_elapsed("BetPlay payload", started, "event_without_id")
        return payload

    payload["offers_deep"] = _fetch_deep_offers(event_id)
    trace_elapsed(
        "BetPlay payload",
        started,
        f"event_id={event_id} | root={len(payload['offers_root'])} | deep={len(payload['offers_deep'])}",
    )
    return payload


def get_betplay_catalog_rows(home_name: str, away_name: str, league_name: str) -> tuple[dict[str, Any], list[BetplayCatalogRow]]:
    started = perf_counter()
    payload = get_raw_betplay_payload(home_name, away_name, league_name)
    item = payload.get("event", {}) if isinstance(payload, dict) else {}
    event = item.get("event", {}) if isinstance(item, dict) else {}
    if not event:
        trace_elapsed("BetPlay catalog rows", started, "event_not_found")
        return payload, []

    resolved_home = event.get("homeName") or home_name
    resolved_away = event.get("awayName") or away_name
    event_id = event.get("id")
    root_rows = flatten_betplay_offers(
        "root",
        event_id,
        payload.get("offers_root", []) or [],
        resolved_home,
        resolved_away,
        _betplay_extract_line,
    )
    deep_rows = flatten_betplay_offers(
        "deep",
        event_id,
        payload.get("offers_deep", []) or [],
        resolved_home,
        resolved_away,
        _betplay_extract_line,
    )
    rows = mark_multilayer_duplicates(root_rows + deep_rows)
    trace_elapsed("BetPlay catalog rows", started, f"rows={len(rows)}")
    return payload, rows


def get_candidate_board_for_match(
    home_name: str,
    away_name: str,
    league_name: str,
    min_odds: float,
) -> tuple[dict[str, Any], CandidateBoard | None]:
    started = perf_counter()
    payload, rows = get_betplay_catalog_rows(home_name, away_name, league_name)
    if not rows:
        trace_elapsed("BetPlay candidate board", started, "rows=0")
        return payload, None

    event = ((payload.get("event", {}) if isinstance(payload, dict) else {}) or {}).get("event", {}) or {}
    resolved_home = event.get("homeName") or home_name
    resolved_away = event.get("awayName") or away_name
    board = build_candidate_board(rows, resolved_home, resolved_away, min_odds)
    trace_elapsed(
        "BetPlay candidate board",
        started,
        f"catalog={len(rows)} | eligible={board.eligible_rows} | unique={len(board.unique_candidates)}",
    )
    return payload, board
