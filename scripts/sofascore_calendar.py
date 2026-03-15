"""
📅 SOFASCORE CALENDAR v1.0 — Fixtures GRATIS, 0 calls a API-Football
Obtiene qué partidos hay hoy/mañana desde SofaScore public API.
Ahorra ~26 API calls por día (1 por liga configurada).
"""
import json
import os
import time
import requests
from datetime import date, datetime, timedelta

# ─── Importar solo lo necesario de config para evitar circular imports ───
from config import TODAS_LIGAS, CACHE_DIR

# ═══════════════════════════════════════════
# MAPEO: SofaScore Tournament ID → API-Football League ID
# ═══════════════════════════════════════════

SS_TO_AF = {
    17: 39,       # Premier League
    8: 140,       # La Liga
    23: 135,      # Serie A
    35: 78,       # Bundesliga
    34: 61,       # Ligue 1
    7: 2,         # Champions League
    679: 3,       # Europa League
    17015: 848,   # Conference League
    19: 45,       # FA Cup
    21: 48,       # EFL Cup (League Cup)
    329: 143,     # Copa del Rey
    328: 137,     # Coppa Italia
    217: 81,      # DFB Pokal
    335: 66,      # Coupe de France
    11539: 239,   # Liga BetPlay (Apertura)
    11536: 239,   # Liga BetPlay (Final/Clausura)
    1335: 240,    # Copa Colombia
    155: 128,     # Liga Profesional ARG
    1024: 131,    # Copa de la Liga ARG
    325: 71,      # Brasileirão Serie A
    390: 73,      # Copa do Brasil
    92: 624,      # Carioca
    372: 475,     # Paulista A1
    242: 253,     # MLS
    384: 13,      # Copa Libertadores
    480: 11,      # Copa Sudamericana
    352: 262,     # Liga MX
}

# SofaScore status codes que significan "en vivo"
SS_LIVE_CODES = {6, 7, 8, 9, 10}   # inprogress, halftime, ET, penalties, etc.
SS_LIVE_TYPES = {"inprogress"}

_session = requests.Session()
_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-CO,es;q=0.9,en;q=0.8",
    "Referer": "https://www.sofascore.com/",
    "Origin": "https://www.sofascore.com",
})

os.makedirs(CACHE_DIR, exist_ok=True)


def _get_ss(url: str, timeout: int = 20) -> dict:
    """Request a SofaScore con retry y backoff"""
    for intento in range(3):
        try:
            resp = _session.get(url, timeout=timeout)
            if resp.status_code == 200:
                time.sleep(1.2)  # Respetar rate limit de SofaScore
                return resp.json()
            elif resp.status_code == 429:
                wait = 15 * (intento + 1)
                print(f"[SS] ⚠️ Rate limit. Esperando {wait}s...")
                time.sleep(wait)
            elif resp.status_code == 403:
                print(f"[SS] ❌ 403 Forbidden — SofaScore bloqueó. Usando AF.")
                return {}
            else:
                print(f"[SS] HTTP {resp.status_code}: {url}")
                return {}
        except requests.exceptions.Timeout:
            print(f"[SS] ⏳ Timeout intento {intento+1}")
            time.sleep(3 * (intento + 1))
        except Exception as e:
            print(f"[SS] Error: {e}")
            return {}
    print(f"[SS] ❌ Falló después de 3 intentos")
    return {}


def _cache_path(fecha: str) -> str:
    return os.path.join(CACHE_DIR, f"ss_calendar_{fecha}.json")


def _leer_cache_ss(fecha: str) -> list:
    path = _cache_path(fecha)
    if not os.path.exists(path):
        return None
    try:
        age_min = (time.time() - os.path.getmtime(path)) / 60
        hoy = date.today().isoformat()
        max_age = 30 if fecha == hoy else 360  # 30 min hoy, 6h mañana
        if age_min > max_age:
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            print(f"[SS] 📂 Cache: {len(data)} partidos para {fecha}")
            return data
    except Exception:
        return None


def _guardar_cache_ss(fecha: str, partidos: list):
    try:
        with open(_cache_path(fecha), "w", encoding="utf-8") as f:
            json.dump(partidos, f, ensure_ascii=False)
    except Exception as e:
        print(f"[SS] Cache write error: {e}")


def obtener_partidos_fecha_ss(fecha: str) -> list:
    """
    Obtiene todos los partidos de una fecha desde SofaScore.
    Retorna lista en formato compatible con sportmonks.
    0 API calls a API-Football.
    """
    # Intentar cache
    cached = _leer_cache_ss(fecha)
    if cached is not None:
        return cached

    print(f"[SS] 🌐 Descargando calendario SofaScore {fecha}...")
    url = f"https://api.sofascore.com/api/v1/sport/football/scheduled-events/{fecha}"
    data = _get_ss(url)

    events = data.get("events", [])
    if not events:
        print(f"[SS] ⚠️ Sin eventos para {fecha} — verificar conexión")
        return []

    partidos = []
    for ev in events:
        # Obtener SofaScore tournament ID
        unique_tournament = ev.get("tournament", {}).get("uniqueTournament", {})
        ss_liga_id = unique_tournament.get("id")

        # Filtrar solo nuestras ligas
        af_liga_id = SS_TO_AF.get(ss_liga_id)
        if af_liga_id is None:
            continue

        liga_info = TODAS_LIGAS.get(af_liga_id, {})
        if not liga_info:
            continue

        # Equipos
        home = ev.get("homeTeam", {})
        away = ev.get("awayTeam", {})

        # Hora (UTC → Colombia UTC-5)
        start_ts = ev.get("startTimestamp", 0)
        if start_ts:
            dt_utc = datetime.utcfromtimestamp(start_ts)
            dt_col = dt_utc - timedelta(hours=5)
            hora = dt_col.strftime("%H:%M")
            starting_at = dt_col.strftime("%Y-%m-%d %H:%M:%S")
        else:
            hora = "?"
            starting_at = f"{fecha} 00:00:00"

        # Estado
        status = ev.get("status", {})
        status_code = status.get("code", 0)
        status_type = status.get("type", "")
        en_vivo = status_code in SS_LIVE_CODES or status_type in SS_LIVE_TYPES

        # Score
        score_home = None
        score_away = None
        score_str = ""
        if status_code not in (0, 1):  # No "not started"
            score_home = ev.get("homeScore", {}).get("current")
            score_away = ev.get("awayScore", {}).get("current")
            if score_home is not None and score_away is not None:
                score_str = f"{score_home}-{score_away}"

        ss_event_id = ev.get("id", 0)

        partidos.append({
            # IDs
            "fixture_id": ss_event_id,      # Se reemplazará por AF ID cuando sea necesario
            "ss_event_id": ss_event_id,
            "needs_af_id": True,            # Flag: requiere resolución a AF ID
            # Liga
            "league_id": af_liga_id,
            "ss_liga_id": ss_liga_id,
            "liga_nombre": liga_info.get("nombre", unique_tournament.get("name", "?")),
            "liga_pais": liga_info.get("pais", ""),
            # Equipos
            "home_id": home.get("id"),
            "home_name": home.get("name", "?"),
            "away_id": away.get("id"),
            "away_name": away.get("name", "?"),
            # Estado
            "en_vivo": en_vivo,
            "score": score_str,
            "score_home": score_home,
            "score_away": score_away,
            "estado": status.get("description", ""),
            "estado_raw": status_type,
            "state_id": 2 if en_vivo else (5 if status_code == 100 else 1),
            # Tiempo
            "hora": hora,
            "starting_at": starting_at,
        })

    # Ordenar por tier y hora
    partidos.sort(key=lambda p: (
        TODAS_LIGAS.get(p["league_id"], {}).get("tier", 9),
        p.get("starting_at", "")
    ))

    _guardar_cache_ss(fecha, partidos)
    print(f"[SS] ✅ {len(partidos)} partidos de nuestras ligas para {fecha}")
    return partidos


def obtener_partidos_hoy_ss() -> list:
    """Partidos de HOY en hora Colombia (UTC-5) desde SofaScore"""
    hoy = date.today().isoformat()
    manana = (date.today() + timedelta(days=1)).isoformat()

    partidos_hoy = obtener_partidos_fecha_ss(hoy)
    partidos_manana = obtener_partidos_fecha_ss(manana)

    # Partidos de mañana UTC que aún son hoy en Colombia (< 6am UTC = antes de 1am Col)
    extras = [p for p in partidos_manana
              if p.get("starting_at", "")[11:13] < "06"]

    todos = partidos_hoy + extras
    vistos = set()
    unicos = []
    for p in todos:
        eid = p.get("ss_event_id", p.get("fixture_id"))
        if eid not in vistos:
            vistos.add(eid)
            unicos.append(p)
    return unicos


def obtener_partidos_manana_ss() -> list:
    """Partidos de MAÑANA en hora Colombia (UTC-5) desde SofaScore"""
    manana = (date.today() + timedelta(days=1)).isoformat()
    pasado = (date.today() + timedelta(days=2)).isoformat()

    partidos_m = obtener_partidos_fecha_ss(manana)
    partidos_p = obtener_partidos_fecha_ss(pasado)

    extras = [p for p in partidos_p
              if p.get("starting_at", "")[11:13] < "06"]

    todos = partidos_m + extras
    vistos = set()
    unicos = []
    for p in todos:
        eid = p.get("ss_event_id", p.get("fixture_id"))
        if eid not in vistos:
            vistos.add(eid)
            unicos.append(p)
    return unicos


def disponible() -> bool:
    """Verifica si SofaScore está accesible"""
    try:
        hoy = date.today().isoformat()
        url = f"https://api.sofascore.com/api/v1/sport/football/scheduled-events/{hoy}"
        resp = _session.get(url, timeout=10)
        return resp.status_code == 200
    except Exception:
        return False
