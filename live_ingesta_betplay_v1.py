"""
live_ingesta_betplay_v1.py

Objetivo:
- Traer eventos y betOffers reales desde BetPlay/Kambi
- Sin análisis
- Sin Pinnacle
- Sin lógica de trading
- Dejar una salida limpia para la capa live

Salida:
- salidas/live/live_betplay_raw.json
- salidas/live/live_betplay_ingesta.json
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

KAMBI_BASE = "https://us1.offering-api.kambicdn.com/offering/v2018/betplay"
KAMBI_HEADERS = {
    "origin": "https://betplay.com.co",
    "referer": "https://betplay.com.co/",
    "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15",
    "accept": "*/*",
}

OUT_DIR = Path("salidas/live")
OUT_DIR.mkdir(parents=True, exist_ok=True)

RAW_PATH = OUT_DIR / "live_betplay_raw.json"
INGESTA_PATH = OUT_DIR / "live_betplay_ingesta.json"


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _extract_line(value: str) -> Optional[float]:
    if not value:
        return None
    text = value.replace(",", ".")
    m = re.search(r'([+-]?\d+(?:\.\d+)?)', text)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def _extract_event_record(item: dict) -> dict:
    evento = item.get("event", {}) or {}
    return {
        "event_id": evento.get("id"),
        "home": _clean_text(evento.get("homeName")),
        "away": _clean_text(evento.get("awayName")),
        "liga": _clean_text(evento.get("group")),
        "start": evento.get("start"),
        "event_name": _clean_text(evento.get("name")),
    }


def obtener_eventos_betplay() -> dict:
    url = f"{KAMBI_BASE}/listView/football/all/all/all.json"
    params = {
        "lang": "es_CO",
        "market": "CO",
        "ncid": int(time.time() * 1000),
    }
    r = requests.get(url, headers=KAMBI_HEADERS, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def parsear_betoffers(data: dict) -> List[Dict[str, Any]]:
    salida: List[Dict[str, Any]] = []

    for item in data.get("events", []):
        ev = _extract_event_record(item)
        betoffers = item.get("betOffers", []) or []
        if not ev["event_id"] or not betoffers:
            continue

        for offer in betoffers:
            bet_offer_id = offer.get("id")
            offer_type = offer.get("betOfferType", {}) or {}

            market_english = _clean_text(offer_type.get("englishLabel"))
            market_label = _clean_text(offer.get("criterion", {}).get("label")) or _clean_text(offer_type.get("label"))
            offer_status = _clean_text(offer.get("status"))

            for outcome in offer.get("outcomes", []) or []:
                odds_raw = outcome.get("odds", 0)
                odds = (odds_raw or 0) / 1000 if odds_raw is not None else None

                label = _clean_text(outcome.get("label"))
                line = (
                    _extract_line(label)
                    or _extract_line(market_label)
                    or _extract_line(_clean_text(outcome.get("participant")))
                )

                salida.append({
                    **ev,
                    "bet_offer_id": bet_offer_id,
                    "market_english": market_english,
                    "market_label": market_label,
                    "offer_status": offer_status,
                    "outcome_id": outcome.get("id"),
                    "outcome_label": label,
                    "outcome_status": _clean_text(outcome.get("status")),
                    "odds": odds,
                    "line": line,
                    "is_suspended": _clean_text(outcome.get("status")).upper() not in {"OPEN", "ACTIVE", ""},
                    "raw_outcome": outcome,
                })

    return salida


def main() -> None:
    data = obtener_eventos_betplay()
    RAW_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    ingesta = parsear_betoffers(data)
    INGESTA_PATH.write_text(json.dumps(ingesta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Eventos crudos guardados: {RAW_PATH}")
    print(f"Mercados parseados: {len(ingesta):,}")
    print(f"Ingesta guardada: {INGESTA_PATH}")


if __name__ == "__main__":
    main()
