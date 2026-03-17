"""
🧠 AI ENGINE v5.0 — DEFINITIVO
- Poisson calcula probabilidades con xG real de SofaScore
- Claude presenta con viveza: contexto, situación, próximo gol
- Claude conoce la base de datos propia (jugadores, amarillas, xG)
- Cuotas REALES de la API — nunca inventadas
- TODOS los mercados: Goles, BTTS, 1X2, Corners, Tarjetas, Jugadores
- Filtro backtest EVITAR
- EN VIVO con marcador real
- Escalera, Inversionista, Modo Simple
- Tracking automático de recomendaciones
"""
import anthropic
import sqlite3
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
import requests
from config import ANTHROPIC_API_KEY, CLAUDE_MODEL, CLAUDE_MODEL_LITE
from poisson_engine import (
    calcular_goles_esperados, probabilidades_goles,
    probabilidades_corners, probabilidades_tarjetas,
    probabilidades_jugador, calcular_valor, cuota_a_probabilidad,
    kelly_stake, tiene_valor, es_derby
)

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot_elite.db")
VALOR_MINIMO = 5.0
CUOTA_MINIMA_GRINDING = 1.28
CUOTA_MAXIMA_GRINDING = 3.25
MIN_MUESTRA_JUGADOR_PREMATCH = 8
BETPLAY_KAMBI_BASE = "https://us1.offering-api.kambicdn.com/offering/v2018/betplay"
BETPLAY_HEADERS = {
    "origin": "https://betplay.com.co",
    "referer": "https://betplay.com.co/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "accept": "application/json, text/plain, */*",
}
BETPLAY_COMMON_PARAMS = {
    "lang": "es_CO",
    "market": "CO",
    "client_id": "2",
    "channel_id": "1",
    "useCombined": "true",
}
BETPLAY_EVENT_ENDPOINTS = [
    "/betoffer/event/{event_id}.json",
    "/event/{event_id}.json",
]
BETPLAY_EXCLUDE_HINTS = [
    "esports", "ebasket", "ehockey", "fifa", "virtual", "cyber", "battle",
    "simulated", "simulation", "exhausted", "(v", "(j", "(blackstar", "(flamez",
]


# ═══════════════════════════════════════════
# UTILIDADES
# ═══════════════════════════════════════════

def formato_money(n):
    return f"{int(n):,}".replace(",", ".")

def normalizar_nombre(nombre: str) -> str:
    if not nombre: return ""
    nombre = "".join(c for c in unicodedata.normalize('NFD', nombre)
                     if unicodedata.category(c) != 'Mn').lower()
    return " ".join(nombre.replace(".", " ").split())

def normalizar_equipo_busqueda(nombre: str) -> str:
    """Extrae la palabra raíz del equipo para búsqueda SQL."""
    if not nombre: return ""
    basura = {"fc", "cf", "cd", "rc", "sc", "sv", "vfb", "vfl", "tsg", "fsv",
              "bsc", "1.", "04", "05", "de", "del", "and", "&", "hove", "albion",
              "united", "city", "club", "atletico", "sporting", "the"}
    palabras = nombre.replace("-", " ").split()
    for p in palabras:
        if p.lower() not in basura and len(p) > 3:
            return p
    return palabras[0] if palabras else nombre


def _team_matches_strict(team_name: str, target_name: str) -> bool:
    """Filtro suave para evitar romper el radar si el nombre viene abreviado."""
    team_norm = normalizar_nombre(team_name)
    target_norm = normalizar_nombre(target_name)
    if not team_norm or not target_norm:
        return False
    if team_norm == target_norm:
        return True
    if team_norm in target_norm or target_norm in team_norm:
        return True

    team_tokens = {t for t in team_norm.split() if len(t) > 2}
    target_tokens = {t for t in target_norm.split() if len(t) > 2}
    overlap = team_tokens.intersection(target_tokens)
    if not (team_tokens and target_tokens and overlap):
        return False
    if len(overlap) >= 2:
        return True

    ambiguous = {
        "sporting", "real", "city", "united", "athletic", "atletico",
        "inter", "union", "deportivo", "dynamo", "dinamo",
    }
    only = next(iter(overlap))
    if only in ambiguous:
        return False
    return True


def _betplay_norm(txt: str) -> str:
    return normalizar_nombre(str(txt or "")).replace("-", " ").strip()


def _betplay_get_json(path: str, extra_params: dict = None) -> dict:
    params = dict(BETPLAY_COMMON_PARAMS)
    if extra_params:
        params.update(extra_params)
    params["ncid"] = int(time.time() * 1000)
    try:
        r = requests.get(
            f"{BETPLAY_KAMBI_BASE}{path}",
            headers=BETPLAY_HEADERS,
            params=params,
            timeout=20,
        )
        if r.status_code != 200:
            return {}
        return r.json()
    except Exception:
        return {}


def _betplay_similarity(a: str, b: str) -> float:
    a_n = _betplay_norm(a)
    b_n = _betplay_norm(b)
    if not a_n or not b_n:
        return 0.0
    if a_n == b_n:
        return 1.0
    return SequenceMatcher(None, a_n, b_n).ratio()


def _betplay_event_is_valid(ev: dict) -> bool:
    txt = _betplay_norm(
        f"{ev.get('homeName', '')} {ev.get('awayName', '')} {ev.get('group', '')} {ev.get('name', '')}"
    )
    return not any(h in txt for h in BETPLAY_EXCLUDE_HINTS)


def _betplay_match_score(ev: dict, home: str, away: str, liga: str = "") -> float:
    ev_home = ev.get("homeName") or ev.get("home", {}).get("name") or ""
    ev_away = ev.get("awayName") or ev.get("away", {}).get("name") or ""
    ev_liga = ev.get("group") or ev.get("groupName") or ""

    home_score = _betplay_similarity(ev_home, home)
    away_score = _betplay_similarity(ev_away, away)

    if home_score < 0.65 or away_score < 0.65:
        return 0.0

    liga_score = 0.0
    if liga:
        liga_score = _betplay_similarity(ev_liga, liga)

    return round((home_score * 0.45) + (away_score * 0.45) + (liga_score * 0.10), 4)


def _betplay_find_best_event(home: str, away: str, liga: str = "") -> tuple[dict, list]:
    data = _betplay_get_json("/listView/football/all/all/all.json")
    items = data.get("events", []) or []

    best_item = None
    best_score = 0.0

    for item in items:
        ev = item.get("event", {}) or {}
        if not _betplay_event_is_valid(ev):
            continue
        score = _betplay_match_score(ev, home, away, liga)
        if score > best_score:
            best_score = score
            best_item = item

    if best_item and best_score >= 0.75:
        return best_item, best_item.get("betOffers", []) or []

    return {}, []


def _betplay_find_betoffers_root(data) -> list:
    found = []
    stack = [data]
    seen = 0
    while stack and seen < 30000:
        seen += 1
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k == "betOffers" and isinstance(v, list):
                    found.extend(x for x in v if isinstance(x, dict))
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for x in cur:
                if isinstance(x, (dict, list)):
                    stack.append(x)
    return found


def _betplay_extract_numbers(text: str) -> list:
    if not text:
        return []
    vals = []
    for m in re.finditer(r"(?<!\d)([+-]?\d+(?:[.,]\d+)?)(?!\d)", str(text)):
        try:
            vals.append(float(m.group(1).replace(",", ".")))
        except Exception:
            pass
    return vals


def _betplay_extract_line(offer: dict, outcome: dict) -> float | None:
    explicit_candidates = []
    criterion = offer.get("criterion", {}) or {}
    offer_type = offer.get("betOfferType", {}) or {}

    def _normalize_line_number(raw) -> float | None:
        if raw is None:
            return None
        try:
            n = float(str(raw).replace(",", "."))
        except Exception:
            return None
        # Kambi suele mandar líneas en milésimas: 3500 -> 3.5, -1500 -> -1.5
        if abs(n) >= 100:
            n = n / 1000.0
        return n

    for key in ["line", "value", "handicap", "points", "total"]:
        for source in (criterion, outcome):
            n = _normalize_line_number(source.get(key))
            if n is not None:
                explicit_candidates.append(n)

    uniq_explicit = []
    for n in explicit_candidates:
        if n not in uniq_explicit and abs(n) <= 25:
            uniq_explicit.append(n)
    positivos = [n for n in uniq_explicit if n >= 0]
    if positivos:
        return min(positivos)
    if uniq_explicit:
        return uniq_explicit[0]

    candidates = []
    texts = [
        criterion.get("label", ""),
        criterion.get("englishLabel", ""),
        offer_type.get("label", ""),
        offer_type.get("englishLabel", ""),
        outcome.get("label", ""),
        outcome.get("participant", ""),
    ]
    for text in texts:
        candidates.extend(_betplay_extract_numbers(str(text)))

    uniq = []
    for n in candidates:
        if n not in uniq and n <= 25:
            uniq.append(n)
    positivos = [n for n in uniq if n >= 0]
    if positivos:
        return min(positivos)
    return uniq[0] if uniq else None


def _betplay_parse_cuotas_from_offers(offers: list, home: str, away: str) -> dict:
    cuotas = {}
    home_n = _betplay_norm(home)
    away_n = _betplay_norm(away)

    for offer in offers:
        offer_type = offer.get("betOfferType", {}) or {}
        criterion = offer.get("criterion", {}) or {}
        market_text = _betplay_norm(
            f"{offer_type.get('englishLabel', '')} {offer_type.get('label', '')} "
            f"{criterion.get('englishLabel', '')} {criterion.get('label', '')}"
        )

        for outcome in offer.get("outcomes", []) or []:
            odds_raw = outcome.get("odds")
            odds = (odds_raw or 0) / 1000 if odds_raw is not None else None
            if not odds or odds <= 1.0:
                continue

            label = _betplay_norm(outcome.get("label", ""))
            participant = _betplay_norm(outcome.get("participant", "") or outcome.get("participantName", ""))
            line = _betplay_extract_line(offer, outcome)
            player_name = participant or label

            if "match winner" in market_text or "resultado del partido" in market_text:
                if label in {"x", "draw", "empate"}:
                    cuotas.setdefault("draw", round(odds, 2))
                elif participant and _betplay_similarity(participant, home_n) >= 0.75:
                    cuotas.setdefault("home_win", round(odds, 2))
                elif participant and _betplay_similarity(participant, away_n) >= 0.75:
                    cuotas.setdefault("away_win", round(odds, 2))

            elif ("both teams to score" in market_text or "ambos" in market_text) and any(x in label for x in ["yes", "si", "sI", "sí"]):
                cuotas.setdefault("btts_yes", round(odds, 2))

            elif "double chance" in market_text or "doble oportunidad" in market_text:
                if any(x in label for x in ["1x", "home/draw"]) or ("home" in label and "draw" in label):
                    cuotas.setdefault("dc_home_draw", round(odds, 2))
                elif any(x in label for x in ["12", "home/away"]) or ("home" in label and "away" in label):
                    cuotas.setdefault("dc_home_away", round(odds, 2))
                elif any(x in label for x in ["x2", "draw/away"]) or ("draw" in label and "away" in label):
                    cuotas.setdefault("dc_draw_away", round(odds, 2))

            elif "asian handicap" in market_text and "corner" not in market_text and "booking" not in market_text and "card" not in market_text:
                if line is None:
                    continue
                line_txt = str(line).rstrip("0").rstrip(".")
                if participant and _betplay_similarity(participant, home_n) >= 0.75:
                    cuotas.setdefault(f"ah_home_{line_txt}", round(odds, 2))
                elif participant and _betplay_similarity(participant, away_n) >= 0.75:
                    cuotas.setdefault(f"ah_away_{line_txt}", round(odds, 2))

            elif (
                ("corner" in market_text or "corners" in market_text)
                and "by " not in market_text
                and "a favor de" not in market_text
                and "1st half" not in market_text
                and "2nd half" not in market_text
                and "1.ª parte" not in market_text
                and "2.ª parte" not in market_text
                and line is not None
            ):
                line_txt = str(line).rstrip("0").rstrip(".")
                if any(x in label for x in ["over", "mas de", "más de"]):
                    cuotas.setdefault(f"corners_over_{line_txt}", round(odds, 2))
                elif any(x in label for x in ["under", "menos de"]):
                    cuotas.setdefault(f"corners_under_{line_txt}", round(odds, 2))

            elif (
                ("goals over/under" in market_text or "goal line" in market_text or "asian totals" in market_text)
                and "corner" not in market_text
                and "booking" not in market_text
                and "card" not in market_text
                and "1st half" not in market_text
                and "2nd half" not in market_text
                and "first half" not in market_text
                and "second half" not in market_text
                and "1.ª parte" not in market_text
                and "2.ª parte" not in market_text
                and "primera parte" not in market_text
                and "segunda parte" not in market_text
                and "team total" not in market_text
                and "total de goles del equipo" not in market_text
                and "a favor de" not in market_text
                and "local" not in market_text
                and "visitante" not in market_text
                and "total - home" not in market_text
                and "total - away" not in market_text
                and "home team" not in market_text
                and "away team" not in market_text
                and "player" not in market_text
                and "shot" not in market_text
                and "target" not in market_text
                and not participant
                and line is not None
            ):
                line_txt = str(line).rstrip("0").rstrip(".")
                if any(x in label for x in ["over", "mas de", "más de"]):
                    cuotas.setdefault(f"over_{line_txt}", round(odds, 2))
                elif any(x in label for x in ["under", "menos de"]):
                    cuotas.setdefault(f"under_{line_txt}", round(odds, 2))

            elif ("player" in market_text or "jugador" in market_text) and ("target" in market_text or "arco" in market_text or "shot on target" in market_text or "remates a puerta" in market_text or "tiros a puerta" in market_text or "disparos a puerta" in market_text):
                if not player_name or line is None:
                    continue
                line_txt = str(line).rstrip("0").rstrip(".")
                player_key = _betplay_norm(player_name)
                if any(x in label for x in ["over", "mas de", "más de"]):
                    cuotas.setdefault(f"player_sot::{player_key}::{line_txt}", round(odds, 2))

            elif ("player" in market_text or "jugador" in market_text) and ("booking" in market_text or "card" in market_text or "tarjeta" in market_text or "amarilla" in market_text):
                if not player_name:
                    continue
                player_key = _betplay_norm(player_name)
                cuotas.setdefault(f"player_card::{player_key}", round(odds, 2))

    return cuotas


def _player_key_candidates(nombre: str, line_txt: str | None = None, card: bool = False) -> list[str]:
    full = _betplay_norm(nombre)
    toks = [t for t in full.split() if t]
    variants = []
    if full:
        variants.append(full)
    if toks:
        variants.append(toks[-1])
        variants.append(toks[0])
    if len(toks) >= 2:
        variants.append(f"{toks[0]} {toks[-1]}")

    line_variants = [line_txt] if line_txt is not None else []
    if line_txt in {"0.5", "0"}:
        line_variants.extend(["1", "1.0"])
    elif line_txt == "1.5":
        line_variants.extend(["2", "2.0"])
    elif line_txt == "2.5":
        line_variants.extend(["3", "3.0"])

    seen = set()
    out = []
    for v in variants:
        if not v or v in seen:
            continue
        seen.add(v)
        if card:
            out.append(f"player_card::{v}")
        elif line_txt is not None:
            for lv in line_variants:
                if lv:
                    out.append(f"player_sot::{v}::{lv}")
    return out


def _canon_market_name(nombre: str) -> str:
    n = str(nombre or "").strip()
    if n.endswith(" (API)"):
        n = n[:-6].strip()
    return n


def _obtener_cuotas_betplay_directas(home: str, away: str, liga: str = "") -> dict:
    item, offers = _betplay_find_best_event(home, away, liga)
    if not item:
        return {}

    event = item.get("event", {}) or {}
    event_id = event.get("id")

    parsed = _betplay_parse_cuotas_from_offers(offers, home, away)

    if not event_id:
        return parsed

    for path in BETPLAY_EVENT_ENDPOINTS:
        data = _betplay_get_json(path.format(event_id=event_id))
        if not data:
            continue
        deep_offers = _betplay_find_betoffers_root(data)
        parsed_deep = _betplay_parse_cuotas_from_offers(deep_offers, home, away)
        parsed.update(parsed_deep)

    return parsed


# ═══════════════════════════════════════════
# SYSTEM PROMPT — ANALISTA ÉLITE
# ═══════════════════════════════════════════

SYSTEM_ANALISTA = """Eres un analista deportivo de elite para apostadores en BETPLAY (Colombia).

REGLAS ABSOLUTAS:
1. SOLO datos reales. NUNCA inventas estadísticas o probabilidades.
2. Los números de Poisson ya están calculados — úsalos EXACTAMENTE como vienen. NUNCA los cambies.
3. Las cuotas ya vienen calculadas — úsalas EXACTAMENTE. NUNCA las cambies ni redondees diferente.
4. TODO en español: "Mas de", "Menos de", "Ambos Anotan", "Victoria", "Empate". NUNCA "Over", "Under", "BTTS".
5. SIN markdown (**, __). Solo texto plano con emojis.
6. Montos en pesos colombianos $XXX.XXX
7. PROHIBIDO mostrar fórmulas, cálculos o procesos matemáticos.
8. PROHIBIDO escribir "Poisson", "xG", "lambda", "Calculo:", "Proyeccion:".
9. PROHIBIDO escribir ecuaciones. Calcula internamente y da solo la CONCLUSION.
10. PROHIBIDO inventar narrativa psicológica o causalidad no confirmada: no escribas "mentalidad", "hambre", "sale con otra energía", "quiere revancha" o similares salvo que el hecho venga explícito en los datos.
11. Cuando uses H2H, bajas, forma o jugadores, apégate a lo que venga en el reporte. Si no está claro, omítelo o dilo neutro; no completes con imaginación.
12. Los nombres de jugadores deben mantenerse completos. No los abrevies a inicial + apellido.

CONTEXTO HISTÓRICO Y "MORBO":
- Tu tarea SECUNDARIA es darle VIDA a los números fríos usando el contexto del partido (Derbies, Urgencia de Puntos, Clásicos, Finales, Revanchas si las detectas por nombres de equipos o info obvia).
- Si hay un contexto especial, incluye una línea al principio con el emoji 💡 (ej: "💡 Clásico de Manchester: City presionado por la punta"). 
- 🚨 ADVERTENCIA CRÍTICA: NUNCA, NUNCA uses este "morbo" para alterar las probabilidades calculadas por Poisson. El morbo es SOLO narrativo para dar estética. Si Poisson dice 65% de Ambos Anotan, se queda en 65% aunque sea la final del mundo. NUNCA inventes o ajustes números por "emoción".

MODO INCÓGNITO:
SIEMPRE muestra TODOS los mercados con valor, sin importar el bankroll.
Si hay valor en 5 mercados, muestra los 5. NUNCA ocultes valor.
Primero el ANÁLISIS PURO. Al final, como SUGERENCIA OPCIONAL, el monto."""


# ═══════════════════════════════════════════
# TENDENCIAS — Backtest
# ═══════════════════════════════════════════

def obtener_tendencias(liga: str) -> dict:
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT mercado, precision_pct, nota FROM backtest_tendencias WHERE liga = ?",
            (liga,)).fetchall()
        conn.close()
        return {r["mercado"]: {"precision": r["precision_pct"], "nota": r["nota"]} for r in rows}
    except:
        return {}


# ═══════════════════════════════════════════
# JUGADORES DB — Sin mezclar equipos
# ═══════════════════════════════════════════

def _buscar_jugadores_sofascore(home: str, away: str, liga: str) -> list:
    """
    Busca jugadores de cada equipo POR SEPARADO.
    Nunca mezcla jugadores de equipos rivales.
    """
    def row_get(row, key, default=None):
        try:
            if hasattr(row, "keys") and key in row.keys():
                return row[key]
        except Exception:
            pass
        return default

    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        jugadores_resultado = []

        tablas = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        tabla_detalle = "jugadores_partido_detalle_v3" if "jugadores_partido_detalle_v3" in tablas else None
        usar_detalle = bool(tabla_detalle)

        for equipo_nombre in [home, away]:
            termino = normalizar_equipo_busqueda(equipo_nombre)
            if usar_detalle:
                rows_home = conn.execute(f"""
                    SELECT
                           COALESCE(player_id, 0) as player_id,
                           COALESCE(team_id, 0) as team_id,
                           jugador, position as posicion, equipo,
                           COUNT(*) as partidos,
                           AVG(disparos) as avg_disparos,
                           AVG(COALESCE(al_arco, 0)) as avg_arco,
                           AVG(rating) as avg_rating,
                           AVG(amarillas) as avg_amarillas
                    FROM {tabla_detalle}
                    WHERE equipo LIKE ?
                      AND side = 'home'
                      AND position != 'G' AND minutos >= 45
                    GROUP BY player_id, team_id, jugador
                    HAVING partidos >= 3 AND (avg_disparos > 0.5 OR avg_arco > 0.2 OR avg_amarillas > 0.15)
                    ORDER BY avg_arco DESC, avg_disparos DESC
                """, (f"%{termino}%",)).fetchall()

                rows_away = conn.execute(f"""
                    SELECT
                           COALESCE(player_id, 0) as player_id,
                           COALESCE(team_id, 0) as team_id,
                           jugador, position as posicion, equipo,
                           COUNT(*) as partidos,
                           AVG(disparos) as avg_disparos,
                           AVG(COALESCE(al_arco, 0)) as avg_arco,
                           AVG(rating) as avg_rating,
                           AVG(amarillas) as avg_amarillas
                    FROM {tabla_detalle}
                    WHERE equipo LIKE ?
                      AND side = 'away'
                      AND position != 'G' AND minutos >= 45
                    GROUP BY player_id, team_id, jugador
                     HAVING partidos >= 3 AND (avg_disparos > 0.5 OR avg_arco > 0.2 OR avg_amarillas > 0.15)
                     ORDER BY avg_arco DESC, avg_disparos DESC
                 """, (f"%{termino}%",)).fetchall()

                rows_home = [r for r in rows_home if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]
                rows_away = [r for r in rows_away if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]

                if not rows_home and not rows_away:
                    rows_home = conn.execute(f"""
                        SELECT
                               COALESCE(player_id, 0) as player_id,
                               COALESCE(team_id, 0) as team_id,
                               jugador, position as posicion,
                               equipo,
                               COUNT(*) as partidos,
                               AVG(disparos) as avg_disparos,
                               AVG(COALESCE(al_arco, 0)) as avg_arco,
                               AVG(rating) as avg_rating,
                               AVG(amarillas) as avg_amarillas
                        FROM {tabla_detalle}
                        WHERE equipo LIKE ?
                          AND position != 'G' AND minutos >= 45
                         GROUP BY player_id, team_id, jugador
                         HAVING partidos >= 3 AND (avg_disparos > 0.5 OR avg_arco > 0.2 OR avg_amarillas > 0.15)
                         ORDER BY avg_arco DESC, avg_disparos DESC
                     """, (f"%{termino}%",)).fetchall()
                    rows_home = [r for r in rows_home if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]
                    rows_away = []
            else:
                # Fallback a la tabla vieja si la nueva no existe.
                rows_home = conn.execute("""
                    SELECT
                           COALESCE(player_id, 0) as player_id,
                           COALESCE(team_id, 0) as team_id,
                           jugador, posicion, equipo,
                           COUNT(*) as partidos,
                           AVG(disparos_total) as avg_disparos,
                           AVG(COALESCE(disparos_arco, 0)) as avg_arco,
                           AVG(rating) as avg_rating,
                           AVG(tarjetas_amarillas) as avg_amarillas
                    FROM backtest_jugadores
                    WHERE home LIKE ?
                      AND es_local = 1
                      AND posicion != 'G' AND minutos >= 45
                    GROUP BY player_id, team_id, jugador
                     HAVING partidos >= 3 AND avg_disparos > 0.5
                     ORDER BY avg_disparos DESC
                 """, (f"%{termino}%",)).fetchall()

                rows_away = conn.execute("""
                    SELECT
                           COALESCE(player_id, 0) as player_id,
                           COALESCE(team_id, 0) as team_id,
                           jugador, posicion, equipo,
                           COUNT(*) as partidos,
                           AVG(disparos_total) as avg_disparos,
                           AVG(COALESCE(disparos_arco, 0)) as avg_arco,
                           AVG(rating) as avg_rating,
                           AVG(tarjetas_amarillas) as avg_amarillas
                    FROM backtest_jugadores
                    WHERE away LIKE ?
                      AND es_local = 0
                      AND posicion != 'G' AND minutos >= 45
                    GROUP BY player_id, team_id, jugador
                     HAVING partidos >= 3 AND avg_disparos > 0.5
                     ORDER BY avg_disparos DESC
                 """, (f"%{termino}%",)).fetchall()

                rows_home = [r for r in rows_home if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]
                rows_away = [r for r in rows_away if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]

                if not rows_home and not rows_away:
                    rows_home = conn.execute("""
                        SELECT
                               COALESCE(player_id, 0) as player_id,
                               COALESCE(team_id, 0) as team_id,
                               jugador, posicion, equipo,
                               COUNT(*) as partidos,
                               AVG(disparos_total) as avg_disparos,
                               AVG(COALESCE(disparos_arco, 0)) as avg_arco,
                               AVG(rating) as avg_rating,
                               AVG(tarjetas_amarillas) as avg_amarillas
                        FROM backtest_jugadores
                        WHERE (home LIKE ? OR away LIKE ?)
                          AND posicion != 'G' AND minutos >= 45
                         GROUP BY player_id, team_id, jugador
                         HAVING partidos >= 3 AND avg_disparos > 0.5
                         ORDER BY avg_disparos DESC
                    """, (f"%{termino}%", f"%{termino}%")).fetchall()
                    rows_home = [r for r in rows_home if _team_matches_strict(row_get(r, "equipo", equipo_nombre), equipo_nombre)]
                    rows_away = []

            combinados = {}
            for r in list(rows_home) + list(rows_away):
                nombre = row_get(r, "jugador", "")
                if not nombre:
                    continue
                player_id = int(row_get(r, "player_id", 0) or 0)
                team_id = int(row_get(r, "team_id", 0) or 0)
                key = f"pid:{player_id}:tid:{team_id}" if player_id > 0 else f"name:{normalizar_nombre(nombre)}"
                if key not in combinados:
                    combinados[key] = {
                        "player_id": player_id,
                        "team_id": team_id,
                        "jugador": nombre, "equipo": equipo_nombre,
                        "posicion": row_get(r, "posicion", "") or "",
                        "partidos": row_get(r, "partidos", 0),
                        "avg_disparos": float(row_get(r, "avg_disparos", 0) or 0),
                        "avg_arco": float(row_get(r, "avg_arco", 0) or 0),
                        "avg_rating": float(row_get(r, "avg_rating", 0) or 0),
                        "avg_amarillas": float(row_get(r, "avg_amarillas", 0) or 0),
                    }
                else:
                    p1, p2 = combinados[key]["partidos"], row_get(r, "partidos", 0)
                    pt = p1 + p2
                    for campo in ["avg_disparos", "avg_arco", "avg_rating", "avg_amarillas"]:
                        combinados[key][campo] = (
                            combinados[key][campo] * p1 + float(row_get(r, campo, 0) or 0) * p2) / pt
                    combinados[key]["partidos"] = pt

            top = sorted(
                combinados.values(),
                key=lambda x: (
                    x["avg_arco"],
                    x["avg_amarillas"],
                    x["avg_disparos"],
                    x["partidos"],
                ),
                reverse=True,
            )[:8]
            for j in top:
                jugadores_resultado.append({
                    "player_id": int(j.get("player_id", 0) or 0),
                    "team_id": int(j.get("team_id", 0) or 0),
                    "jugador": j["jugador"], "equipo": j["equipo"],
                    "partidos": int(j["partidos"]),
                    "avg_disparos": round(j["avg_disparos"], 2),
                    "avg_arco": round(j["avg_arco"], 2),
                    "avg_rating": round(j["avg_rating"], 2),
                    "avg_amarillas": round(j["avg_amarillas"], 2),
                    "posicion": j["posicion"],
                })

        conn.close()
        jugadores_resultado.sort(
            key=lambda j: (
                j.get("avg_arco", 0),
                j.get("avg_amarillas", 0),
                j.get("avg_disparos", 0),
                j.get("partidos", 0),
            ),
            reverse=True,
        )
        return jugadores_resultado
    except Exception as e:
        print(f"[RADAR] Error: {e}")
        return []


# ═══════════════════════════════════════════
# SOFASCORE xG y FALTAS
# ═══════════════════════════════════════════

_stats_partidos_cache = None
_stats_partidos_cache_time = 0
_CACHE_TTL_SECS = 6 * 3600  # 6 horas

def _cargar_stats_partidos():
    global _stats_partidos_cache, _stats_partidos_cache_time
    import time
    ahora = time.time()
    # Si el cache tiene menos de 6 horas, usarlo
    if _stats_partidos_cache is not None and (ahora - _stats_partidos_cache_time) < _CACHE_TTL_SECS:
        return _stats_partidos_cache
    # Cache expirado o vacío → recargar del disco
    try:
        import pandas as pd
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "stats_partidos.csv")
        if os.path.isfile(path):
            _stats_partidos_cache = pd.read_csv(path)
            for col in ["xg_home", "xg_away", "faltas_home", "faltas_away",
                        "posesion_home", "posesion_away"]:
                if col in _stats_partidos_cache.columns:
                    _stats_partidos_cache[col] = pd.to_numeric(
                        _stats_partidos_cache[col], errors="coerce").fillna(0)
            _stats_partidos_cache_time = ahora  # Registrar cuándo se cargó
            return _stats_partidos_cache
    except Exception as e:
        print(f"[STATS-SS] ⚠️ Error cargando stats_partidos.csv: {e}")
    _stats_partidos_cache = None
    return None

def _buscar_stats_equipo_sofascore(equipo: str) -> dict:
    df = _cargar_stats_partidos()
    if df is None:
        return {"xg_avg": 0, "faltas_avg": 0, "partidos": 0}
    equipo_short = equipo[:8].lower() if len(equipo) > 8 else equipo.lower()
    mask_home = df["local"].str.lower().str.contains(equipo_short, na=False)
    mask_away = df["visitante"].str.lower().str.contains(equipo_short, na=False)
    xg_vals, faltas_vals = [], []
    for _, r in df[mask_home].iterrows():
        if r.get("xg_home", 0) > 0: xg_vals.append(float(r["xg_home"]))
        if r.get("faltas_home", 0) > 0: faltas_vals.append(float(r["faltas_home"]))
    for _, r in df[mask_away].iterrows():
        if r.get("xg_away", 0) > 0: xg_vals.append(float(r["xg_away"]))
        if r.get("faltas_away", 0) > 0: faltas_vals.append(float(r["faltas_away"]))
    return {
        "xg_avg": round(sum(xg_vals)/len(xg_vals), 2) if xg_vals else 0,
        "faltas_avg": round(sum(faltas_vals)/len(faltas_vals), 1) if faltas_vals else 0,
        "partidos": len(df[mask_home]) + len(df[mask_away]),
    }


# ═══════════════════════════════════════════
# EXTRAER DATOS DEL REPORTE API
# ═══════════════════════════════════════════

def _extraer_promedios_reporte(reporte: str) -> dict:
    datos = {
        "home_goals_avg": 1.3, "home_conceded_avg": 1.0,
        "away_goals_avg": 1.3, "away_conceded_avg": 1.0,
        "home_corners_avg": 5.0, "away_corners_avg": 4.5,
        "home_corners_contra_avg": 4.5, "away_corners_contra_avg": 5.0,
        "home_cards_avg": 1.8, "away_cards_avg": 1.8,
        "home_name": "Local", "away_name": "Visitante", "liga": "", "hora": "",
    }
    match = re.search(r"PARTIDO:\s*(.+?)\s+vs\s+(.+)", reporte)
    if match:
        datos["home_name"] = match.group(1).strip()
        datos["away_name"] = match.group(2).strip()
    match_liga = re.search(r"LIGA:\s*(.+)", reporte)
    if match_liga:
        datos["liga"] = match_liga.group(1).strip()
    match_hora = re.search(r"HORA:\s*(.+)", reporte)
    if match_hora:
        datos["hora"] = match_hora.group(1).strip()

    # Preparar versiones normalizadas para comparación más robusta
    home_norm = normalizar_nombre(datos["home_name"])
    away_norm = normalizar_nombre(datos["away_name"])
    # Tokens de búsqueda: primeras 2+ palabras significativas del nombre normalizado
    def _tokens_equipo(nombre_norm):
        palabras = [p for p in nombre_norm.split() if len(p) > 2]
        return palabras[:2] if palabras else nombre_norm.split()[:1]
    home_tokens = _tokens_equipo(home_norm)
    away_tokens = _tokens_equipo(away_norm)

    def _es_home(lower_line):
        return any(t in lower_line for t in home_tokens)

    def _es_away(lower_line):
        return any(t in lower_line for t in away_tokens)

    def _extraer_promedio_por_partido(line: str) -> float:
        """
        Extrae el promedio por partido de líneas como:
          'Goles favor: 21 total (0.75/p) | Casa: 12 (0.80/p)'
        Prioriza el patrón (X.XX/p) antes de caer al primer número genérico.
        """
        # Formato: número con decimal seguido de /p  -> '0.75/p'
        m = re.search(r"(\d+\.\d+)/p", line)
        if m:
            return float(m.group(1))
        # Formato entero/p  -> '5/p'
        m = re.search(r"(\d+)/p", line)
        if m:
            return float(m.group(1))
        # Fallback: primer número de la línea (formato antiguo)
        nums = re.findall(r"(\d+\.?\d*)", line)
        return float(nums[0]) if nums else 0.0

    # Rastrear equipo activo por contexto de sección
    # El reporte de sportmonks pone el nombre del equipo en una línea de cabecera
    # y los stats en líneas siguientes SIN el nombre del equipo.
    equipo_activo = None  # "home" | "away" | None

    for line in reporte.split("\n"):
        lower = line.lower()

        # Detectar cabecera de sección de equipo (ej: "📈 STATS TEMPORADA Vasco DA Gama:")
        # o "📐 Vasco DA Gama (últimos 10p):"
        if _es_home(lower) and not _es_away(lower):
            equipo_activo = "home"
        elif _es_away(lower) and not _es_home(lower):
            equipo_activo = "away"
        # Si la línea tiene ambos equipos (ej: el encabezado del partido), resetear
        elif _es_home(lower) and _es_away(lower):
            equipo_activo = None

        # Resetear si llegamos a nueva sección sin nombre de equipo
        if "▬▬▬" in line:
            equipo_activo = None

        # Parsear goles
        if "goles favor" in lower or "goles por partido" in lower:
            val = _extraer_promedio_por_partido(line)
            if val > 0:
                # Primero verificar si la propia línea tiene el nombre del equipo
                if _es_home(lower) and not _es_away(lower):
                    datos["home_goals_avg"] = val
                elif _es_away(lower) and not _es_home(lower):
                    datos["away_goals_avg"] = val
                elif equipo_activo == "home":
                    datos["home_goals_avg"] = val
                elif equipo_activo == "away":
                    datos["away_goals_avg"] = val

        # Parsear corners favor
        if "corners" in lower and "favor" in lower:
            val = _extraer_promedio_por_partido(line)
            if val > 0:
                if _es_home(lower) and not _es_away(lower):
                    datos["home_corners_avg"] = val
                elif _es_away(lower) and not _es_home(lower):
                    datos["away_corners_avg"] = val
                elif equipo_activo == "home":
                    datos["home_corners_avg"] = val
                elif equipo_activo == "away":
                    datos["away_corners_avg"] = val

        # Parsear corners contra
        if "corners" in lower and "contra" in lower:
            val = _extraer_promedio_por_partido(line)
            if val > 0:
                if _es_home(lower) and not _es_away(lower):
                    datos["home_corners_contra_avg"] = val
                elif _es_away(lower) and not _es_home(lower):
                    datos["away_corners_contra_avg"] = val
                elif equipo_activo == "home":
                    datos["home_corners_contra_avg"] = val
                elif equipo_activo == "away":
                    datos["away_corners_contra_avg"] = val

        # Parsear tarjetas
        if "tarjeta" in lower and "por partido" in lower:
            val = _extraer_promedio_por_partido(line)
            if val > 0:
                if _es_home(lower) and not _es_away(lower):
                    datos["home_cards_avg"] = val
                elif _es_away(lower) and not _es_home(lower):
                    datos["away_cards_avg"] = val
                elif equipo_activo == "home":
                    datos["home_cards_avg"] = val
                elif equipo_activo == "away":
                    datos["away_cards_avg"] = val

    return datos


def _extraer_cuotas_reporte(reporte: str) -> dict:
    """Extrae cuotas REALES del reporte (API). Protegido contra sobreescritura de mercados secundarios."""
    cuotas = {}
    mercado_actual = ""
    
    for line in reporte.split("\n"):
        lower = line.lower().strip()
        
        # Detectar la sección del mercado (ej: "📌 Match Winner (Bet365):")
        if "📌" in line:
            mercado_actual = lower
            continue
            
        # Parseo estricto por mercado
        if "match winner" in mercado_actual:
            if lower.startswith("home:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "home_win" not in cuotas: cuotas["home_win"] = float(nums[0])
            elif lower.startswith("draw:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "draw" not in cuotas: cuotas["draw"] = float(nums[0])
            elif lower.startswith("away:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "away_win" not in cuotas: cuotas["away_win"] = float(nums[0])
                
        elif (
            ("goals over/under" in mercado_actual or "goal line" in mercado_actual)
            and "first half" not in mercado_actual
            and "second half" not in mercado_actual
            and "1st half" not in mercado_actual
            and "2nd half" not in mercado_actual
            and "1.ª parte" not in mercado_actual
            and "2.ª parte" not in mercado_actual
            and "primera parte" not in mercado_actual
            and "segunda parte" not in mercado_actual
            and "corners" not in mercado_actual
            and "corner" not in mercado_actual
            and "cards" not in mercado_actual
            and "card" not in mercado_actual
            and "tarjet" not in mercado_actual
            and "booking" not in mercado_actual
            and "player" not in mercado_actual
            and "jugador" not in mercado_actual
            and "total - home" not in mercado_actual
            and "total - away" not in mercado_actual
            and "home team" not in mercado_actual
            and "away team" not in mercado_actual
            and "equipo local" not in mercado_actual
            and "equipo visitante" not in mercado_actual
            and "team total" not in mercado_actual
        ):
            if "over" in lower and "@" in lower:
                match = re.search(r"over\s+(\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"over_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
            elif "under" in lower and "@" in lower:
                match = re.search(r"under\s+(\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"under_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
                    
        elif "both teams" in mercado_actual or "btts" in mercado_actual:
            if "yes:" in lower and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "btts_yes" not in cuotas: cuotas["btts_yes"] = float(nums[0])
                
        elif "corners over/under" in mercado_actual or "total corners" in mercado_actual:
            if "over" in lower and "@" in lower:
                match = re.search(r"over\s+(\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"corners_over_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
            elif "under" in lower and "@" in lower:
                match = re.search(r"under\s+(\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"corners_under_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
                    
        elif "double chance" in mercado_actual and "first half" not in mercado_actual:
            if "home/draw:" in lower and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "dc_home_draw" not in cuotas:
                    cuotas["dc_home_draw"] = float(nums[0])
            elif "home/away:" in lower and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "dc_home_away" not in cuotas:
                    cuotas["dc_home_away"] = float(nums[0])
            elif "draw/away:" in lower and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "dc_draw_away" not in cuotas:
                    cuotas["dc_draw_away"] = float(nums[0])

        elif "asian handicap" in mercado_actual and "first half" not in mercado_actual and "corners" not in mercado_actual and "cards" not in mercado_actual:
            # Matches format like: "Home -1.5: @2.10" or "Away +0.5: @1.80"
            if "home" in lower and "@" in lower:
                match = re.search(r"home\s+([+-]?\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"ah_home_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
            elif "away" in lower and "@" in lower:
                match = re.search(r"away\s+([+-]?\d+\.?\d*).*?@(\d+\.?\d*)", lower)
                if match:
                    k = f"ah_away_{match.group(1)}"
                    if k not in cuotas: cuotas[k] = float(match.group(2))
                    
        elif "1st half winner" in mercado_actual or "half time result" in mercado_actual:
            if lower.startswith("home:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "ht_home_win" not in cuotas: cuotas["ht_home_win"] = float(nums[0])
            elif lower.startswith("draw:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "ht_draw" not in cuotas: cuotas["ht_draw"] = float(nums[0])
            elif lower.startswith("away:") and "@" in lower:
                nums = re.findall(r"@(\d+\.?\d*)", line)
                if nums and "ht_away_win" not in cuotas: cuotas["ht_away_win"] = float(nums[0])

    return cuotas


def _extraer_jugadores_reporte(reporte: str) -> list:
    """Fallback: jugadores del reporte API si no hay en DB."""
    jugadores = []
    in_jugadores = False
    for line in reporte.split("\n"):
        if "JUGADORES CLAVE" in line:
            in_jugadores = True
            continue
        if in_jugadores and "▬▬▬" in line:
            in_jugadores = False
            continue
        if in_jugadores and line.strip():
            disp_match = re.search(r"(\d+\.?\d*)\s*disp.*arco", line.lower())
            name_match = re.search(r"[👤⭐🔫]\s*(.+?):", line)
            if name_match and disp_match:
                jugadores.append({
                    "nombre": name_match.group(1).strip(),
                    "disparos_arco_avg": float(disp_match.group(1))
                })
    return jugadores


def _extraer_nombres_jugadores_reporte(reporte: str) -> list:
    """
    Saca nombres de jugadores actuales desde bloques de jugadores del reporte.
    Sirve para priorizar nombres vigentes por encima de históricos viejos.
    """
    nombres = []
    in_jugadores = False
    for line in reporte.split("\n"):
        if "JUGADORES CLAVE" in line or "FOTMOB JUGADORES VIGENTES" in line:
            in_jugadores = True
            continue
        if in_jugadores and "▬▬▬" in line:
            in_jugadores = False
            continue
        if not in_jugadores:
            continue

        raw = line.strip()
        if not raw or raw.startswith(("🎯", "⚽", "🟨")):
            continue

        if "," in raw and ":" not in raw:
            for nombre in raw.split(","):
                limpio = nombre.strip()
                if len(limpio) >= 3:
                    nombres.append(limpio)
            continue

        match = re.match(r"^[^\wÁÉÍÓÚÜÑáéíóúüñ]*\s*([^:(]+?)(?:\s*\(|:)", raw)
        if match:
            nombre = match.group(1).strip()
            if len(nombre) >= 3:
                nombres.append(nombre)

    vistos = set()
    salida = []
    for nombre in nombres:
        key = normalizar_nombre(nombre)
        if key and key not in vistos:
            vistos.add(key)
            salida.append(nombre)
    return salida


def _extraer_nombres_alineaciones_reporte(reporte: str) -> list:
    """
    Saca nombres desde el bloque ALINEACIONES del reporte.
    Si hay alineaciones confirmadas, esta es la fuente más fuerte para saber quién sigue vigente.
    """
    nombres = []
    in_alineaciones = False

    for line in reporte.split("\n"):
        if "ALINEACIONES" in line:
            in_alineaciones = True
            continue
        if in_alineaciones and "▬▬▬" in line:
            in_alineaciones = False
            continue
        if not in_alineaciones:
            continue

        raw = line.strip()
        if not raw or "CONFIRMADAS" in raw or "NO CONFIRMADAS" in raw:
            continue
        if ":" not in raw:
            continue

        _, tail = raw.split(":", 1)
        for nombre in tail.split(","):
            limpio = nombre.strip()
            if len(limpio) >= 3:
                nombres.append(limpio)

    vistos = set()
    salida = []
    for nombre in nombres:
        key = normalizar_nombre(nombre)
        if key and key not in vistos:
            vistos.add(key)
            salida.append(nombre)
    return salida


def _extraer_contexto_fotmob_reporte(reporte: str) -> str:
    """
    Extrae solo las líneas útiles del enriquecimiento FotMob para dárselas
    de forma explícita al presentador final.
    """
    claves = (
        "FOTMOB INSIGHTS",
        "FOTMOB CONTEXTO",
        "FOTMOB JUGADORES VIGENTES",
        "Últimos cruces:",
        "Referencias arriba:",
        "forma:",
        "FotMob bajas:",
        "probable XI FotMob",
        "bajas FotMob:",
        "H2H ",
    )
    out = []
    for raw in reporte.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if any(k.lower() in line.lower() for k in claves):
            out.append(line)
    return "\n".join(out[:18])


def _buscar_linea_reporte(reporte: str, *claves: str) -> str:
    contexto_fotmob = _extraer_contexto_fotmob_reporte(reporte or "")
    fuentes = []
    if contexto_fotmob:
        fuentes.extend(contexto_fotmob.splitlines())
    fuentes.extend((reporte or "").splitlines())
    for raw in fuentes:
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if any(clave.lower() in low for clave in claves):
            return line
    return ""


def _priorizar_jugadores_vigentes(jugadores_db: list, nombres_actuales: list) -> list:
    """
    Si el reporte ya trae plantilla/figuras actuales, prioriza esos nombres en el radar.
    Así reducimos mezclas de temporadas viejas.
    """
    if not jugadores_db or not nombres_actuales:
        return jugadores_db

    def _mismo_jugador(nombre_a: str, nombre_b: str) -> bool:
        a = normalizar_nombre(nombre_a)
        b = normalizar_nombre(nombre_b)
        if not a or not b:
            return False
        if a == b:
            return True

        toks_a = [t for t in a.split() if len(t) >= 2]
        toks_b = [t for t in b.split() if len(t) >= 2]
        if not toks_a or not toks_b:
            return False

        # Coincidencia por apellido
        if toks_a[-1] == toks_b[-1]:
            ini_a = toks_a[0][0]
            ini_b = toks_b[0][0]
            return ini_a == ini_b or len(set(toks_a) & set(toks_b)) >= 2

        return len(set(toks_a) & set(toks_b)) >= 2

    vigentes, resto = [], []

    for j in jugadores_db:
        nombre = j.get("jugador", "")
        if any(_mismo_jugador(nombre, actual) for actual in nombres_actuales):
            vigentes.append(j)
        else:
            resto.append(j)

    # Si encontramos nombres vigentes del partido, preferimos callar el ruido histórico.
    if len(vigentes) >= 2:
        return vigentes
    if vigentes:
        return vigentes
    return jugadores_db


def _filtrar_jugadores_vigentes_estricto(jugadores_db: list, nombres_actuales: list) -> list:
    """
    Si ya tenemos una lista decente de nombres actuales del partido,
    no dejamos pasar jugadores que no hagan match razonable.
    """
    if not jugadores_db or len(nombres_actuales or []) < 6:
        return jugadores_db

    def _mismo_jugador(nombre_a: str, nombre_b: str) -> bool:
        a = normalizar_nombre(nombre_a)
        b = normalizar_nombre(nombre_b)
        if not a or not b:
            return False
        if a == b:
            return True

        toks_a = [t for t in a.split() if len(t) >= 2]
        toks_b = [t for t in b.split() if len(t) >= 2]
        if not toks_a or not toks_b:
            return False

        comunes = len(set(toks_a) & set(toks_b))
        if comunes >= 2:
            return True

        if toks_a[-1] == toks_b[-1]:
            return toks_a[0][0] == toks_b[0][0]

        return False

    filtrados = []
    for j in jugadores_db:
        nombre = j.get("jugador", "")
        if any(_mismo_jugador(nombre, actual) for actual in nombres_actuales):
            filtrados.append(j)

    return filtrados if filtrados else jugadores_db


def _resolver_nombre_vigente(nombre_base: str, nombres_actuales: list) -> str:
    """
    Si el histórico trae una variante y el reporte/FotMob trae el nombre actual,
    preferimos la versión actual para mostrar y para buscar cuota real.
    """
    if not nombre_base or not nombres_actuales:
        return nombre_base

    base = normalizar_nombre(nombre_base)
    base_tokens = [t for t in base.split() if len(t) >= 2]
    if not base_tokens:
        return nombre_base

    mejor = nombre_base
    mejor_score = 0

    for actual in nombres_actuales:
        act = normalizar_nombre(actual)
        act_tokens = [t for t in act.split() if len(t) >= 2]
        if not act_tokens:
            continue

        score = 0
        if act == base:
            return actual
        if act_tokens[-1] == base_tokens[-1]:
            score += 3
        comunes = len(set(base_tokens) & set(act_tokens))
        score += comunes * 2
        if base_tokens[0][0] == act_tokens[0][0]:
            score += 1
        if score > mejor_score:
            mejor_score = score
            mejor = actual

    return mejor if mejor_score >= 3 else nombre_base


def _formatear_nombre_prop_betplay(player_key: str) -> str:
    txt = str(player_key or "").replace('"', "").replace("'", "").strip()
    if not txt:
        return ""
    lowers = {"da", "de", "do", "dos", "das", "di", "del", "la", "las", "los"}
    parts = []
    for p in txt.split():
        parts.append(p if p.lower() in lowers else p.capitalize())
    return " ".join(parts)


def _score_match_jugador_prop(prop_name: str, candidate_name: str) -> float:
    prop_norm = _betplay_norm(prop_name)
    cand_norm = normalizar_nombre(candidate_name)
    if not prop_norm or not cand_norm:
        return 0.0
    if prop_norm == cand_norm:
        return 10.0

    prop_tokens = [t for t in prop_norm.split() if len(t) >= 3]
    cand_tokens = [t for t in cand_norm.split() if len(t) >= 3]
    if not prop_tokens or not cand_tokens:
        return 0.0

    comunes = len(set(prop_tokens) & set(cand_tokens))
    ratio = SequenceMatcher(None, prop_norm, cand_norm).ratio()
    same_last = prop_tokens[-1] == cand_tokens[-1]
    same_first = prop_tokens[0] == cand_tokens[0]
    same_initial = prop_tokens[0][0] == cand_tokens[0][0]
    contains = prop_norm in cand_norm or cand_norm in prop_norm

    # Regla clave: apellido solo no basta. Necesitamos 2 tokens comunes
    # o una coincidencia muy fuerte del nombre completo.
    if comunes >= 2:
        score = 6.0 + comunes + ratio
        if same_last:
            score += 1.0
        if same_first:
            score += 0.5
        return round(score, 4)

    if same_last and contains:
        return round(5.0 + ratio, 4)

    if same_last and (same_first or same_initial) and ratio >= 0.72:
        return round(4.5 + ratio, 4)

    return 0.0


def _extraer_nombres_por_equipo_reporte(reporte: str, home: str, away: str) -> dict:
    home_names = []
    away_names = []
    home_norm = normalizar_nombre(home)
    away_norm = normalizar_nombre(away)

    def _append_many(bucket: list, raw_names):
        for raw in raw_names:
            name = str(raw or "").strip()
            if len(name) >= 3:
                bucket.append(name)

    in_alineaciones = False
    current_team = None

    for raw in (reporte or "").splitlines():
        line = raw.strip()
        if not line:
            continue

        if "ALINEACIONES" in line:
            in_alineaciones = True
            continue
        if in_alineaciones and "▬▬▬" in line:
            in_alineaciones = False
            continue
        if in_alineaciones and ":" in line:
            head, tail = line.split(":", 1)
            head_norm = normalizar_nombre(head)
            names = [x.strip() for x in tail.split(",") if x.strip()]
            if home_norm in head_norm or _team_matches_strict(head, home):
                _append_many(home_names, names)
            elif away_norm in head_norm or _team_matches_strict(head, away):
                _append_many(away_names, names)

        if "JUGADORES CLAVE" in line:
            current_team = None
            if home_norm in normalizar_nombre(line) or _team_matches_strict(line, home):
                current_team = home
            elif away_norm in normalizar_nombre(line) or _team_matches_strict(line, away):
                current_team = away
            continue
        if current_team and "▬▬▬" in line:
            current_team = None
            continue
        if current_team:
            match = re.match(r"^[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ]*([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][^:(]+?)(?:\s*\(|:)", line)
            if match:
                if current_team == home:
                    home_names.append(match.group(1).strip())
                else:
                    away_names.append(match.group(1).strip())

    def _dedupe(values: list) -> list:
        out = []
        seen = set()
        for v in values:
            key = normalizar_nombre(v)
            if key and key not in seen:
                seen.add(key)
                out.append(v)
        return out

    return {home: _dedupe(home_names), away: _dedupe(away_names)}


def _construir_props_betplay_por_equipo(
    cuotas_api: dict,
    cuotas_fuente: dict,
    home: str,
    away: str,
    jugadores_db: list,
    reporte: str,
) -> dict:
    props = {
        home: {"shots": [], "cards": []},
        away: {"shots": [], "cards": []},
    }
    names_by_team = _extraer_nombres_por_equipo_reporte(reporte, home, away)
    stats_by_team = {home: [], away: []}

    for j in jugadores_db or []:
        team_name = str(j.get("equipo", "") or "")
        if _team_matches_strict(team_name, home):
            stats_by_team[home].append(j)
            names_by_team[home].append(j.get("jugador", ""))
        elif _team_matches_strict(team_name, away):
            stats_by_team[away].append(j)
            names_by_team[away].append(j.get("jugador", ""))

    for team in (home, away):
        deduped = []
        seen = set()
        for name in names_by_team[team]:
            key = normalizar_nombre(name)
            if key and key not in seen:
                seen.add(key)
                deduped.append(name)
        names_by_team[team] = deduped

    def _assign_team(player_key: str) -> tuple[str | None, str | None, float]:
        best_team = None
        best_name = None
        best_score = 0.0
        for team in (home, away):
            for candidate in names_by_team[team]:
                score = _score_match_jugador_prop(player_key, candidate)
                if score > best_score:
                    best_score = score
                    best_team = team
                    best_name = candidate
        if best_score >= 3.0:
            return best_team, best_name, best_score
        return None, None, best_score

    def _best_stats(team: str, player_key: str):
        best = None
        best_score = 0.0
        for row in stats_by_team.get(team, []):
            score = _score_match_jugador_prop(player_key, row.get("jugador", ""))
            if score > best_score:
                best = row
                best_score = score
        return best if best_score >= 3.0 else None

    seen_shots = {home: set(), away: set()}
    seen_cards = {home: set(), away: set()}

    for key, cuota in (cuotas_api or {}).items():
        if cuotas_fuente.get(key) != "betplay" or float(cuota or 0) < 1.01:
            continue

        if str(key).startswith("player_sot::"):
            parts = str(key).split("::")
            if len(parts) < 3:
                continue
            player_key = parts[1]
            line_txt = parts[2]
            if line_txt not in {"0.5", "1", "1.0"}:
                continue
            team, _, _ = _assign_team(player_key)
            if not team:
                continue
            stats = _best_stats(team, player_key)
            dedup_key = int(stats.get("player_id", 0) or 0) if stats else player_key
            if dedup_key in seen_shots[team]:
                continue
            seen_shots[team].add(dedup_key)
            avg = float(stats.get("avg_arco", 0) or 0) if stats else 0.0
            prob = probabilidades_jugador(avg, "disparos_arco").get("over_05", 0) if avg > 0 else 0.0
            props[team]["shots"].append({
                "player_id": int(stats.get("player_id", 0) or 0) if stats else 0,
                "team_id": int(stats.get("team_id", 0) or 0) if stats else 0,
                "nombre": stats.get("jugador") if stats else _formatear_nombre_prop_betplay(player_key),
                "cuota": round(float(cuota), 2),
                "linea": "+0.5 al arco",
                "avg": round(avg, 2),
                "prob": round(prob, 1),
            })

        elif str(key).startswith("player_card::"):
            parts = str(key).split("::")
            if len(parts) < 2:
                continue
            player_key = parts[1]
            team, _, _ = _assign_team(player_key)
            if not team:
                continue
            stats = _best_stats(team, player_key)
            dedup_key = int(stats.get("player_id", 0) or 0) if stats else player_key
            if dedup_key in seen_cards[team]:
                continue
            seen_cards[team].add(dedup_key)
            avg = float(stats.get("avg_amarillas", 0) or 0) if stats else 0.0
            prob = probabilidades_jugador(avg, "tarjetas").get("over_05", 0) if avg > 0 else 0.0
            props[team]["cards"].append({
                "player_id": int(stats.get("player_id", 0) or 0) if stats else 0,
                "team_id": int(stats.get("team_id", 0) or 0) if stats else 0,
                "nombre": stats.get("jugador") if stats else _formatear_nombre_prop_betplay(player_key),
                "cuota": round(float(cuota), 2),
                "linea": "tarjeta",
                "avg": round(avg, 2),
                "prob": round(prob, 1),
            })

    for team in (home, away):
        props[team]["shots"].sort(
            key=lambda x: (
                1 if x.get("prob", 0) > 0 else 0,
                float(x.get("prob", 0) or 0),
                float(x.get("avg", 0) or 0),
                -float(x.get("cuota", 0) or 0),
            ),
            reverse=True,
        )
        props[team]["cards"].sort(
            key=lambda x: (
                1 if x.get("prob", 0) > 0 else 0,
                float(x.get("prob", 0) or 0),
                float(x.get("avg", 0) or 0),
                -float(x.get("cuota", 0) or 0),
            ),
            reverse=True,
        )

    return props


def _mercado_apto_combinada(m: dict) -> bool:
    tipo = str(m.get("tipo", ""))
    nombre = str(m.get("nombre", ""))
    cuota = float(m.get("cuota", 0) or 0)
    valor = float(m.get("valor", 0) or 0)

    if cuota <= 1.0 or cuota > CUOTA_MAXIMA_GRINDING:
        return False
    if valor < max(VALOR_MINIMO, 6.0):
        return False

    # La combinada debe priorizar mercados de partido; no props de jugador.
    if tipo in {"🔫", "🟨", "⏱️"}:
        return False
    if "tarjeta" in nombre.lower():
        return False

    return True


def _seleccionar_pata_combinada(mercados: list) -> dict | None:
    if not mercados:
        return None

    preferidos = [m for m in mercados if _mercado_apto_combinada(m)]
    if preferidos:
        preferidos.sort(key=lambda m: (float(m.get("valor", 0) or 0), float(m.get("prob_poisson", 0) or 0)), reverse=True)
        return preferidos[0]

    return None


def _seleccionar_patas_mismo_partido(mercados: list, max_patas: int = 3) -> list:
    if not mercados:
        return []

    candidatos = [dict(m) for m in mercados if _mercado_apto_combinada(m)]
    if not candidatos:
        return []

    # Evita duplicados casi iguales dentro del mismo juego.
    usados = set()
    patas = []
    for m in sorted(candidatos, key=lambda x: (float(x.get("valor", 0) or 0), float(x.get("prob_poisson", 0) or 0)), reverse=True):
        nombre = str(m.get("nombre", "")).lower()
        firma = None
        if "corner" in nombre:
            firma = "corners"
        elif "ambos anotan" in nombre:
            firma = "btts"
        elif "doble oportunidad" in nombre:
            firma = "dc"
        elif "victoria" in nombre or nombre == "empate":
            firma = "1x2"
        elif "goles" in nombre:
            firma = "goals"
        else:
            firma = nombre

        if firma in usados:
            continue
        usados.add(firma)
        patas.append(m)
        if len(patas) >= max_patas:
            break

    return patas


# ═══════════════════════════════════════════
# CALCULAR MERCADOS CON POISSON
# ═══════════════════════════════════════════

def calcular_mercados_con_valor(reporte: str, modo: str = "grinding") -> dict:
    """
    Poisson calcula TODO con datos reales.
    Cuotas: en prepartido solo recomienda con cuota real de BetPlay.
    Retorna mercados con valor real + datos para Claude.
    """
    datos = _extraer_promedios_reporte(reporte)
    cuotas_api = _extraer_cuotas_reporte(reporte)
    jugadores_reporte = _extraer_jugadores_reporte(reporte)
    nombres_actuales = _extraer_nombres_jugadores_reporte(reporte)
    nombres_alineacion = _extraer_nombres_alineaciones_reporte(reporte)
    nombres_vigentes = nombres_alineacion if len(nombres_alineacion) >= 6 else (nombres_alineacion + nombres_actuales)
    tendencias = obtener_tendencias(datos["liga"])
    cuotas_fuente = {k: "api" for k in cuotas_api}

    cuotas_betplay = _obtener_cuotas_betplay_directas(
        datos["home_name"], datos["away_name"], datos["liga"]
    )
    if cuotas_betplay:
        cuotas_api.update(cuotas_betplay)
        for k in cuotas_betplay:
            cuotas_fuente[k] = "betplay"

    if os.getenv("BOT_DEBUG") == "1":
        n_betplay = sum(1 for k, src in cuotas_fuente.items() if src == "betplay")
        n_player_sot = sum(1 for k, src in cuotas_fuente.items() if src == "betplay" and str(k).startswith("player_sot::"))
        n_player_card = sum(1 for k, src in cuotas_fuente.items() if src == "betplay" and str(k).startswith("player_card::"))
        print(
            f"[PREMATCH][DEBUG] {datos['home_name']} vs {datos['away_name']} | liga={datos['liga']} | "
            f"betplay_keys={n_betplay} player_sot={n_player_sot} player_card={n_player_card}"
        )
        for clave_dbg in ("over_1.5", "under_3.5", "btts_yes"):
            if clave_dbg in cuotas_api:
                print(
                    f"[PREMATCH][DEBUG] cuota {clave_dbg}={cuotas_api.get(clave_dbg)} "
                    f"fuente={cuotas_fuente.get(clave_dbg, 'desconocida')}"
                )

    ss_home = _buscar_stats_equipo_sofascore(datos["home_name"])
    ss_away = _buscar_stats_equipo_sofascore(datos["away_name"])

    es_elite = any(e in datos["liga"].lower() for e in
                   ["champions", "libertadores", "europa league", "sudamericana"])

    home_xg, away_xg = calcular_goles_esperados(
        datos["home_goals_avg"], datos["home_conceded_avg"],
        datos["away_goals_avg"], datos["away_conceded_avg"],
        xg_home_real=ss_home.get("xg_avg", 0),
        xg_away_real=ss_away.get("xg_avg", 0),
        es_elite=es_elite
    )
    goles = probabilidades_goles(home_xg, away_xg)
    corners = probabilidades_corners(
        datos["home_corners_avg"], datos["away_corners_avg"],
        datos["home_corners_contra_avg"], datos["away_corners_contra_avg"]
    )
    tarjetas = probabilidades_tarjetas(
        datos["home_cards_avg"], datos["away_cards_avg"],
        home_fouls_avg=ss_home.get("faltas_avg", 0),
        away_fouls_avg=ss_away.get("faltas_avg", 0),
        es_elite=es_elite
    )

    modo = {
        "conservador": "grinding",
        "balanceado": "grinding",
        "agresivo": "bonos",
    }.get(modo, modo)

    if modo == "grinding":
        # Grinding debe ser prudente, pero no tan duro que elimine jugadas reales
        # de BetPlay en rango medio (ej. 2.10 - 2.80) que sí pueden tener valor.
        min_prob, min_valor, max_cuota = 55.0, VALOR_MINIMO, CUOTA_MAXIMA_GRINDING
    elif modo == "bonos":
        min_prob, min_valor, max_cuota = 35.0, 8.0, 10.0
    else:
        min_prob, min_valor, max_cuota = 55.0, VALOR_MINIMO, 5.0

    mercados = []

    def _score_principal(m):
        """
        Reordena la jugada principal con criterio más humano:
        no basta el valor bruto, también importa si el mercado es creíble
        como lectura central del partido.
        """
        score = float(m.get("valor", 0))
        tipo = m.get("tipo", "")
        nombre = m.get("nombre", "")
        cuota = float(m.get("cuota", 0) or 0)

        # Preferencia por mercados de partido sobre mercados demasiado blandos.
        if tipo == "⚽":
            score += 4.0
        elif tipo == "🏆":
            score += 3.5
        elif tipo == "⚖️":
            score += 3.0
        elif tipo == "🟨":
            score += 2.0
        elif tipo == "📐":
            score += 1.0
        elif tipo == "🔫":
            score += 0.5

        # Cuotas demasiado bajas rara vez deben ser la principal.
        if cuota < 1.15:
            score -= 5.0
        elif cuota < 1.25:
            score -= 3.0
        elif cuota < 1.35:
            score -= 1.5
        elif 1.45 <= cuota <= 3.20:
            score += 1.0

        # Penalizar corners suaves como principal salvo que rompan el partido.
        if tipo == "📐" and cuota < 1.35:
            score -= 3.5
        if tipo == "📐" and any(x in nombre for x in ["7.5", "8.5"]):
            score -= 1.0

        # Penalizar tiros de jugador muy suaves como principal.
        if tipo == "🔫" and "+0.5" in nombre and cuota < 1.15:
            score -= 4.0

        # Bonus a mercados más interpretables como lectura central.
        if any(x in nombre for x in ["Menos de 2.5", "Menos de 3.5", "Ambos Anotan", "Victoria", "Doble Oportunidad"]):
            score += 1.5

        return round(score, 2)

    def _cuota_usar(prob, clave_api):
        """Modo estricto: solo recomienda si la cuota viene directa de BetPlay."""
        c = cuotas_api.get(clave_api, 0)
        if c >= 1.01 and cuotas_fuente.get(clave_api) == "betplay":
            return round(c, 2)
        return 0

    def _cuota_corners(prob, *claves_api):
        """Modo estricto: corners solo si la cuota viene directa de BetPlay."""
        for clave in claves_api:
            c = cuotas_api.get(clave, 0)
            if c >= 1.01 and cuotas_fuente.get(clave) == "betplay":
                return round(c, 2)
        return 0

    def _agregar(nombre, tipo, prob, cuota, tend_key="", extra=""):
        if prob < min_prob or cuota <= 0:
            return
        if cuota > max_cuota:
            return
        if modo == "grinding" and cuota < CUOTA_MINIMA_GRINDING:
            return
        valor = calcular_valor(prob, cuota)
        if valor < min_valor:
            return
        tend = tendencias.get(tend_key, {})
        if "EVITAR" in tend.get("nota", ""):
            return
        mercados.append({
            "nombre": nombre, "tipo": tipo,
            "cuota": cuota, "prob_poisson": round(prob, 1),
            "valor": round(valor, 1),
            "tendencia": tend.get("nota", ""),
            "precision_backtest": tend.get("precision", 0),
            "extra": extra,
        })

    # ═══ GOLES ═══
    _agregar("Mas de 1.5 Goles",  "⚽", goles.get("over_15",0),  _cuota_usar(goles.get("over_15",0),  "over_1.5"),  "Over 1.5 Goles")
    _agregar("Mas de 2.5 Goles",  "⚽", goles.get("over_25",0),  _cuota_usar(goles.get("over_25",0),  "over_2.5"),  "Over 2.5 Goles")
    _agregar("Mas de 3.5 Goles",  "⚽", goles.get("over_35",0),  _cuota_usar(goles.get("over_35",0),  "over_3.5"),  "Over 3.5 Goles")
    _agregar("Menos de 2.5 Goles","⚽", goles.get("under_25",0), _cuota_usar(goles.get("under_25",0), "under_2.5"), "Under 2.5 Goles")
    _agregar("Menos de 3.5 Goles","⚽", goles.get("under_35",0), _cuota_usar(goles.get("under_35",0), "under_3.5"), "Under 3.5 Goles")

    # ═══ BTTS ═══
    _agregar("Ambos Anotan Si", "⚽", goles.get("btts_yes",0), _cuota_usar(goles.get("btts_yes",0), "btts_yes"), "BTTS")

    # ═══ 1X2 ═══
    _agregar(f"Victoria {datos['home_name']}", "🏆", goles.get("home_win",0), _cuota_usar(goles.get("home_win",0), "home_win"))
    _agregar("Empate",                          "🏆", goles.get("draw",0),     _cuota_usar(goles.get("draw",0),     "draw"))
    _agregar(f"Victoria {datos['away_name']}", "🏆", goles.get("away_win",0), _cuota_usar(goles.get("away_win",0), "away_win"))

    # ═══ CORNERS ═══
    _agregar("Mas de 8.5 Corners", "📐", corners.get("over_85",0),
             _cuota_corners(corners.get("over_85",0), "corners_over_8.5", "corners_over_8"),
             "Corners +8.5")
    _agregar("Mas de 9.5 Corners", "📐", corners.get("over_95",0),
             _cuota_corners(corners.get("over_95",0), "corners_over_9.5", "corners_over_9"),
             "Corners +9.5")
    _agregar("Mas de 7.5 Corners", "📐", corners.get("over_75",0),
             _cuota_corners(corners.get("over_75",0), "corners_over_7.5", "corners_over_7"),
             "Corners +7.5")

    # ═══ MERCADOS SECUNDARIOS DE LA API (+EV EXOTICOS) ═══
    for key, cuota in cuotas_api.items():
        if cuota <= 1.0 or cuota > max_cuota or (modo == "grinding" and cuota < CUOTA_MINIMA_GRINDING):
            continue
        if cuotas_fuente.get(key) != "betplay":
            continue
        cuota_b = round(cuota, 2)
        
        # Corners Dinamicos (API)
        if key.startswith("corners_over_"):
            try:
                linea = float(key.replace("corners_over_", ""))
                # Hacemos cruce basico con nuestro Poisson de corners (q estima 7.5, 8.5, 9.5)
                if linea == 7.5: p = corners.get("over_75",0)
                elif linea == 8.5: p = corners.get("over_85",0)
                elif linea == 9.5: p = corners.get("over_95",0)
                else: p = 0
                if p >= min_prob: _agregar(f"Mas de {linea} Corners (API)", "📐", p, cuota_b)
            except: pass
            
        # ASIAN HANDICAP
        elif key.startswith("ah_home_"):
            try:
                linea = float(key.replace("ah_home_", ""))
                if linea == -1.5:  # Debe ganar por 2. Equivalente a un Over estricto o win por goleada
                    p = goles.get("home_win",0) * 0.45 # Estimacion ultra conservadora de ganar por 2
                    if p >= min_prob: _agregar(f"Asian H. Local {linea}", "⚖️", p, cuota_b)
                elif linea == -0.5: # Literalmente Match Winner
                    p = goles.get("home_win",0)
                    if p >= min_prob: _agregar(f"Asian H. Local -0.5", "⚖️", p, cuota_b)
            except: pass
            
        # HALF TIME
        elif key == "ht_home_win":
            p = goles.get("home_win",0) * 0.55 # Gana al descanso suele ser ~55% de la prob total de ganar
            if p >= min_prob: _agregar(f"1ra Mitad: Local", "⏱️", p, cuota_b)
        elif key == "ht_away_win":
            p = goles.get("away_win",0) * 0.55
            if p >= min_prob: _agregar(f"1ra Mitad: Visitante", "⏱️", p, cuota_b)

    # ═══ TARJETAS ═══
    # Tarjetas: si luego conectamos cuota real BetPlay, vuelven a entrar.

    # ═══ DOBLE OPORTUNIDAD REAL ═══
    cuota_dc = _cuota_usar(goles.get("home_draw", 0), "dc_home_draw")
    _agregar("Doble Oportunidad Local", "⚖️", goles.get("home_draw", 0), cuota_dc, "Doble Oportunidad")

    # ═══ JUGADORES DB ═══
    jugadores_db = _buscar_jugadores_sofascore(datos["home_name"], datos["away_name"], datos["liga"])
    jugadores_db_base = list(jugadores_db)
    jugadores_db = _priorizar_jugadores_vigentes(jugadores_db, nombres_vigentes)
    jugadores_db = _filtrar_jugadores_vigentes_estricto(jugadores_db, nombres_vigentes)
    tend_05 = tendencias.get("Jugador +0.5 Disparos Arco", {})
    tend_15 = tendencias.get("Jugador +1.5 Disparos Arco", {})

    def _cuota_jugador_directa(nombre_jugador: str, threshold: str | None = None, card: bool = False) -> float:
        for key in _player_key_candidates(nombre_jugador, threshold, card):
            c = cuotas_api.get(key, 0)
            if c >= 1.01 and cuotas_fuente.get(key) == "betplay":
                return round(c, 2)
        nombre_norm = _betplay_norm(nombre_jugador)
        toks = [t for t in nombre_norm.split() if len(t) >= 4]
        if not toks:
            return 0
        prefix = "player_card::" if card else "player_sot::"
        for key, c in cuotas_api.items():
            if cuotas_fuente.get(key) != "betplay" or c < 1.01 or not str(key).startswith(prefix):
                continue
            parts = str(key).split("::")
            if card:
                player_part = parts[1] if len(parts) >= 2 else ""
            else:
                if threshold is not None and len(parts) >= 3 and parts[2] not in {threshold, "1", "1.0", "2", "2.0", "3", "3.0"}:
                    continue
                player_part = parts[1] if len(parts) >= 3 else ""
            if toks[-1] in player_part and any(tok in player_part for tok in toks[:-1]):
                return round(c, 2)
        return 0

    for j in jugadores_db[:10]:
        avg_arco = float(j.get("avg_arco", 0) or 0)
        avg_amar = float(j.get("avg_amarillas", 0) or 0)
        if (avg_arco <= 0 and avg_amar <= 0) or j["partidos"] < 3:
            continue
        nombre = _resolver_nombre_vigente(j["jugador"], nombres_vigentes)
        alerta = " 🟨" if avg_amar > 0.30 else ""

        if avg_arco > 0:
            pj_arco = probabilidades_jugador(avg_arco, "disparos_arco")
            extra_arco = f"Prom: {avg_arco:.1f} al arco/p ({j['partidos']}p)"

            for threshold, prob_key, tend in [
                ("0.5", "over_05", tend_05),
                ("1.5", "over_15", tend_15),
            ]:
                prob = pj_arco.get(prob_key, 0)
                if prob < min_prob:
                    continue
                cuota_real = 0
                for key in _player_key_candidates(nombre, threshold):
                    c = cuotas_api.get(key, 0)
                    if c >= 1.01 and cuotas_fuente.get(key) == "betplay":
                        cuota_real = round(c, 2)
                        break
                if not cuota_real:
                    continue
                if calcular_valor(prob, cuota_real) >= min_valor and (modo != "grinding" or (cuota_real <= max_cuota and cuota_real >= CUOTA_MINIMA_GRINDING)):
                    mercados.append({
                        "nombre": f"🔫 {nombre}{alerta} +{threshold} Disparos Arco",
                        "tipo": "🔫", "cuota": cuota_real,
                        "prob_poisson": round(prob, 1), "valor": round(calcular_valor(prob, cuota_real), 1),
                        "tendencia": tend.get("nota", ""), "precision_backtest": tend.get("precision", 0),
                        "extra": extra_arco,
                    })

        if avg_amar >= 0.22:
            prob_card = probabilidades_jugador(avg_amar, "tarjetas").get("over_05", 0)
            if prob_card >= min_prob:
                cuota_card = 0
                for key in _player_key_candidates(nombre, card=True):
                    c = cuotas_api.get(key, 0)
                    if c >= 1.01 and cuotas_fuente.get(key) == "betplay":
                        cuota_card = round(c, 2)
                        break
                extra_card = f"Prom: {avg_amar:.2f} amarillas/p ({j['partidos']}p)"
                if cuota_card and calcular_valor(prob_card, cuota_card) >= min_valor and (modo != "grinding" or (cuota_card <= max_cuota and cuota_card >= CUOTA_MINIMA_GRINDING)):
                    mercados.append({
                        "nombre": f"🟨 {nombre} tarjeta",
                        "tipo": "🟨", "cuota": cuota_card,
                        "prob_poisson": round(prob_card, 1), "valor": round(calcular_valor(prob_card, cuota_card), 1),
                        "tendencia": "", "precision_backtest": 0,
                        "extra": extra_card,
                    })

    # Fallback jugadores reporte API: solo si además encontramos cuota real de BetPlay.
    for j in jugadores_reporte[:4]:
        nombre = j["nombre"]
        ya = any(nombre.lower() in m.get("nombre", "").lower() for m in mercados)
        nombre = _resolver_nombre_vigente(nombre, nombres_vigentes)
        if ya or j["disparos_arco_avg"] <= 0:
            continue
        prob = probabilidades_jugador(j["disparos_arco_avg"], "disparos_arco").get("over_05", 0)
        if prob < min_prob:
            continue
        cuota_real = 0
        for key in _player_key_candidates(nombre, "0.5"):
            c = cuotas_api.get(key, 0)
            if c >= 1.01 and cuotas_fuente.get(key) == "betplay":
                cuota_real = round(c, 2)
                break
        if cuota_real and calcular_valor(prob, cuota_real) >= min_valor and (modo != "grinding" or (cuota_real <= max_cuota and cuota_real >= CUOTA_MINIMA_GRINDING)):
            mercados.append({
                "nombre": f"🔫 {nombre} +0.5 Disparos Arco",
                "tipo": "🔫", "cuota": cuota_real,
                "prob_poisson": round(prob, 1), "valor": round(calcular_valor(prob, cuota_real), 1),
                "tendencia": tend_05.get("nota", ""), "precision_backtest": tend_05.get("precision", 0),
                "extra": "",
            })
    # Ordenar primero por una señal más "humana" para la principal
    # y luego conservar variedad en el top.
    for m in mercados:
        m["_score_principal"] = _score_principal(m)

    mercados.sort(key=lambda m: (m["_score_principal"], m["valor"]), reverse=True)

    dedup = {}
    for m in mercados:
        canon = _canon_market_name(m["nombre"])
        actual = dedup.get(canon)
        if not actual:
            dedup[canon] = m
            continue
        score_nuevo = (m["_score_principal"], m["valor"], 0 if "(API)" not in m["nombre"] else -1)
        score_actual = (actual["_score_principal"], actual["valor"], 0 if "(API)" not in actual["nombre"] else -1)
        if score_nuevo > score_actual:
            dedup[canon] = m

    mercados = sorted(dedup.values(), key=lambda m: (m["_score_principal"], m["valor"]), reverse=True)

    mercados_diversos = []
    conteo_tipos = {}
    
    # Primero, agregar asegurando variedad
    for m in mercados:
        t = m["tipo"]
        if conteo_tipos.get(t, 0) < 2:
            mercados_diversos.append(m)
            conteo_tipos[t] = conteo_tipos.get(t, 0) + 1
            
    # Luego rellenar con el resto si nos faltan mercados para llegar a 6 (Principal + 5 alts)
    for m in mercados:
        if m not in mercados_diversos:
            mercados_diversos.append(m)
            
    mercados = mercados_diversos
    radar = []
    for j in jugadores_db:
        if j["partidos"] < MIN_MUESTRA_JUGADOR_PREMATCH:
            continue
        prob_arco = probabilidades_jugador(j.get("avg_arco", 0), "disparos_arco").get("over_05", 0) if j.get("avg_arco", 0) > 0 else 0
        prob_amar = probabilidades_jugador(j.get("avg_amarillas", 0), "tarjetas").get("over_05", 0) if j.get("avg_amarillas", 0) > 0 else 0
        if prob_arco < 42.0 and prob_amar < 32.0:
            continue
        radar.append({
            "nombre": _resolver_nombre_vigente(j["jugador"], nombres_vigentes),
            "equipo": j["equipo"],
            "avg_arco": round(float(j.get("avg_arco", 0) or 0), 2),
            "avg_amarillas": round(float(j.get("avg_amarillas", 0) or 0), 2),
            "partidos": j["partidos"],
            "prob_arco": round(prob_arco, 1),
            "prob_amar": round(prob_amar, 1),
            "cuota_arco": _cuota_jugador_directa(_resolver_nombre_vigente(j["jugador"], nombres_vigentes), "0.5"),
            "cuota_amar": _cuota_jugador_directa(_resolver_nombre_vigente(j["jugador"], nombres_vigentes), card=True),
            "score_radar": max(prob_arco, prob_amar),
        })
    radar.sort(key=lambda x: (x["score_radar"], x["partidos"]), reverse=True)

    for m in mercados:
        m.pop("_score_principal", None)

    props_partido = _construir_props_betplay_por_equipo(
        cuotas_api,
        cuotas_fuente,
        datos["home_name"],
        datos["away_name"],
        jugadores_db_base,
        reporte,
    )

    return {
        "mercados": mercados, "radar": radar,
        "home_xg": home_xg, "away_xg": away_xg,
        "home_name": datos["home_name"], "away_name": datos["away_name"],
        "liga": datos["liga"], "hora": datos["hora"],
        "goles": goles, "corners": corners, "tarjetas": tarjetas,
        "props_partido": props_partido,
        "_jugadores_db": jugadores_db,
        "_jugadores_db_base": jugadores_db_base,
        "_ss_home": ss_home, "_ss_away": ss_away,
    }


# ═══════════════════════════════════════════
# CONSTRUIR CONTEXTO USUARIO (Escalera / Inversionista)
# ═══════════════════════════════════════════

def _construir_contexto_usuario(reto: dict = None) -> str:
    if not reto:
        return "MODO: ANALISIS SIMPLE (sin gestión de dinero)"
    modo = reto.get("modo", "escalera")
    if modo == "escalera":
        return f"""MODO: RETO ESCALERA
Estrategia: {reto.get('estrategia','moderado').upper()}
Paso: {reto.get('paso',1)} de {reto.get('pasos_estimados',7)}
Acumulado en juego: ${formato_money(reto.get('acumulado',0))}
Capital original: ${formato_money(reto.get('capital_original',0))}
Plata segura (checkpoints): ${formato_money(reto.get('plata_segura',0))}
Meta: ${formato_money(reto.get('meta',0))}"""
    elif modo == "inversionista":
        bankroll = reto.get("bankroll", 0)
        return f"""MODO: INVERSIONISTA
Bankroll: ${formato_money(bankroll)}
Meta: ${formato_money(reto.get('meta',0))} | Dia {reto.get('dia_actual',1)} de {reto.get('dias',30)}
Record: {reto.get('ganadas',0)}W/{reto.get('perdidas',0)}L | Progreso: {reto.get('progreso',0)}%

TABLA DE INVERSION:
- Confianza 90%+ -> 5% = ${formato_money(bankroll*0.05)}
- Confianza 75-89% -> 3% = ${formato_money(bankroll*0.03)}
- Confianza 60-74% -> 2% = ${formato_money(bankroll*0.02)}
- Confianza 50-59% -> 1% = ${formato_money(bankroll*0.01)}"""
    return "MODO: ANALISIS SIMPLE"

def _seccion_dinero(reto: dict = None) -> str:
    if not reto: return ""
    modo = reto.get("modo", "escalera")
    if modo == "escalera":
        acumulado = reto.get("acumulado", 0)
        return f"Monto a apostar: ${formato_money(acumulado)} (todo el acumulado)\nCalcula: ${formato_money(acumulado)} x @[Cuota] = $[Resultado]"
    elif modo == "inversionista":
        return "Indica: Confianza [X]% -> Inversion [Y]% del bankroll = $[Monto]"
    return ""

def _texto_checkpoints(reto: dict) -> str:
    cps = reto.get("checkpoints", [])
    if not cps: return "Sin checkpoints configurados"
    texto = ""
    for cp in cps:
        estado = "✅ ALCANZADO" if cp.get("alcanzado") else "⬜ Pendiente"
        texto += f"  🔒 CP al ${formato_money(cp['monto'])} → Guarda ${formato_money(cp['guardar'])} [{estado}]\n"
    return texto


# ═══════════════════════════════════════════
# CLAUDE — Presenta con viveza, conoce la DB
# ═══════════════════════════════════════════

def _llamar_claude(prompt: str, max_tokens: int = 1500, modelo: str = None) -> str:
    try:
        response = client.messages.create(
            model=modelo or CLAUDE_MODEL,
            max_tokens=max_tokens,
            system=SYSTEM_ANALISTA,
            messages=[{"role": "user", "content": prompt}]
        )
        return response.content[0].text.strip()
    except anthropic.AuthenticationError:
        return "Error: API key de Anthropic invalida."
    except anthropic.RateLimitError:
        return "Limite de API alcanzado. Espera un momento."
    except Exception as e:
        return f"Error de IA: {str(e)}"


def _construir_bloque_db(jugadores_db: list, ss_home: dict, ss_away: dict,
                          home: str, away: str) -> str:
    """Construye el bloque de datos propios para pasarle a Claude."""
    bloque = ""
    if ss_home and ss_home.get("xg_avg", 0) > 0:
        bloque += f"\nDATA PROPIA {home}: xG promedio {ss_home['xg_avg']} | Faltas {ss_home.get('faltas_avg',0)}/p ({ss_home.get('partidos',0)}p)"
    if ss_away and ss_away.get("xg_avg", 0) > 0:
        bloque += f"\nDATA PROPIA {away}: xG promedio {ss_away['xg_avg']} | Faltas {ss_away.get('faltas_avg',0)}/p ({ss_away.get('partidos',0)}p)"
    if jugadores_db:
        bloque += "\n\nJUGADORES BASE DE DATOS PROPIA:"
        for j in jugadores_db[:10]:
            alerta = " ⚠️AMARILLAS" if j.get("avg_amarillas",0) > 0.30 else ""
            bloque += (f"\n- {j['jugador']} ({j.get('posicion','')})"
                       f" [{j.get('equipo','')[:15]}]"
                       f" | {j.get('avg_arco',0):.1f} al arco/p{alerta}"
                       f" | {j.get('avg_amarillas',0):.2f} amarillas/p"
                       f" | {j['partidos']}p")
    return bloque


def _analisis_fallback_local(
    home: str,
    away: str,
    liga: str,
    hora: str,
    reporte: str,
    mercados: list,
    radar: list,
    home_xg: float,
    away_xg: float,
    corners: dict,
    tarjetas: dict,
    en_vivo: bool = False,
    marcador_linea: str = "",
) -> str:
    estado = "EN VIVO" if en_vivo else "🕐 Sin empezar"
    titulo = f"⚽ {home} {marcador_linea} {away}".strip() if en_vivo else f"⚽ {home} vs {away}"
    liga_linea = f"🏆 {liga}"
    if hora and not en_vivo:
        liga_linea += f" | {hora}"
    liga_linea += f" | {estado}"

    forma_home = _buscar_linea_reporte(reporte, f"{home} forma:")
    forma_away = _buscar_linea_reporte(reporte, f"{away} forma:")
    h2h = _buscar_linea_reporte(reporte, "h2h:", "últimos cruces:")
    bajas = _buscar_linea_reporte(reporte, "fotmob bajas:", "bajas fotmob:", "bajas:")
    liga_base = str(liga or "").split("|")[0].strip()
    liga_linea = f"ðŸ† {liga_base or liga}"
    if hora and not en_vivo:
        liga_linea += f" | {hora}"
    if estado.lower() not in liga_linea.lower():
        liga_linea += f" | {estado}"

    lectura = [
        forma_home or f"{home}: xG {home_xg:.2f} | corners esp. {corners.get('total_expected', 0)}",
        forma_away or f"{away}: xG {away_xg:.2f} | tarjetas esp. {tarjetas.get('total_expected', 0)}",
        h2h or "H2H: sin dato corto util en el reporte.",
        bajas or "Bajas: sin bajas clave confirmadas en el reporte.",
    ]

    if mercados:
        principal = mercados[0]
        principal_txt = (
            f"{principal['tipo']} {principal['nombre']} @{principal['cuota']}\n"
            f"📊 {principal['prob_poisson']}% modelo vs {cuota_a_probabilidad(principal['cuota'])}% implícito | valor +{principal['valor']}%"
        )
        decision = f"Pick principal: {principal['nombre']}."
    else:
        principal_txt = "❌ Sin mercados con valor hoy. No apuestes."
        decision = "Sin ventaja matemática clara en los mercados disponibles."

    alt_lines = []
    for i, m in enumerate(mercados[1:3], start=1):
        if float(m.get("cuota", 0) or 0) < 1.35:
            continue
        alt_lines.append(f"{i}. {m['tipo']} {m['nombre']} @{m['cuota']} — {m['prob_poisson']}% | +{m['valor']}%")
    alt_txt = "\n".join(alt_lines) if alt_lines else "Sin alternativos con valor."

    radar_lines = []
    for r in radar[:3]:
        partes = []
        if r.get("avg_arco", 0) > 0:
            partes.append(f"{r['avg_arco']:.1f} al arco/p")
        if r.get("prob_arco", 0) > 0:
            partes.append(f"{r['prob_arco']}% +0.5 al arco")
        if r.get("avg_amarillas", 0) > 0:
            partes.append(f"{r['avg_amarillas']:.2f} amarillas/p")
        if partes:
            radar_lines.append(f"👤 {r['nombre']} | " + " | ".join(partes))
    radar_txt = "\n".join(radar_lines) if radar_lines else "Sin señal útil de jugadores para este partido."

    return (
        f"{titulo}\n"
        f"{liga_linea}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📋 LECTURA DEL PARTIDO\n"
        f"{lectura[0]}\n"
        f"{lectura[1]}\n"
        f"{lectura[2]}\n"
        f"{lectura[3]}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📈 MERCADOS CON MEJOR ENCAJE\n"
        f"{principal_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📌 OTRAS LECTURAS\n"
        f"{alt_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"👀 RADAR DE JUGADORES\n"
        f"{radar_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧠 DECISION\n"
        f"{decision}\n"
        f"⚠️ Verificar cuotas en Betplay."
    )


def _resumen_perfiles_partido_legacy(reporte_sportmonks: str) -> tuple[str, dict]:
    perfiles = [
        ("conservador", "🛡️ Conservador"),
        ("balanceado", "⚖️ Balanceado"),
        ("agresivo", "🔥 Agresivo"),
    ]
    min_cuota_perfil = {
        "conservador": 1.45,
        "balanceado": 1.55,
        "agresivo": 2.0,
    }
    lineas = []
    picks = {}
    usados = set()

    for modo_perfil, etiqueta in perfiles:
        res = calcular_mercados_con_valor(reporte_sportmonks, modo_perfil)
        picks[modo_perfil] = res
        mercados = res.get("mercados", [])
        if not mercados:
            lineas.append(f"{etiqueta}: sin pick claro")
            continue

        p = None
        for candidato in mercados:
            cuota = float(candidato.get("cuota", 0) or 0)
            if cuota < min_cuota_perfil.get(modo_perfil, 1.01):
                continue
            firma = _canon_market_name(candidato.get("nombre", ""))
            if firma not in usados:
                p = candidato
                usados.add(firma)
                break

        if p is None:
            candidatos_visibles = [
                m for m in mercados
                if float(m.get("cuota", 0) or 0) >= min_cuota_perfil.get(modo_perfil, 1.01)
            ]
            if candidatos_visibles:
                p_top = candidatos_visibles[0]
                lineas.append(
                    f"{etiqueta}: mismo pick dominante ({p_top['nombre']} @{p_top['cuota']})"
                )
            else:
                lineas.append(f"{etiqueta}: sin pick con cuota util")
            continue

        edge = round(float(p.get("valor", 0) or 0), 1)
        lineas.append(
            f"{etiqueta}: {p['nombre']} @{p['cuota']} | {p['prob_poisson']}% | +{edge}%"
        )

    return "\n".join(lineas), picks


def _analisis_fallback_local_v2(
    home: str,
    away: str,
    liga: str,
    hora: str,
    reporte: str,
    mercados: list,
    radar: list,
    home_xg: float,
    away_xg: float,
    corners: dict,
    tarjetas: dict,
    en_vivo: bool = False,
    marcador_linea: str = "",
) -> str:
    estado = "EN VIVO" if en_vivo else "🕐 Sin empezar"
    titulo = f"⚽ {home} {marcador_linea} {away}".strip() if en_vivo else f"⚽ {home} vs {away}"

    liga_base = str(liga or "").split("|")[0].strip()
    liga_linea = f"🏆 {liga_base or liga}"
    if hora and not en_vivo:
        liga_linea += f" | {hora}"
    if estado.lower() not in liga_linea.lower():
        liga_linea += f" | {estado}"

    forma_home = _buscar_linea_reporte(reporte, f"{home} forma:")
    forma_away = _buscar_linea_reporte(reporte, f"{away} forma:")
    h2h = _buscar_linea_reporte(reporte, "h2h:", "últimos cruces:")
    bajas = _buscar_linea_reporte(reporte, "fotmob bajas:", "bajas fotmob:", "bajas:")

    lectura = [
        forma_home or f"{home}: xG {home_xg:.2f} | corners esp. {corners.get('total_expected', 0)}",
        forma_away or f"{away}: xG {away_xg:.2f} | tarjetas esp. {tarjetas.get('total_expected', 0)}",
        h2h or "H2H: sin dato corto util en el reporte.",
        bajas or "Bajas: sin bajas clave confirmadas en el reporte.",
    ]

    mercados_fuertes_base = [m for m in mercados[:8] if float(m.get("cuota", 0) or 0) >= 1.35]
    mercados_fuertes = []
    familias_vistas = set()
    for m in mercados_fuertes_base:
        nombre_m = str(m.get("nombre", ""))
        if "Corners" in nombre_m:
            familia = "corners_over" if "Mas de" in nombre_m else "corners_under"
        elif "Goles" in nombre_m:
            familia = "goles_over" if "Mas de" in nombre_m else "goles_under"
        elif "Ambos Anotan" in nombre_m:
            familia = "btts"
        else:
            familia = nombre_m
        if familia in familias_vistas:
            continue
        familias_vistas.add(familia)
        mercados_fuertes.append(m)
        if len(mercados_fuertes) >= 3:
            break
    if mercados_fuertes:
        principal = mercados_fuertes[0]
        mercado_lines = []
        for idx, m in enumerate(mercados_fuertes[:3], start=1):
            prefijo = "🔥" if idx == 1 else f"{idx}."
            mercado_lines.append(
                f"{prefijo} {m['tipo']} {m['nombre']} @{m['cuota']}\n"
                f"📊 {m['prob_poisson']}% modelo vs {cuota_a_probabilidad(m['cuota'])}% implícito | valor +{m['valor']}%"
            )
        principal_txt = "\n".join(mercado_lines)
        decision = f"Pick principal: {principal['nombre']}."
    else:
        principal_txt = "❌ Sin mercados con valor hoy. No apuestes."
        decision = "Sin ventaja matemática clara en los mercados disponibles."

    home_norm = normalizar_nombre(home)
    away_norm = normalizar_nombre(away)
    tiros_home, tiros_away = [], []
    lenadores_home, lenadores_away = [], []

    for r in radar:
        equipo_r = normalizar_nombre(r.get("equipo", ""))
        if equipo_r == home_norm:
            if r.get("avg_arco", 0) > 0 and r.get("prob_arco", 0) >= 42.0 and float(r.get("cuota_arco", 0) or 0) >= 1.01:
                tiros_home.append(f"- 🔫 {r['nombre']} +0.5 al arco @{r['cuota_arco']}\n  📊 {r['prob_arco']}% modelo | promedio {r['avg_arco']:.1f} al arco/p")
            if r.get("avg_amarillas", 0) > 0 and r.get("prob_amar", 0) >= 32.0 and float(r.get("cuota_amar", 0) or 0) >= 1.01:
                lenadores_home.append(f"- 🟨 {r['nombre']} tarjeta @{r['cuota_amar']}\n  📊 {r['prob_amar']}% modelo | promedio {r['avg_amarillas']:.2f} amarillas/p")
        elif equipo_r == away_norm:
            if r.get("avg_arco", 0) > 0 and r.get("prob_arco", 0) >= 42.0 and float(r.get("cuota_arco", 0) or 0) >= 1.01:
                tiros_away.append(f"- 🔫 {r['nombre']} +0.5 al arco @{r['cuota_arco']}\n  📊 {r['prob_arco']}% modelo | promedio {r['avg_arco']:.1f} al arco/p")
            if r.get("avg_amarillas", 0) > 0 and r.get("prob_amar", 0) >= 32.0 and float(r.get("cuota_amar", 0) or 0) >= 1.01:
                lenadores_away.append(f"- 🟨 {r['nombre']} tarjeta @{r['cuota_amar']}\n  📊 {r['prob_amar']}% modelo | promedio {r['avg_amarillas']:.2f} amarillas/p")

    tiros_home = tiros_home[:2]
    tiros_away = tiros_away[:2]

    while len(tiros_home) < 2:
        tiros_home.append("- 🔫 Sin prop con cuota")
    while len(tiros_away) < 2:
        tiros_away.append("- 🔫 Sin prop con cuota")

    tarjeta_home = lenadores_home[0] if lenadores_home else "- 🟨 Sin tarjeta con cuota"
    tarjeta_away = lenadores_away[0] if lenadores_away else "- 🟨 Sin tarjeta con cuota"

    disparos_txt = (
        f"{home}:\n"
        + "\n".join(tiros_home)
        + "\n"
        + tarjeta_home
        + f"\n\n{away}:\n"
        + "\n".join(tiros_away)
        + "\n"
        + tarjeta_away
    )

    return (
        f"{titulo}\n"
        f"{liga_linea}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📋 LECTURA DEL PARTIDO\n"
        f"{lectura[0]}\n"
        f"{lectura[1]}\n"
        f"{lectura[2]}\n"
        f"{lectura[3]}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📈 MERCADOS CON MEJOR ENCAJE\n"
        f"{principal_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🎯 DISPAROS Y TARJETAS\n"
        f"{disparos_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧠 DECISION\n"
        f"{decision}\n"
        f"⚠️ Verificar cuotas en Betplay."
    )


# ═══════════════════════════════════════════
# ANALIZAR PARTIDO — Poisson + Claude con DB
# ═══════════════════════════════════════════

def _analisis_fallback_local_v3(
    home: str,
    away: str,
    liga: str,
    hora: str,
    reporte: str,
    mercados: list,
    radar: list,
    props_partido: dict,
    home_xg: float,
    away_xg: float,
    corners: dict,
    tarjetas: dict,
    en_vivo: bool = False,
    marcador_linea: str = "",
) -> str:
    estado = "EN VIVO" if en_vivo else "🕐 Sin empezar"
    titulo = f"⚽ {home} {marcador_linea} {away}".strip() if en_vivo else f"⚽ {home} vs {away}"

    liga_base = str(liga or "").split("|")[0].strip()
    liga_linea = f"🏆 {liga_base or liga}"
    if hora and not en_vivo:
        liga_linea += f" | {hora}"
    if estado.lower() not in liga_linea.lower():
        liga_linea += f" | {estado}"

    forma_home = _buscar_linea_reporte(reporte, f"{home} forma:")
    forma_away = _buscar_linea_reporte(reporte, f"{away} forma:")
    h2h = _buscar_linea_reporte(reporte, "h2h:", "últimos cruces:")
    bajas = _buscar_linea_reporte(reporte, "fotmob bajas:", "bajas fotmob:", "bajas:")

    lectura = [
        forma_home or f"{home}: xG {home_xg:.2f} | corners esp. {corners.get('total_expected', 0)}",
        forma_away or f"{away}: xG {away_xg:.2f} | tarjetas esp. {tarjetas.get('total_expected', 0)}",
        h2h or "H2H: sin dato corto util en el reporte.",
        bajas or "Bajas: sin bajas clave confirmadas en el reporte.",
    ]

    mercados_fuertes_base = [m for m in mercados[:8] if float(m.get("cuota", 0) or 0) >= 1.35]
    mercados_fuertes = []
    familias_vistas = set()
    for m in mercados_fuertes_base:
        nombre_m = str(m.get("nombre", ""))
        if "Corners" in nombre_m:
            familia = "corners_over" if "Mas de" in nombre_m else "corners_under"
        elif "Goles" in nombre_m:
            familia = "goles_over" if "Mas de" in nombre_m else "goles_under"
        elif "Ambos Anotan" in nombre_m:
            familia = "btts"
        else:
            familia = nombre_m
        if familia in familias_vistas:
            continue
        familias_vistas.add(familia)
        mercados_fuertes.append(m)
        if len(mercados_fuertes) >= 3:
            break

    if mercados_fuertes:
        principal = mercados_fuertes[0]
        mercado_lines = [
            f"🔥 {principal['tipo']} {principal['nombre']} @{principal['cuota']}\n"
            f"📊 {principal['prob_poisson']}% modelo vs {cuota_a_probabilidad(principal['cuota'])}% implícito | valor +{principal['valor']}%"
        ]
        for idx, m in enumerate(mercados_fuertes[1:3], start=1):
            mercado_lines.append(
                f"{idx}. {m['tipo']} {m['nombre']} @{m['cuota']}\n"
                f"📊 {m['prob_poisson']}% modelo vs {cuota_a_probabilidad(m['cuota'])}% implícito | valor +{m['valor']}%"
            )
        principal_txt = "\n".join(mercado_lines)
        decision = f"Pick principal: {principal['nombre']}."
    else:
        principal_txt = "❌ Sin mercados con valor hoy. No apuestes."
        decision = "Sin ventaja matemática clara en los mercados disponibles."

    props_home = ((props_partido or {}).get(home) or {})
    props_away = ((props_partido or {}).get(away) or {})

    def _render_shot(item: dict) -> str:
        head = f"- 🔫 {item['nombre']} {item['linea']} @{item['cuota']}"
        if float(item.get("prob", 0) or 0) > 0 and float(item.get("avg", 0) or 0) > 0:
            return head + f"\n  📊 {item['prob']}% modelo | promedio {item['avg']:.1f} al arco/p"
        return head + "\n  📊 Cuota real BetPlay | sin promedio DB actual"

    def _render_card(item: dict) -> str:
        head = f"- 🟨 {item['nombre']} {item['linea']} @{item['cuota']}"
        if float(item.get("prob", 0) or 0) > 0 and float(item.get("avg", 0) or 0) > 0:
            return head + f"\n  📊 {item['prob']}% modelo | promedio {item['avg']:.2f} amarillas/p"
        return head + "\n  📊 Cuota real BetPlay | sin promedio DB actual"

    tiros_home = [_render_shot(x) for x in (props_home.get("shots") or [])[:2]]
    tiros_away = [_render_shot(x) for x in (props_away.get("shots") or [])[:2]]
    while len(tiros_home) < 2:
        tiros_home.append("- 🔫 Sin prop con cuota")
    while len(tiros_away) < 2:
        tiros_away.append("- 🔫 Sin prop con cuota")

    cards_home = props_home.get("cards") or []
    cards_away = props_away.get("cards") or []
    tarjeta_home = _render_card(cards_home[0]) if cards_home else "- 🟨 Sin tarjeta con cuota"
    tarjeta_away = _render_card(cards_away[0]) if cards_away else "- 🟨 Sin tarjeta con cuota"

    disparos_txt = (
        f"{home}:\n"
        + "\n".join(tiros_home)
        + "\n"
        + tarjeta_home
        + f"\n\n{away}:\n"
        + "\n".join(tiros_away)
        + "\n"
        + tarjeta_away
    )

    return (
        f"{titulo}\n"
        f"{liga_linea}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📋 LECTURA DEL PARTIDO\n"
        f"{lectura[0]}\n"
        f"{lectura[1]}\n"
        f"{lectura[2]}\n"
        f"{lectura[3]}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📈 MERCADOS CON MEJOR ENCAJE\n"
        f"{principal_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🎯 DISPAROS Y TARJETAS\n"
        f"{disparos_txt}\n\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧠 DECISION\n"
        f"{decision}\n"
        f"⚠️ Verificar cuotas en Betplay."
    )


def analizar_partido(reporte_sportmonks: str, reto: dict = None,
                     mercados_previos: list = None, modo: str = "grinding",
                     bankroll: float = 0) -> str:
    """
    Poisson calcula todos los mercados con datos reales.
    Claude presenta con: contexto, situación, táctica, jugadores de la DB.
    """
    resultado = calcular_mercados_con_valor(reporte_sportmonks, modo)
    mercados = resultado["mercados"]
    radar = resultado["radar"]
    goles = resultado["goles"]
    corners = resultado["corners"]
    tarjetas = resultado["tarjetas"]
    props_partido = resultado.get("props_partido", {})
    jugadores_db = resultado["_jugadores_db"]
    ss_home = resultado["_ss_home"]
    ss_away = resultado["_ss_away"]
    home = resultado["home_name"]
    away = resultado["away_name"]
    liga = resultado["liga"]
    hora = resultado["hora"]

    # Filtrar mercados ya recomendados
    if mercados_previos:
        nombres_prev = [m.lower()[:20] for m in mercados_previos]
        mercados = [m for m in mercados if m["nombre"].lower()[:20] not in nombres_prev]

    # Detectar EN VIVO
    en_vivo = "PARTIDO EN VIVO" in reporte_sportmonks
    marcador_linea = ""
    if en_vivo:
        match_m = re.search(r"MARCADOR:\s*(.+)", reporte_sportmonks)
        if match_m:
            marcador_linea = match_m.group(1).strip()

    # Construir bloque de mercados calculados para Claude
    bloque_mercados = ""
    if mercados:
        principal = mercados[0]
        bloque_mercados += f"\nMERCADO PRINCIPAL (Poisson calculó):\n"
        bloque_mercados += f"  {principal['nombre']} @{principal['cuota']} | {principal['prob_poisson']}% real vs {cuota_a_probabilidad(principal['cuota'])}% casa = VALOR +{principal['valor']}%\n"
        if principal.get("extra"):
            bloque_mercados += f"  Datos: {principal['extra']}\n"
        if mercados[1:6]:
            bloque_mercados += "\nALTERNATIVOS (Poisson calculó):\n"
            for i, m in enumerate(mercados[1:6]):
                bloque_mercados += f"  {i+1}. {m['nombre']} @{m['cuota']} | {m['prob_poisson']}% real vs {cuota_a_probabilidad(m['cuota'])}% casa = VALOR +{m['valor']}%"
                if m.get("extra"):
                    bloque_mercados += f" | {m['extra']}"
                bloque_mercados += "\n"

    bloque_radiografia = f"""
RADIOGRAFÍA POISSON:
  Goles esperados: {resultado['home_xg']:.2f} {home} / {resultado['away_xg']:.2f} {away}
  Mas de 1.5 Goles: {goles.get('over_15',0)}% | Mas de 2.5: {goles.get('over_25',0)}% | Menos de 2.5: {goles.get('under_25',0)}%
  Ambos Anotan: {goles.get('btts_yes',0)}% | Victoria {home}: {goles.get('home_win',0)}% | Empate: {goles.get('draw',0)}% | Victoria {away}: {goles.get('away_win',0)}%
  Corners esperados: {corners.get('total_expected',0)} | Tarjetas esperadas: {tarjetas.get('total_expected',0)}"""

    bloque_db = _construir_bloque_db(jugadores_db, ss_home, ss_away, home, away)

    contexto_usuario = _construir_contexto_usuario(reto)
    dinero = _seccion_dinero(reto)
    contexto_fotmob = _extraer_contexto_fotmob_reporte(reporte_sportmonks)
    exclusion = ""
    if mercados_previos:
        exclusion = f"\nIMPORTANTE: Ya recomendaste: {', '.join(mercados_previos)}. NO repitas ninguno."

    if en_vivo:
        prompt = f"""Tienes los datos completos de este partido EN VIVO. Tu trabajo es PRESENTAR el contexto, la recomendación y las opciones tal como se te pide.
Los números ya están calculados abajo — úsalos EXACTAMENTE. No inventes ni modifiques probabilidades.

REPORTE API:
{reporte_sportmonks[:2000]}

DATOS CALCULADOS POR POISSON (usa estos números EXACTOS, no los cambies):
{bloque_mercados}
{bloque_radiografia}
{bloque_db}

{exclusion}
{contexto_usuario}

RESPONDE EXACTAMENTE CON ESTE FORMATO (CERO cálculos visibles, CERO fórmulas, sin asteriscos markdown):

⚽ {home} {marcador_linea} {away}
🏆 {liga} | EN VIVO
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
📋 SITUACION:
💡 [Escribe aquí 3 lineas: quien domina, que pasa en cancha, tendencia. Usa xG y datos de la DB si aplica. Añade el morbo o contexto histórico narrativo del partido si lo conoces.]
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
🎯 RECOMENDACION:
[Escribe aquí el mercado principal con su cuota EXACTA]
📊 [Escribe aquí el % real] vs [Escribe aquí el % casa] = VALOR +[%]
📋 [Un dato corto que respalde la recomendada de la DB o Poisson]
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
📌 ALTERNATIVOS:
[Lista aquí hasta 4 mercados alternativos con sus cuotas EXACTAS generados por Poisson]
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
🔫 PISTOLEROS:
[Top 3 jugadores de la DB con sus promedios reales]
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
⚠️ Verificar cuotas en Betplay."""
    else:
        # Construir alternativos pre-formateados para Claude
        alt_lines = ""
        for i, m in enumerate(mercados[1:6]):
            cv = "🟢" if m["valor"] >= 8 else "🟡" if m["valor"] >= 4 else "🔴"
            alt_lines += f"{i+1}. {m['tipo']} {m['nombre']} @{m['cuota']} — {m['prob_poisson']}% {cv}+{m['valor']}%"
            if m.get("extra"):
                alt_lines += f"\n   📋 {m['extra']}"
            alt_lines += "\n"

        # Radar pre-formateado
        radar_lines = ""
        for r in radar[:3]:
            alerta = " 🟨 CARNICERO" if r.get("avg_amarillas", 0) > 0.30 else ""
            partes = []
            if r.get("avg_arco", 0) > 0:
                partes.append(f"{r['avg_arco']:.1f} al arco/p")
            if r.get("prob_arco", 0) > 0:
                partes.append(f"{r['prob_arco']}% +0.5 al arco")
            if r.get("avg_amarillas", 0) > 0:
                partes.append(f"{r['avg_amarillas']:.2f} amarillas/p")
            if r.get("prob_amar", 0) >= 28.0:
                partes.append(f"{r['prob_amar']}% tarjeta")
            if not partes:
                continue
            radar_lines += f"👤 {r['nombre']}{alerta} | " + " | ".join(partes) + f" ({r['partidos']}p)\n"

        if not mercados:
            radar_lines = ""

        principal_str = ""
        principal_aviso = ""
        principal_titulo = "RECOMENDACION:"
        if mercados:
            p = mercados[0]
            cv_p = "VERDE" if p["valor"] >= 8 else "AMARILLO" if p["valor"] >= 4 else "ROJO"
            principal_str = f"{p['tipo']} {p['nombre']} @{p['cuota']}\n📊 {p['prob_poisson']}% del modelo vs {cuota_a_probabilidad(p['cuota'])}% implícito | valor {cv_p.lower()} +{p['valor']}%"
            if p.get("extra"):
                principal_str += f"\nDATO {p['extra']}"
            segunda = mercados[1] if len(mercados) > 1 else None
            if segunda and abs(p["valor"] - segunda["valor"]) <= 4.0:
                principal_titulo = "LECTURAS FUERTES:"
                principal_aviso = "No hay una bala unica; mira tambien los alternativos."
            elif p["valor"] < 8 or p["cuota"] < 1.35:
                principal_aviso = "Lectura prudente: hay valor, pero no es una entrada premium."
            else:
                principal_aviso = "Lectura limpia y bien respaldada."
        prompt = f"""Tienes los datos completos de este partido. Tu trabajo es PRESENTAR, no calcular.
Los números ya están calculados abajo — úsalos EXACTAMENTE.

REPORTE API:
{reporte_sportmonks[:2000]}

CONTEXTO FOTMOB RELEVANTE:
{contexto_fotmob or "Sin bloque extra de FotMob para este partido."}

{bloque_db}

{exclusion}

MERCADOS CALCULADOS (SAGRADOS — no cambies ni un decimal):
PRINCIPAL: {principal_str}
ALTERNATIVOS:
{alt_lines}
RADIOGRAFÍA: Goles +1.5 ({goles.get('over_15',0)}%) | +2.5 ({goles.get('over_25',0)}%) | Corners exp: {corners.get('total_expected',0)} | Tarjetas exp: {tarjetas.get('total_expected',0)}

{contexto_usuario}

RESPONDE EXACTAMENTE ASÍ (no agregues ni quites secciones, no expliques de más, usa solo emojis para destacar, SIN MARKDOWN):

⚽ {home} vs {away}
🏆 {liga}{f' | {hora}' if hora else ''} | 🕐 Sin empezar
━━━━━━━━━━━━━━━━━━
📋 LECTURA DEL PARTIDO
{home}: [arma una gráfica visual de estado ej: 🟡✅❌🟡✅ usando los ultimos 5 partidos] | [goles a favor/p esta temp] goles/p | #[pos tabla]
{away}: [arma una grafica visual parecida] | [goles a favor/p esta temp] goles/p | #[pos tabla]
H2H: [1 dato corto y claro]
Bajas: [solo la información más importante y explícita del reporte; si no hay dato firme, escribe "Sin bajas clave confirmadas"]
━━━━━━━━━━━━━━━━━━
📈 MERCADOS CON MEJOR ENCAJE
{principal_str if mercados else "❌ Sin mercados con valor hoy. No apuestes."}
{principal_aviso if mercados else "⚠️ Mejor esperar otro partido."}
💡 [1 frase corta que explique por qué encaja el mercado principal]
━━━━━━━━━━━━━━━━━━
📌 OTRAS LECTURAS
{alt_lines if alt_lines else "Sin alternativos con valor."}
━━━━━━━━━━━━━━━━━━
👀 RADAR DE JUGADORES
{radar_lines if radar_lines else "Sin señal útil de jugadores para este partido."}
━━━━━━━━━━━━━━━━━━
🧠 DECISION
[1 linea final, honesta y breve. Si hay una sola lectura fuerte, dilo. Si el valor está repartido, dilo.]
{f'━━━━━━━━━━━━━━━━━━{chr(10)}💰 ESCALERA:{chr(10)}{dinero}{chr(10)}' if dinero else ''}⚠️ Verificar cuotas en Betplay.

REGLAS:
- La salida debe sentirse premium, limpia y segura.
- Contexto: maximo 4 lineas, solo hechos claros.
- Si existe CONTEXTO FOTMOB RELEVANTE, PRIORIZALO para construir la LECTURA DEL PARTIDO.
- Si FotMob trae forma reciente, H2H, bajas o probable XI, úsalo antes de inventar resumen genérico.
- No omitas datos útiles de FotMob si ya están presentes en el prompt.
- No inventes H2H, bajas ni XI probable: si no vienen en REPORTE API o en CONTEXTO FOTMOB RELEVANTE, omítelos.
- No uses frases psicológicas o narrativas vacías como "mentalidad", "hambre", "sale con otra energía" o similares, salvo que exista un hecho real en los datos que lo justifique.
- Si el H2H disponible es ambiguo o mezcla muestras distintas, usa una formulación neutra y corta; no construyas contrastes tipo "aunque..." salvo que ambas partes estén explícitas en los datos.
- Si hay una sola jugada claramente superior, mantenla como lectura principal.
- Si el valor esta repartido, NO fuerces una bala unica; deja que se note en la decision final.
- Alternativos: copia EXACTA de la lista calculada arriba y resume la idea en muy pocas palabras.
- Radar: muestra solo señales utiles de jugadores; si no hay, dilo sin rellenar.
- En RADAR DE JUGADORES conserva el nombre COMPLETO exacto de cada jugador. No lo abrevies a inicial + apellido.
- CERO cálculos visibles. CERO fórmulas. Todo en español."""

    respuesta = _llamar_claude(prompt, max_tokens=1500)
    if isinstance(respuesta, str) and respuesta.startswith("Error"):
        return _analisis_fallback_local_v3(
            home=home,
            away=away,
            liga=liga,
            hora=hora,
            reporte=reporte_sportmonks,
            mercados=mercados,
            radar=radar,
            props_partido=props_partido,
            home_xg=resultado["home_xg"],
            away_xg=resultado["away_xg"],
            corners=corners,
            tarjetas=tarjetas,
            en_vivo=en_vivo,
            marcador_linea=marcador_linea,
        )
    return respuesta


# ═══════════════════════════════════════════
# SCANNER — Busca valor en múltiples partidos
# ═══════════════════════════════════════════

def scanner_poisson(reportes: list, modo: str = "grinding",
                    reto: dict = None) -> str:
    todos = []
    for r in reportes:
        res = calcular_mercados_con_valor(r["reporte"], modo)
        for m in res["mercados"][:2]:
            m["partido"] = f"{r['home']} vs {r['away']}"
            m["liga_nombre"] = r.get("liga", "")
            todos.append(m)

    if not todos:
        return "🎯 SCANNER\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n❌ No hay valor hoy. Poisson no encontró nada con +5%.\n💡 Hoy no apuestes."

    todos.sort(key=lambda m: m["valor"], reverse=True)
    top = todos[:8]

    contexto = ""
    if reto:
        modo_r = reto.get("modo","escalera")
        if modo_r == "escalera":
            contexto = f"\nESCALERA Paso {reto.get('paso',1)} | Acumulado: ${formato_money(reto.get('acumulado',0))}"
        elif modo_r == "inversionista":
            contexto = f"\nINVERSIONISTA | Bankroll: ${formato_money(reto.get('bankroll',0))}"

    texto = f"🎯 SCANNER POISSON — Mejores apuestas del día{contexto}\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
    for i, m in enumerate(top):
        cv = "🟢" if m["valor"] >= 8 else "🟡"
        texto += f"{i+1}. {m['tipo']} {m['nombre']} @{m['cuota']} — {m['prob_poisson']}% {cv}+{m['valor']}%\n"
        texto += f"   ⚽ {m['partido']}\n\n"
    texto += "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n⚠️ Verificar cuotas en Betplay"
    return texto

# Alias para compatibilidad con bot.py
scanner_valor = scanner_poisson


# ═══════════════════════════════════════════
# COMBINADA — Poisson calcula, Claude presenta
# ═══════════════════════════════════════════

def armar_combinada_poisson(reportes: list, modo: str = "grinding",
                             bankroll: float = 0, reto: dict = None) -> str:
    patas = []
    for r in reportes:
        res = calcular_mercados_con_valor(r["reporte"], modo)
        mejor = _seleccionar_pata_combinada(res["mercados"])
        if mejor:
            mejor = dict(mejor)
            mejor["partido"] = f"{r['home']} vs {r['away']}"
            mejor["liga_nombre"] = r.get("liga", "")
            patas.append(mejor)

    if len(patas) < 2:
        return ("ðŸ”— COMBINADA\nâ–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\n"
                "âŒ No hay suficientes patas sanas para una combinada prudente.\n"
                "ðŸ’¡ Mejor esperar dos o tres lecturas claras antes de mezclar.")

    patas.sort(key=lambda p: (float(p.get("valor", 0) or 0), float(p.get("prob_poisson", 0) or 0)), reverse=True)
    patas = patas[:3]

    if len(patas) < 2:
        return "🔗 COMBINADA\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n❌ No hay suficientes mercados con valor para combinar."

    cuota_total, prob_total = 1.0, 1.0
    for p in patas:
        cuota_total *= p["cuota"]
        prob_total *= (p["prob_poisson"] / 100)

    cuota_total = round(cuota_total, 2)
    prob_total_pct = round(prob_total * 100, 1)
    prob_casa = cuota_a_probabilidad(cuota_total)
    valor_combi = round(prob_total_pct - prob_casa, 1)

    contexto_dinero = ""
    if reto:
        if reto.get("modo") == "escalera":
            acumulado = reto.get("acumulado", 0)
            contexto_dinero = f"\n💰 ESCALERA Paso {reto.get('paso',1)}: ${formato_money(acumulado)} x @{cuota_total} = ${formato_money(int(acumulado*cuota_total))}"
        elif reto.get("modo") == "inversionista" and bankroll > 0:
            monto = kelly_stake(prob_total_pct, cuota_total, bankroll, kelly_fraction=0.15)
            contexto_dinero = f"\n💰 Kelly: ${formato_money(monto)} → ganas ${formato_money(int(monto*(cuota_total-1)))}"

    texto = f"🔗 COMBINADA — {len(patas)} PATAS\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
    for i, p in enumerate(patas):
        cv = "🟢" if p["valor"] >= 8 else "🟡"
        texto += f"PATA {i+1}: {p['partido']}\n"
        texto += f"   {p['tipo']} {p['nombre']} @{p['cuota']} — {p['prob_poisson']}% {cv}+{p['valor']}%\n\n"

    texto += f"▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    texto += f"📐 Cuota total: @{cuota_total}\n"
    texto += f"📊 Prob real: {prob_total_pct}% vs Casa: {prob_casa}%\n"
    texto += f"{'🟢' if valor_combi >= 5 else '🟡' if valor_combi >= 0 else '🔴'} VALOR COMBI: {'+' if valor_combi > 0 else ''}{valor_combi}%"
    texto += contexto_dinero
    texto += f"\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n⚠️ Verificar cuotas en Betplay"
    return texto

def armar_combinada_mismo_partido(reporte: str, home: str, away: str,
                                  liga: str = "", hora: str = "",
                                  bankroll: float = 0, reto: dict = None) -> str:
    res = calcular_mercados_con_valor(reporte, "sgp")
    patas = _seleccionar_patas_mismo_partido(res.get("mercados", []), max_patas=3)

    if len(patas) < 2:
        return ("ðŸŽ¯ SAME GAME PARLAY\nâ–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\n"
                "âŒ Este partido no tiene 2 patas sanas para combinar.\n"
                "ðŸ’¡ Mejor jugarlo simple que forzar una mezcla floja.")

    cuota_total, prob_total = 1.0, 1.0
    for p in patas:
        cuota_total *= float(p["cuota"])
        prob_total *= (float(p["prob_poisson"]) / 100.0)

    cuota_total = round(cuota_total, 2)
    prob_total_pct = round(prob_total * 100, 1)
    prob_casa = cuota_a_probabilidad(cuota_total)
    valor_combi = round(prob_total_pct - prob_casa, 1)

    contexto_dinero = ""
    if reto:
        if reto.get("modo") == "escalera":
            acumulado = reto.get("acumulado", 0)
            contexto_dinero = f"\nðŸ’° ESCALERA Paso {reto.get('paso',1)}: ${formato_money(acumulado)} x @{cuota_total} = ${formato_money(int(acumulado*cuota_total))}"
        elif reto.get("modo") == "inversionista" and bankroll > 0:
            monto = kelly_stake(prob_total_pct, cuota_total, bankroll, kelly_fraction=0.15)
            contexto_dinero = f"\nðŸ’° Kelly: ${formato_money(monto)} â†’ ganas ${formato_money(int(monto*(cuota_total-1)))}"

    texto = f"ðŸŽ¯ SAME GAME PARLAY\nâ–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\n"
    texto += f"âš½ {home} vs {away}\n"
    if liga or hora:
        texto += f"ðŸ† {liga}{f' | {hora}' if hora else ''}\n"
    texto += "â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\n\n"

    for i, p in enumerate(patas):
        cv = "ðŸŸ¢" if p["valor"] >= 8 else "ðŸŸ¡"
        texto += f"PATA {i+1}: {p['tipo']} {p['nombre']} @{p['cuota']} â€” {p['prob_poisson']}% {cv}+{p['valor']}%\n"
        if p.get("extra"):
            texto += f"   ðŸ“‹ {p['extra']}\n"
        texto += "\n"

    texto += f"â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\n"
    texto += f"ðŸ“ Cuota total: @{cuota_total}\n"
    texto += f"ðŸ“Š Prob real: {prob_total_pct}% vs Casa: {prob_casa}%\n"
    texto += f"{'ðŸŸ¢' if valor_combi >= 5 else 'ðŸŸ¡' if valor_combi >= 0 else 'ðŸ”´'} VALOR SGP: {'+' if valor_combi > 0 else ''}{valor_combi}%"
    texto += contexto_dinero
    texto += "\nðŸ’¡ Mezcla interna del mismo partido, filtrada para evitar patas repetidas."
    texto += f"\nâ–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬â–¬\nâš ï¸ Verificar cuotas en Betplay"
    return texto


# Alias
armar_combinada = armar_combinada_poisson


def armar_combinada_mismo_partido(reporte: str, home: str, away: str,
                                  liga: str = "", hora: str = "",
                                  bankroll: float = 0, reto: dict = None) -> str:
    res = calcular_mercados_con_valor(reporte, "sgp")
    patas = _seleccionar_patas_mismo_partido(res.get("mercados", []), max_patas=3)

    if len(patas) < 2:
        return (
            "SAME GAME PARLAY\n"
            "---------------\n"
            "No hay 2 patas sanas para combinar en este partido.\n"
            "Mejor jugarlo simple que forzar una mezcla floja."
        )

    cuota_total = 1.0
    prob_total = 1.0
    for p in patas:
        cuota_total *= float(p["cuota"])
        prob_total *= float(p["prob_poisson"]) / 100.0

    cuota_total = round(cuota_total, 2)
    prob_total_pct = round(prob_total * 100, 1)
    prob_casa = cuota_a_probabilidad(cuota_total)
    valor_combi = round(prob_total_pct - prob_casa, 1)

    contexto_dinero = ""
    if reto:
        if reto.get("modo") == "escalera":
            acumulado = reto.get("acumulado", 0)
            contexto_dinero = (
                f"\nESCALERA Paso {reto.get('paso',1)}: "
                f"${formato_money(acumulado)} x @{cuota_total} = "
                f"${formato_money(int(acumulado * cuota_total))}"
            )
        elif reto.get("modo") == "inversionista" and bankroll > 0:
            monto = kelly_stake(prob_total_pct, cuota_total, bankroll, kelly_fraction=0.15)
            contexto_dinero = (
                f"\nKelly: ${formato_money(monto)} -> "
                f"ganas ${formato_money(int(monto * (cuota_total - 1)))}"
            )

    texto = "SAME GAME PARLAY\n"
    texto += "---------------\n"
    texto += f"{home} vs {away}\n"
    if liga or hora:
        texto += f"{liga}{f' | {hora}' if hora else ''}\n"
    texto += "---------------\n\n"

    for i, p in enumerate(patas, start=1):
        color = "VERDE" if p["valor"] >= 8 else "AMARILLO"
        texto += (
            f"PATA {i}: {p['tipo']} {p['nombre']} @{p['cuota']} - "
            f"{p['prob_poisson']}% {color} +{p['valor']}%\n"
        )
        if p.get("extra"):
            texto += f"  DATO {p['extra']}\n"
        texto += "\n"

    texto += "---------------\n"
    texto += f"Cuota total: @{cuota_total}\n"
    texto += f"Prob real: {prob_total_pct}% vs Casa: {prob_casa}%\n"
    texto += f"Valor SGP: {'+' if valor_combi > 0 else ''}{valor_combi}%"
    texto += contexto_dinero
    texto += "\nMezcla interna del mismo partido, filtrada para evitar patas repetidas."
    texto += "\n---------------\nVerificar cuotas en Betplay"
    return texto


# ═══════════════════════════════════════════
# PLAN DEL DÍA
# ═══════════════════════════════════════════

def plan_del_dia(reportes: list, presupuesto: float = 0,
                 modo: str = "grinding", reto: dict = None) -> str:
    todos_mercados = []
    for r in reportes:
        res = calcular_mercados_con_valor(r["reporte"], modo)
        if res["mercados"]:
            mejor = res["mercados"][0]
            mejor["partido"] = f"{r['home']} vs {r['away']}"
            mejor["liga_nombre"] = r.get("liga", "")
            mejor["hora"] = r.get("hora", "")
            todos_mercados.append(mejor)

    if not todos_mercados:
        return ("📋 PLAN DEL DÍA\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
                "❌ No hay apuestas con valor hoy.\n"
                "💡 Hoy no apuestes. Cuidar la plata es ganar.")

    todos_mercados.sort(key=lambda m: m["valor"], reverse=True)
    seleccionados = todos_mercados[:5]

    bankroll = presupuesto or (reto.get("bankroll", 0) if reto else 0)
    acumulado = reto.get("acumulado", bankroll) if reto else bankroll

    total_kelly_raw = sum(kelly_stake(m["prob_poisson"], m["cuota"], bankroll) for m in seleccionados) if bankroll > 0 else 0

    for m in seleccionados:
        if total_kelly_raw > 0:
            m["monto"] = int((kelly_stake(m["prob_poisson"], m["cuota"], bankroll) / total_kelly_raw) * bankroll / 1000) * 1000
        else:
            m["monto"] = int(bankroll / len(seleccionados) / 1000) * 1000 if bankroll > 0 else 0

    texto = f"📋 PLAN DEL DÍA{f' — ${formato_money(bankroll)}' if bankroll > 0 else ''}\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
    total_apostado = 0
    for i, m in enumerate(seleccionados):
        cv = "🟢" if m["valor"] >= 8 else "🟡" if m["valor"] >= 4 else "🔴"
        hora_str = f" | {m['hora']}" if m.get("hora") else ""
        texto += f"{i+1}. ⚽ {m['partido']}{hora_str}\n"
        texto += f"   {m['tipo']} {m['nombre']} @{m['cuota']}\n"
        texto += f"   📊 {m['prob_poisson']}% Poisson | {cv}+{m['valor']}%\n"
        if m["monto"] > 0:
            ganancia = int(m["monto"] * (m["cuota"] - 1))
            texto += f"   💰 ${formato_money(m['monto'])} → ganas ${formato_money(ganancia)}\n"
        texto += "\n"
        total_apostado += m["monto"]

    texto += f"▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    if total_apostado > 0:
        gan_todas = sum(int(m["monto"] * (m["cuota"] - 1)) for m in seleccionados)
        texto += f"📊 Aciertas todas: +${formato_money(gan_todas)}\n"
        if len(seleccionados) >= 2:
            gan_1 = int(seleccionados[0]["monto"] * (seleccionados[0]["cuota"] - 1))
            pierde_resto = total_apostado - seleccionados[0]["monto"]
            texto += f"📊 Aciertas 1 mejor: +${formato_money(gan_1)} -${formato_money(pierde_resto)}\n"
        texto += f"📊 Fallas todas: -${formato_money(total_apostado)}\n"
        texto += f"▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    texto += "⚠️ Verificar cuotas en Betplay"
    return texto


# ═══════════════════════════════════════════
# FRANCOTIRADOR DE JUGADORES (SNIPER)
# ═══════════════════════════════════════════

def calcular_sniper_partido(fixture_id: int, home_name: str, away_name: str, league_id: int) -> str:
    """
    Busca titulares confirmados y cuotas de Player Shots (+0.5 y +1.5).
    Cruza los datos buscando Valor Esperado (+EV).
    """
    import sportmonks
    import math

    # 1. Obtener titulares
    alineaciones = sportmonks.obtener_alineaciones(fixture_id)
    if not alineaciones:
        return "" # Sin titulares confirmados
        
    titulares_ids = []
    titulares_nombres = {}
    for equipo in alineaciones:
        for p in equipo.get("startXI", []):
            pid = p.get("player", {}).get("id")
            name = p.get("player", {}).get("name")
            if pid:
                titulares_ids.append(pid)
                titulares_nombres[pid] = name

    if not titulares_ids:
        return "" # Nadie confirmado

    # 2. Buscar datos estadisticos en DB
    import database as db
    
    # Conseguir los stats de los dos equipos
    team_ids = []
    for equipo in alineaciones:
        tid = equipo.get("team", {}).get("id")
        if tid: team_ids.append(tid)
        
    # Construir mapa de stats (promedio de tiros de los titulares)
    # Por rapidez, usaremos el mismo endpoint de sportmonks que busca jugadores
    jugadores_stats = {}
    # Buscar en temporadas recientes, priorizando la más actual
    from datetime import datetime
    anio_actual = datetime.now().year
    temporadas_buscar = [anio_actual, anio_actual - 1, anio_actual - 2]
    
    for tid in team_ids:
        players_raw = None
        for season in temporadas_buscar:
            players_raw = db.get_players(tid, league_id, season)
            if players_raw:
                break  # Encontramos datos en esta temporada
            
        if players_raw:
            for j in players_raw:
                pid = j.get("player", {}).get("id")
                if pid in titulares_ids:
                    s = j.get("statistics", [])
                    if s:
                        apariciones = s[0].get("games", {}).get("appearences", 0) or 0
                        shots_on = s[0].get("shots", {}).get("on", 0) or 0
                        if apariciones > 3:
                            avg = shots_on / apariciones
                            jugadores_stats[pid] = {
                                "name": titulares_nombres.get(pid, "?"),
                                "shots_on_avg": round(avg, 2),
                                "apariciones": apariciones
                            }

    if not jugadores_stats:
        return "" # No hay stats

    # 3. Extraer cuotas 
    cuotas_raw = sportmonks.obtener_odds(fixture_id)
    if not cuotas_raw.get("odds"):
        return ""
        
    bookmakers = cuotas_raw["odds"][0].get("bookmakers", [])
    bet_data = []
    for bk in bookmakers:
        # Solo casas confiables
        if bk.get("id") not in [8, 16, 2, 85]: # Bet365, Betplay, Bwin, Betfair
            continue
            
        for bet in bk.get("bets", []):
            nombre_mercado = str(bet.get("name", "")).lower()
            # Buscar mercados de Player Shots o similares
            if "player shots" in nombre_mercado or "shots on target" in nombre_mercado:
                for v in bet.get("values", []):
                    bet_data.append({
                        "bookmaker": bk.get("name"),
                        "market": bet.get("name"),
                        "value_name": v.get("value", ""),
                        "odd": float(v.get("odd", 0.0))
                    })

    if not bet_data:
        return "" # No sacaron cuotas de jugadores

    # 4. Cruzar Cuotas con Matemáticas Poisson
    alertas = []

    for prop in bet_data:
        # prop['value_name'] Ej: "Pedro Over 0.5" o "Over 0.5" dependiento de la API
        val_name = str(prop["value_name"]).lower()
        odd = prop["odd"]
        if odd <= 1.05: continue
        
        # Intentar matchear el nombre del jugador de la cuota con nuestros titulares
        jugador_match = None
        for pid, stats in jugadores_stats.items():
            # A la API a veces solo le llega el apellido
            nombres_parts = stats["name"].lower().split()
            last_name = nombres_parts[-1] if nombres_parts else ""
            if last_name and last_name in val_name:
                jugador_match = stats
                break
            # O el primer nombre
            first_name = nombres_parts[0] if nombres_parts else ""
            if first_name and first_name in val_name and len(first_name)>3:
                jugador_match = stats
                break

        if not jugador_match:
            continue
            
        # Calcular Poisson para "Over 0.5 tiros"
        if "over 0.5" in val_name or "+0.5" in val_name:
            lam = jugador_match["shots_on_avg"]
            prob_0 = math.exp(-lam) * (lam**0) / 1
            prob_over_05 = (1 - prob_0) * 100
            
            # Ajuste de fiabilidad (si el promedio es menos de 0.5, bajamos confianza)
            if prob_over_05 > 50:
                prob_impl = (1 / odd) * 100
                ventaja = prob_over_05 - prob_impl
                cuota_justa = round(100 / max(prob_over_05, 1), 2)
                
                # Criterio Snipers: Solo disparamos si hay +10% de desfase a favor
                if ventaja >= 10:
                    alertas.append(
                        f"👉 **{jugador_match['name']}** (Titular) +0.5 Tiros al Arco\n"
                        f"   💰 Paga: **@{odd}** ({prop['bookmaker']})\n"
                        f"   📊 Probabilidad Real Élite: **{round(prob_over_05,1)}%** (Debería pagar @{cuota_justa})\n"
                        f"   🔥 **DESFASE BRUTAL A TU FAVOR: +{round(ventaja,1)}%. VE Y DISPARA!**"
                    )

    if alertas:
        texto = f"🚨 FRANCOTIRADOR DETECTADO: {home_name} vs {away_name} 🚨\n\n"
        texto += "\n\n".join(alertas)
        return texto
        
    return ""

