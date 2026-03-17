from __future__ import annotations

import sys
from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any

from bot_champions.core.config import CHAMPIONS_LEAGUE_ID, SCRIPTS_DIR


if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sportmonks  # type: ignore  # noqa: E402


def _cache_dir() -> Path:
    return Path(SCRIPTS_DIR) / "cache_sm"


def _read_latest_json(pattern: str) -> Any:
    files = sorted(_cache_dir().glob(pattern))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def list_champions_matches(day_key: str) -> list[dict[str, Any]]:
    delta = 1 if day_key == "manana" else 0
    target_date = (date.today() + timedelta(days=delta)).isoformat()
    if hasattr(sportmonks, "_obtener_partidos_local"):
        matches = sportmonks._obtener_partidos_local(target_date)
    elif day_key == "manana":
        matches = sportmonks.obtener_partidos_manana()
    else:
        matches = sportmonks.obtener_partidos_hoy()

    filtered = []
    for item in matches:
        if int(item.get("league_id") or 0) != CHAMPIONS_LEAGUE_ID:
            continue
        enriched = dict(item)
        enriched.setdefault("fecha", target_date)
        if not enriched.get("starting_at") and enriched.get("hora"):
            enriched["starting_at"] = f"{target_date}T{enriched['hora']}:00"
        filtered.append(enriched)
    filtered.sort(key=lambda item: (item.get("hora", "99:99"), item.get("home_name", "")))
    return filtered


def find_match_locally(fixture_id: int) -> dict[str, Any]:
    for day_key in ("hoy", "manana"):
        for item in list_champions_matches(day_key):
            if int(item.get("fixture_id") or 0) == int(fixture_id):
                return item
    return {}


def get_match_detail(fixture_id: int) -> dict[str, Any]:
    return sportmonks.obtener_detalle_fixture(fixture_id) or {}


def get_match_odds_raw(fixture_id: int) -> dict[str, Any]:
    data = sportmonks.obtener_odds(fixture_id) or {}
    if data.get("odds"):
        return data

    payload = _read_latest_json(f"odds_{fixture_id}_*.json")
    if payload is not None:
        return {"odds": payload if isinstance(payload, list) else payload.get("odds", []), "tipo": "cache", "aviso": "odds cache fallback"}

    return data


def get_fotmob_context(home_name: str, away_name: str, date_iso: str) -> dict[str, Any]:
    return sportmonks.obtener_contexto_fotmob(home_name, away_name, date_iso) or {}


def get_recent_form(team_id: int, limit: int = 5) -> list[dict[str, Any]]:
    form = sportmonks.obtener_forma_equipo(team_id, limit) or []
    if form:
        return form
    payload = _read_latest_json(f"forma_{team_id}_*.json")
    if isinstance(payload, list):
        return payload[:limit]
    return []


def get_h2h(team1_id: int, team2_id: int, limit: int = 5) -> list[dict[str, Any]]:
    h2h = sportmonks.obtener_h2h(team1_id, team2_id, limit) or []
    if h2h:
        return h2h
    payload = _read_latest_json(f"h2h_{min(team1_id, team2_id)}_{max(team1_id, team2_id)}_*.json")
    if isinstance(payload, list):
        return payload[:limit]
    return []


def get_sidelined(fixture_id: int) -> list[dict[str, Any]]:
    return sportmonks.obtener_sidelined(fixture_id) or []


def get_team_averages(team_id: int, limit: int = 10) -> dict[str, Any]:
    avg = sportmonks.calcular_promedios_equipo(team_id, limit) or {}
    if avg:
        return avg
    payload = _read_latest_json(f"promedios_{team_id}_*.json")
    if isinstance(payload, dict):
        return payload
    return {}


def get_prediction_snapshot(fixture_id: int) -> dict[str, Any]:
    payload = _read_latest_json(f"pred_{fixture_id}_*.json")
    return payload if isinstance(payload, dict) else {}


def get_team_players(team_id: int, season_id: int, league_id: int) -> list[dict[str, Any]]:
    players = sportmonks.obtener_jugadores_equipo(team_id, season_id, league_id) or []
    return players if isinstance(players, list) else []
