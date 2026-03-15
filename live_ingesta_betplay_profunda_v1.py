"""
live_ingesta_betplay_profunda_v1.py

Objetivo:
- Ir más profundo que listView
- listView da solo la oferta principal / mercados mayores
- este script usa listView para sacar event_ids
- luego intenta varios endpoints candidatos por evento para traer más betOffers

Salida:
- salidas/live/live_betplay_profunda_raw.json
- salidas/live/live_betplay_profunda_parseada.json
- salidas/live/live_betplay_profunda_resumen.json
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

KAMBI_BASE = "https://us1.offering-api.kambicdn.com/offering/v2018/betplay"
HEADERS = {
    "origin": "https://betplay.com.co",
    "referer": "https://betplay.com.co/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "accept": "*/*",
}

OUT_DIR = Path("salidas/live")
OUT_DIR.mkdir(parents=True, exist_ok=True)

RAW_PATH = OUT_DIR / "live_betplay_profunda_raw.json"
PARSED_PATH = OUT_DIR / "live_betplay_profunda_parseada.json"
SUMMARY_PATH = OUT_DIR / "live_betplay_profunda_resumen.json"

# Mantengo varios endpoints candidatos porque BetPlay/Kambi no siempre expone igual todos los recursos
# y queremos detectar cuál devuelve más betOffers reales por evento.
EVENT_ENDPOINT_CANDIDATES = [
    "/event/{event_id}.json",
    "/betoffer/event/{event_id}.json",
    "/event/{event_id}/betoffer.json",
    "/event/{event_id}/all.json",
]

COMMON_PARAMS = {
    "lang": "es_CO",
    "market": "CO",
    "client_id": "2",
    "channel_id": "1",
    "useCombined": "true",
}

def get_json(url: str, params: Optional[dict] = None) -> Optional[dict]:
    try:
        p = dict(COMMON_PARAMS)
        if params:
            p.update(params)
        p["ncid"] = int(time.time() * 1000)
        r = requests.get(url, headers=HEADERS, params=p, timeout=25)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None

def obtener_eventos_basicos() -> dict:
    url = f"{KAMBI_BASE}/listView/football/all/all/all.json"
    data = get_json(url)
    if not data:
        raise SystemExit("❌ No se pudo obtener listView de BetPlay.")
    return data

def extract_event_ids(listview: dict) -> List[dict]:
    eventos = []
    for item in listview.get("events", []):
        ev = item.get("event", {}) or {}
        event_id = ev.get("id")
        if not event_id:
            continue
        eventos.append({
            "event_id": event_id,
            "home": str(ev.get("homeName") or "").strip(),
            "away": str(ev.get("awayName") or "").strip(),
            "liga": str(ev.get("group") or "").strip(),
            "start": ev.get("start"),
            "event_name": str(ev.get("name") or "").strip(),
            "main_betoffers_count": len(item.get("betOffers", []) or []),
        })
    return eventos

def count_betoffers(data: Any) -> int:
    c = 0
    stack = [data]
    seen = 0
    while stack and seen < 20000:
        seen += 1
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k == "betOffers" and isinstance(v, list):
                    c += len(v)
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for x in cur:
                if isinstance(x, (dict, list)):
                    stack.append(x)
    return c

def find_betoffers_root(data: Any) -> List[dict]:
    """
    Devuelve una lista plana de betOffers encontrados recursivamente.
    """
    found: List[dict] = []
    stack = [data]
    seen = 0
    while stack and seen < 30000:
        seen += 1
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k == "betOffers" and isinstance(v, list):
                    for offer in v:
                        if isinstance(offer, dict):
                            found.append(offer)
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for x in cur:
                if isinstance(x, (dict, list)):
                    stack.append(x)
    return found

def extraer_linea(texto: str) -> Optional[float]:
    if not texto:
        return None
    texto = texto.replace(",", ".")
    import re
    m = re.search(r'([+-]?\d+(?:\.\d+)?)', texto)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None

def parse_betoffer(event_meta: dict, offer: dict) -> List[dict]:
    rows = []
    offer_type = offer.get("betOfferType", {}) or {}
    criterion = offer.get("criterion", {}) or {}

    market_english = str(offer_type.get("englishLabel") or "").strip()
    market_label = str(criterion.get("label") or offer_type.get("label") or "").strip()
    offer_status = str(offer.get("status") or "").strip()

    for outcome in offer.get("outcomes", []) or []:
        label = str(outcome.get("label") or "").strip()
        participant = str(outcome.get("participant") or "").strip()

        line = None
        texto_mercado = f"{market_english} {market_label} {label} {participant}".lower()
        if any(x in texto_mercado for x in ["over", "under", "más de", "menos de", "total", "handicap", "+", "-"]):
            line = (
                extraer_linea(label)
                or extraer_linea(market_label)
                or extraer_linea(participant)
            )

        odds_raw = outcome.get("odds", 0)
        odds = (odds_raw or 0) / 1000 if odds_raw is not None else None

        rows.append({
            **event_meta,
            "bet_offer_id": offer.get("id"),
            "market_english": market_english,
            "market_label": market_label,
            "offer_status": offer_status,
            "outcome_id": outcome.get("id"),
            "outcome_label": label,
            "participant": participant,
            "outcome_status": str(outcome.get("status") or "").strip(),
            "odds": odds,
            "line": line,
        })
    return rows

def main() -> None:
    listview = obtener_eventos_basicos()
    eventos = extract_event_ids(listview)

    raw_dump = []
    parsed_rows = []
    endpoint_hits = {}

    print(f"Eventos base detectados: {len(eventos):,}")

    for i, ev in enumerate(eventos, start=1):
        event_id = ev["event_id"]
        best_data = None
        best_endpoint = None
        best_count = -1

        for ep in EVENT_ENDPOINT_CANDIDATES:
            url = f"{KAMBI_BASE}{ep.format(event_id=event_id)}"
            data = get_json(url)
            if not data:
                continue

            cnt = count_betoffers(data)
            if cnt > best_count:
                best_count = cnt
                best_data = data
                best_endpoint = ep

        raw_dump.append({
            "event": ev,
            "best_endpoint": best_endpoint,
            "betoffers_count": best_count,
            "data": best_data,
        })

        if best_endpoint:
            endpoint_hits[best_endpoint] = endpoint_hits.get(best_endpoint, 0) + 1

        offers = find_betoffers_root(best_data) if best_data else []
        for offer in offers:
            parsed_rows.extend(parse_betoffer(ev, offer))

        if i % 25 == 0 or i == len(eventos):
            print(f"[{i}/{len(eventos)}] parseados hasta ahora: {len(parsed_rows):,}")

    RAW_PATH.write_text(json.dumps(raw_dump, ensure_ascii=False, indent=2), encoding="utf-8")
    PARSED_PATH.write_text(json.dumps(parsed_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "events_total": len(eventos),
        "parsed_rows_total": len(parsed_rows),
        "endpoint_hits": endpoint_hits,
        "top_markets": {},
    }

    from collections import Counter
    c = Counter((str(x.get("market_english","")), str(x.get("market_label",""))) for x in parsed_rows)
    summary["top_markets"] = [
        {"market_english": k[0], "market_label": k[1], "count": v}
        for k, v in c.most_common(50)
    ]

    SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"RAW: {RAW_PATH}")
    print(f"PARSEADA: {PARSED_PATH}")
    print(f"RESUMEN: {SUMMARY_PATH}")
    print(f"Mercados parseados: {len(parsed_rows):,}")
    print(f"Endpoints con hits: {endpoint_hits}")

if __name__ == "__main__":
    main()
