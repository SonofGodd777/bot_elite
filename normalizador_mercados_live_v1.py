"""
normalizador_mercados_live_v1.py

Objetivo:
- Tomar la salida de live_ingesta_betplay_v1.py
- Mapear mercados BetPlay/Kambi a nombres internos del bot
- Dejar una salida limpia y usable

Entrada:
- salidas/live/live_betplay_ingesta.json

Salida:
- salidas/live/live_betplay_normalizado.json
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

INGESTA_PATH = Path("salidas/live/live_betplay_ingesta.json")
MAP_PATH = Path("live/config/catalogo_mapas_mercados.json")
OUT_PATH = Path("salidas/live/live_betplay_normalizado.json")


def load_json(path: Path):
    if not path.exists():
        raise SystemExit(f"❌ No existe {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_record(rec: Dict[str, Any], maps: Dict[str, Any]) -> Dict[str, Any]:
    market_english = str(rec.get("market_english", "") or "").strip()
    outcome_label = str(rec.get("outcome_label", "") or "").strip()

    internal_market = "mercado_no_mapeado"
    market_family = "otros"

    for rule in maps.get("rules", []):
        english_labels = rule.get("market_english", [])
        label_contains = rule.get("label_contains", [])

        ok_english = not english_labels or market_english in english_labels
        ok_label = not label_contains or any(x.lower() in outcome_label.lower() for x in label_contains)

        if ok_english and ok_label:
            internal_market = rule["internal_market"]
            market_family = rule.get("market_family", "otros")
            break

    return {
        "event_id": rec.get("event_id"),
        "home": rec.get("home"),
        "away": rec.get("away"),
        "liga": rec.get("liga"),
        "start": rec.get("start"),
        "market_english": market_english,
        "market_label": rec.get("market_label"),
        "internal_market": internal_market,
        "market_family": market_family,
        "outcome_id": rec.get("outcome_id"),
        "outcome_label": outcome_label,
        "line": rec.get("line"),
        "odds": rec.get("odds"),
        "offer_status": rec.get("offer_status"),
        "outcome_status": rec.get("outcome_status"),
        "is_suspended": rec.get("is_suspended"),
    }


def main() -> None:
    ingesta = load_json(INGESTA_PATH)
    maps = load_json(MAP_PATH)

    normalizados: List[Dict[str, Any]] = [normalize_record(r, maps) for r in ingesta]

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(normalizados, ensure_ascii=False, indent=2), encoding="utf-8")

    mapeados = sum(1 for x in normalizados if x["internal_market"] != "mercado_no_mapeado")
    print(f"Total registros: {len(normalizados):,}")
    print(f"Mapeados: {mapeados:,}")
    print(f"Sin mapear: {len(normalizados) - mapeados:,}")
    print(f"Salida: {OUT_PATH}")


if __name__ == "__main__":
    main()
