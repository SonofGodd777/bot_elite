"""
TEST OUTCOME ID BETPLAY v2
- Busca eventos reales en BetPlay/Kambi
- Filtra esports / virtuales / battle
- Lista mercados y outcomes
- Intenta validar cuota directa por outcome_id
- Guarda JSON de debug para revisar la respuesta real

Uso:
    python test_outcome_id_betplay.py
"""

from __future__ import annotations

import json
import os
import time
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests


# =========================================================
# CONFIG
# =========================================================
KAMBI_BASE = "https://us1.offering-api.kambicdn.com/offering/v2018/betplay"
KAMBI_HEADERS = {
    "origin": "https://betplay.com.co",
    "referer": "https://betplay.com.co/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "accept": "application/json, text/plain, */*",
}

SALIDA_DIR = "salidas_outcome_test"
TIMEOUT = 20

MERCADOS_PERMITIDOS = {
    "match winner",
    "over/under",
    "both teams to score",
    "double chance",
    "draw no bet",
    "total corners",
    "bookings",
    "asian totals",
    "correct score",
}

PALABRAS_EXCLUIR_EVENTOS = [
    "esports",
    "battle",
    "2x4min",
    "ebasketball",
    "ehockey",
    "fifa",
    "virtual",
    "simulated",
    "simulation",
    "cyber",
]

PALABRAS_FUTBOL_REAL = [
    "premier league",
    "laliga",
    "la liga",
    "serie a",
    "bundesliga",
    "ligue 1",
    "champions",
    "europa league",
    "conference league",
    "libertadores",
    "sudamericana",
    "mls",
    "copa",
    "liga betplay",
    "primera a",
    "primera division",
    "superliga",
    "fa cup",
    "carabao",
]


# =========================================================
# UTILS
# =========================================================
def norm(txt: Any) -> str:
    txt = str(txt or "").strip().lower()
    txt = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii")
    txt = txt.replace("  ", " ").strip()
    return txt


def guardar_json(nombre: str, data: Any) -> str:
    os.makedirs(SALIDA_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(SALIDA_DIR, f"{nombre}_{ts}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def evento_parece_esports_o_virtual(home: str, away: str, league: str) -> bool:
    txt = norm(f"{home} {away} {league}")
    return any(p in txt for p in PALABRAS_EXCLUIR_EVENTOS)


def evento_parece_futbol_real(home: str, away: str, league: str) -> bool:
    txt = norm(f"{home} {away} {league}")
    if any(p in txt for p in PALABRAS_EXCLUIR_EVENTOS):
        return False
    if any(p in txt for p in PALABRAS_FUTBOL_REAL):
        return True

    # heurística simple:
    # si no parece esports/virtual, lo dejamos pasar como posible fútbol real
    return True


# =========================================================
# BETPLAY RAW
# =========================================================
def obtener_listview_futbol() -> Dict[str, Any]:
    url = f"{KAMBI_BASE}/listView/football/all/all/all.json"
    params = {
        "lang": "es_CO",
        "market": "CO",
        "_": int(time.time() * 1000),
    }

    r = requests.get(url, headers=KAMBI_HEADERS, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def obtener_cuotas_directas_betplay(outcome_ids: List[int]) -> Dict[str, Any]:
    """
    Devuelve el JSON crudo del endpoint directo para debug real.
    """
    if not outcome_ids:
        return {"outcomes": []}

    url = f"{KAMBI_BASE}/betoffer/outcome.json"
    params = [("id", oid) for oid in outcome_ids]
    params += [
        ("lang", "es_CO"),
        ("market", "CO"),
        ("includeParticipants", "true"),
        ("_", int(time.time() * 1000)),
    ]

    r = requests.get(url, headers=KAMBI_HEADERS, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


# =========================================================
# PARSER DE EVENTOS Y MERCADOS
# =========================================================
def extraer_eventos_y_mercados(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    eventos: List[Dict[str, Any]] = []

    raw_events = data.get("events", []) or []

    for item in raw_events:
        ev = item.get("event", {}) or {}
        if not ev:
            continue

        home = ev.get("homeName", "") or ev.get("home", {}).get("name", "")
        away = ev.get("awayName", "") or ev.get("away", {}).get("name", "")

        league = (
            ev.get("group", "")
            or ev.get("groupName", "")
            or ""
        )

        # a veces la liga viene en path
        if not league:
            path = ev.get("path", []) or []
            if path:
                try:
                    league = path[-1].get("name", "")
                except Exception:
                    pass

        event_id = ev.get("id")

        mercados = []
        for offer in item.get("betOffers", []) or []:
            betoffer_type = offer.get("betOfferType", {}) or {}

            market_type = betoffer_type.get("englishLabel", "") or ""
            market_label = betoffer_type.get("label", "") or ""
            betoffer_id = offer.get("id")

            outcomes = []
            for out in offer.get("outcomes", []) or []:
                outcome_id = out.get("id")
                odds = (out.get("odds", 0) or 0) / 1000
                label = out.get("label", "")
                participant = out.get("participant", "")

                line = (
                    out.get("line")
                    or (offer.get("criterion", {}) or {}).get("label", "")
                    or ""
                )

                outcomes.append({
                    "outcome_id": outcome_id,
                    "label": label,
                    "participant": participant,
                    "odds_snapshot": odds,
                    "line": line,
                    "status": out.get("status", ""),
                })

            mercados.append({
                "betoffer_id": betoffer_id,
                "market_type": market_type,
                "market_label": market_label,
                "criterion": offer.get("criterion", {}) or {},
                "outcomes": outcomes,
            })

        eventos.append({
            "event_id": event_id,
            "home": home,
            "away": away,
            "league": league,
            "raw_event": ev,
            "markets": mercados,
        })

    return eventos


def buscar_eventos(eventos: List[Dict[str, Any]], texto: str) -> List[Dict[str, Any]]:
    q = norm(texto)
    encontrados = []

    for ev in eventos:
        home = ev.get("home", "")
        away = ev.get("away", "")
        league = ev.get("league", "")

        haystack = norm(f"{home} {away} {league}")
        if q in haystack:
            encontrados.append(ev)

    return encontrados


def filtrar_eventos_reales(eventos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    salida = []
    for ev in eventos:
        if evento_parece_futbol_real(ev.get("home", ""), ev.get("away", ""), ev.get("league", "")):
            salida.append(ev)
    return salida


def filtrar_mercados(evento: Dict[str, Any], solo_market: Optional[str] = None) -> List[Dict[str, Any]]:
    mercados = evento.get("markets", []) or []

    if solo_market:
        return [m for m in mercados if norm(m.get("market_type")) == norm(solo_market)]

    salida = []
    for m in mercados:
        mt = norm(m.get("market_type", ""))
        ml = norm(m.get("market_label", ""))

        if not mt and not ml:
            # dejamos pasar 1X2 aunque venga sin nombre
            if len(m.get("outcomes", [])) == 3:
                salida.append(m)
            continue

        if mt in MERCADOS_PERMITIDOS or ml in MERCADOS_PERMITIDOS:
            salida.append(m)
            continue

        # fallback parcial
        if any(x in mt for x in ["winner", "over/under", "both teams", "corners", "bookings", "totals"]):
            salida.append(m)

    return salida


# =========================================================
# IMPRESIÓN
# =========================================================
def imprimir_eventos_resumen(eventos: List[Dict[str, Any]], max_items: int = 20) -> None:
    print("\n=== EVENTOS ENCONTRADOS ===")
    if not eventos:
        print("No hubo coincidencias.")
        return

    for i, ev in enumerate(eventos[:max_items], 1):
        print(
            f"{i}. event_id={ev.get('event_id')} | "
            f"{ev.get('home')} vs {ev.get('away')} | "
            f"{ev.get('league')} | mercados={len(ev.get('markets', []))}"
        )


def imprimir_mercados_evento(evento: Dict[str, Any], solo_market: Optional[str] = None) -> List[Dict[str, Any]]:
    print("\n" + "=" * 90)
    print(f"EVENTO: {evento.get('home')} vs {evento.get('away')}")
    print(f"LIGA:   {evento.get('league')}")
    print(f"ID:     {evento.get('event_id')}")
    print("=" * 90)

    mercados = filtrar_mercados(evento, solo_market=solo_market)
    if not mercados:
        print("No encontré mercados válidos para ese filtro.")
        return []

    planos = []
    idx = 1

    for m in mercados:
        market_type = m.get("market_type", "")
        market_label = m.get("market_label", "")
        betoffer_id = m.get("betoffer_id")

        print(f"\n[{market_type}] {market_label} | betoffer_id={betoffer_id}")

        for o in m.get("outcomes", []):
            fila = {
                "event_id": evento.get("event_id"),
                "home": evento.get("home"),
                "away": evento.get("away"),
                "league": evento.get("league"),
                "betoffer_id": betoffer_id,
                "market_type": market_type,
                "market_label": market_label,
                "outcome_id": o.get("outcome_id"),
                "label": o.get("label"),
                "participant": o.get("participant"),
                "line": o.get("line"),
                "odds_snapshot": o.get("odds_snapshot"),
                "status_snapshot": o.get("status"),
            }
            planos.append(fila)

            label_extra = o.get("label") or o.get("participant") or "?"
            line_extra = f" | line={o.get('line')}" if o.get("line") not in (None, "", {}) else ""
            print(
                f"  {idx:03d}. outcome_id={o.get('outcome_id')} | "
                f"label={label_extra}{line_extra} | "
                f"odds_snapshot={o.get('odds_snapshot')}"
            )
            idx += 1

    return planos


# =========================================================
# PARSER RESPUESTA DIRECTA
# =========================================================
def mapear_directas(raw_direct: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}

    # forma esperada más común
    for item in raw_direct.get("outcomes", []) or []:
        oid = item.get("id")
        if oid is None:
            continue

        out[int(oid)] = {
            "odds": (item.get("odds", 0) or 0) / 1000 if item.get("odds") is not None else None,
            "status": item.get("status", ""),
            "label": item.get("label", ""),
            "participant": item.get("participant", ""),
            "raw": item,
        }

    return out


# =========================================================
# TEST PRINCIPAL
# =========================================================
def probar_evento(
    texto_busqueda: str,
    solo_market: Optional[str] = None,
    limit: int = 60,
    salida_json: bool = True,
) -> None:
    print(f"\n🔎 Buscando eventos con: {texto_busqueda}")
    data = obtener_listview_futbol()
    eventos = extraer_eventos_y_mercados(data)

    encontrados = buscar_eventos(eventos, texto_busqueda)
    encontrados_reales = filtrar_eventos_reales(encontrados)

    if not encontrados_reales:
        print(f"No encontré evento real con: {texto_busqueda}")
        print("Voy a mostrarte algunos eventos reales que sí están disponibles.\n")

        todos_reales = filtrar_eventos_reales(eventos)
        imprimir_eventos_resumen(todos_reales, max_items=25)

        if salida_json:
            path = guardar_json("debug_eventos_reales", todos_reales[:80])
            print(f"\nJSON debug guardado en: {path}")
        return

    imprimir_eventos_resumen(encontrados_reales, max_items=10)

    elegido = encontrados_reales[0]
    print("\n👉 Voy a probar con el primer evento REAL encontrado.")
    planos = imprimir_mercados_evento(elegido, solo_market=solo_market)

    if not planos:
        print("No hubo outcomes para validar.")
        if salida_json:
            path = guardar_json("debug_evento_sin_mercados", elegido)
            print(f"JSON debug guardado en: {path}")
        return

    planos = planos[:limit]
    outcome_ids = [int(x["outcome_id"]) for x in planos if x.get("outcome_id") is not None]

    print("\n📡 Consultando cuotas directas por outcome_id...")
    raw_direct = obtener_cuotas_directas_betplay(outcome_ids)
    directas = mapear_directas(raw_direct)

    print("\n=== VALIDACIÓN DIRECTA ===")
    validacion = []

    for row in planos:
        oid = int(row["outcome_id"])
        directo = directas.get(oid, {})
        odds_direct = directo.get("odds", None)

        item = {
            **row,
            "odds_direct": odds_direct,
            "status_direct": directo.get("status", ""),
            "label_direct": directo.get("label", ""),
            "participant_direct": directo.get("participant", ""),
            "coincide_odds": odds_direct == row.get("odds_snapshot"),
        }
        validacion.append(item)

        print(
            f"outcome_id={oid} | market={row['market_type']} | "
            f"label={row['label']} | snap={row['odds_snapshot']} | "
            f"direct={odds_direct} | status={item['status_direct']}"
        )

    if salida_json:
        payload = {
            "busqueda": texto_busqueda,
            "evento_elegido": {
                "event_id": elegido.get("event_id"),
                "home": elegido.get("home"),
                "away": elegido.get("away"),
                "league": elegido.get("league"),
            },
            "solo_market": solo_market,
            "validacion": validacion,
            "raw_direct_response": raw_direct,
        }
        path = guardar_json("test_outcome_id_betplay_v2", payload)
        print(f"\n💾 JSON guardado en: {path}")

        path2 = guardar_json("debug_raw_direct_only", raw_direct)
        print(f"💾 RAW direct guardado en: {path2}")


# =========================================================
# MAIN
# =========================================================
if __name__ == "__main__":
    # Cambia esto por lo que quieras probar
  probar_evento("independiente medellin", solo_market=None, limit=60, salida_json=True)

    # Ejemplos:
    # probar_evento("millonarios", solo_market=None, limit=60, salida_json=True)
    # probar_evento("nacional", solo_market=None, limit=60, salida_json=True)
    # probar_evento("madrid", solo_market="match winner", limit=20, salida_json=True)
    # probar_evento("barcelona", solo_market="over/under", limit=40, salida_json=True)