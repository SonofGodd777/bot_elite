"""
📊 MOTOR DE DATOS v4.1 — API-Football + DB Local
CALENDARIO: Base de datos local (0 calls, velocidad inmediata)
DETALLES: API-Football solo cuando el usuario selecciona un partido
Cache en disco, interfaz para bot.py
"""
import os
import json
import time
import re
import hashlib
import unicodedata
import requests
from datetime import date, datetime, timedelta
from config import (APIFOOTBALL_KEY, APIFOOTBALL_BASE,
                    TODAS_LIGAS, LIGA_IDS, CACHE_DIR, COPA_A_LIGA)
import database as db

# ─── Sesión reutilizable ───
_session = requests.Session()
_session.headers.update({
    "x-apisports-key": APIFOOTBALL_KEY,
    "Accept": "application/json"
})

os.makedirs(CACHE_DIR, exist_ok=True)


# ═══════════════════════════════════════════
# CORE: Request + Cache
# ═══════════════════════════════════════════

def _get(endpoint: str, params: dict = None) -> dict:
    if params is None:
        params = {}
    url = f"{APIFOOTBALL_BASE}/{endpoint}"
    for intento in range(3):
        try:
            resp = _session.get(url, params=params, timeout=25)
            if resp.status_code == 200:
                data = resp.json()
                errors = data.get("errors", {})
                if errors and ("rateLimit" in str(errors) or "Too many" in str(errors)):
                    wait = 5 * (intento + 1)
                    print(f"[AF] ⚠️ Rate limit {endpoint}. Esperando {wait}s...")
                    time.sleep(wait)
                    continue
                if errors and len(errors) > 0:
                    print(f"[AF] ⚠️ {endpoint}: {errors}")
                time.sleep(0.4)
                return data
            elif resp.status_code == 429:
                wait = 5 * (intento + 1)
                print(f"[AF] ⚠️ HTTP 429. Esperando {wait}s...")
                time.sleep(wait)
                continue
            else:
                remaining = resp.headers.get("x-ratelimit-requests-remaining", "?")
                print(f"[AF] HTTP {resp.status_code}: {endpoint} | Left: {remaining}")
                return {}
        except Exception as e:
            if "timed out" in str(e).lower():
                wait = 3 * (intento + 1)
                print(f"[AF] ⏳ Timeout {endpoint}. Reintentando en {wait}s...")
                time.sleep(wait)
                continue
            print(f"[AF] Error: {e}")
            return {}
    print(f"[AF] ❌ Falló después de 3 intentos: {endpoint}")
    return {}


def _cache_key(nombre: str, fecha: str = None) -> str:
    if fecha is None:
        fecha = date.today().isoformat()
    return os.path.join(CACHE_DIR, f"{nombre}_{fecha}.json")


def _leer_cache(nombre: str, fecha: str = None, max_age_min: int = 60):
    path = _cache_key(nombre, fecha)
    if not os.path.exists(path):
        return None
    try:
        age = time.time() - os.path.getmtime(path)
        if age > max_age_min * 60:
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _guardar_cache(nombre: str, data, fecha: str = None):
    path = _cache_key(nombre, fecha)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception as e:
        print(f"[AF] Cache write error: {e}")


def limpiar_cache_viejo(dias: int = 3):
    limite = time.time() - (dias * 86400)
    try:
        for f in os.listdir(CACHE_DIR):
            path = os.path.join(CACHE_DIR, f)
            if os.path.isfile(path) and os.path.getmtime(path) < limite:
                os.remove(path)
    except Exception:
        pass


# ═══════════════════════════════════════════
# FOTMOB — Enriquecimiento opcional seguro
# ═══════════════════════════════════════════

_fotmob_session = requests.Session()
_fotmob_session.headers.update({
    "user-agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"),
    "accept": "application/json, text/plain, */*",
    "referer": "https://www.fotmob.com/",
    "origin": "https://www.fotmob.com",
})


def _fotmob_norm(texto: str) -> str:
    texto = "".join(
        c for c in unicodedata.normalize("NFD", str(texto or ""))
        if unicodedata.category(c) != "Mn"
    ).lower()
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return " ".join(texto.split())


def _fotmob_team_tokens(nombre: str) -> list:
    base = _fotmob_norm(nombre)
    basura = {
        "fc", "cf", "sc", "ac", "club", "de", "del", "the", "city", "united",
        "athletic", "atletico", "sporting",
    }
    tokens = [t for t in base.split() if len(t) >= 3 and t not in basura]
    return tokens or base.split()


def _fotmob_get_text(url: str, cache_name: str, fecha: str = None, max_age_min: int = 180) -> str:
    cached = _leer_cache(cache_name, fecha, max_age_min=max_age_min)
    if isinstance(cached, str) and cached:
        return cached
    try:
        resp = _fotmob_session.get(url, timeout=20)
        if resp.status_code == 200 and resp.text:
            _guardar_cache(cache_name, resp.text, fecha)
            return resp.text
    except Exception:
        pass
    return ""


def _fotmob_get_json(url: str, cache_name: str, fecha: str = None, max_age_min: int = 180) -> dict:
    cached = _leer_cache(cache_name, fecha, max_age_min=max_age_min)
    if isinstance(cached, dict) and cached:
        return cached
    try:
        resp = _fotmob_session.get(url, timeout=20)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict) and data:
                _guardar_cache(cache_name, data, fecha)
                return data
    except Exception:
        pass
    return {}


def _fotmob_cache_suffix(texto: str) -> str:
    return hashlib.md5(str(texto or "").encode("utf-8")).hexdigest()[:12]


def _fotmob_guess_match_id(home_name: str, away_name: str, fecha_iso: str) -> int:
    if not fecha_iso:
        return 0
    fecha_key = str(fecha_iso).replace("-", "")[:8]
    html = _fotmob_get_text(
        f"https://www.fotmob.com/matches?date={fecha_key}",
        cache_name=f"fotmob_matches_{fecha_key}",
        fecha=fecha_key,
        max_age_min=180,
    )
    if not html:
        return 0

    home_tokens = _fotmob_team_tokens(home_name)
    away_tokens = _fotmob_team_tokens(away_name)
    best_match_id = 0
    best_score = -1

    for match in re.finditer(r"#(\d{6,9})", html):
        match_id = int(match.group(1))
        start = max(0, match.start() - 1800)
        end = min(len(html), match.end() + 1800)
        snippet = _fotmob_norm(html[start:end])
        score = 0
        score += sum(1 for t in home_tokens if t in snippet)
        score += sum(1 for t in away_tokens if t in snippet)
        if _fotmob_norm(home_name) in snippet:
            score += 3
        if _fotmob_norm(away_name) in snippet:
            score += 3
        if score > best_score and score >= 4:
            best_score = score
            best_match_id = match_id

    return best_match_id


def _fotmob_guess_match_meta(home_name: str, away_name: str, fecha_iso: str) -> dict:
    if not fecha_iso:
        return {}
    fecha_key = str(fecha_iso).replace("-", "")[:8]
    html = _fotmob_get_text(
        f"https://www.fotmob.com/matches?date={fecha_key}",
        cache_name=f"fotmob_matches_{fecha_key}",
        fecha=fecha_key,
        max_age_min=180,
    )
    if not html:
        return {}

    home_tokens = _fotmob_team_tokens(home_name)
    away_tokens = _fotmob_team_tokens(away_name)
    best = {"match_id": 0, "page_path": "", "slug_id": "", "score": -1}

    # Primer intento: ruta completa del partido dentro del HTML del calendario.
    path_pat = re.compile(r'(/matches/[^"#?\s]+/([A-Za-z0-9]+))#(\d{6,9})')
    for m in path_pat.finditer(html):
        page_path = m.group(1)
        slug_id = m.group(2)
        match_id = int(m.group(3))
        start = max(0, m.start() - 1800)
        end = min(len(html), m.end() + 1800)
        snippet = _fotmob_norm(html[start:end])
        score = 0
        score += sum(1 for t in home_tokens if t in snippet)
        score += sum(1 for t in away_tokens if t in snippet)
        if _fotmob_norm(home_name) in snippet:
            score += 3
        if _fotmob_norm(away_name) in snippet:
            score += 3
        if score > best["score"] and score >= 4:
            best = {
                "match_id": match_id,
                "page_path": page_path,
                "slug_id": slug_id,
                "score": score,
            }

    if best["match_id"]:
        return best

    # Fallback: solo match_id, sin ruta aún.
    match_id = _fotmob_guess_match_id(home_name, away_name, fecha_iso)
    return {"match_id": match_id, "page_path": "", "slug_id": "", "score": 0} if match_id else {}


def _fotmob_collect_string_values(obj, out: list):
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, str):
                limpio = " ".join(v.split())
                if len(limpio) >= 8:
                    out.append(limpio)
            elif isinstance(v, (dict, list)):
                _fotmob_collect_string_values(v, out)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                _fotmob_collect_string_values(item, out)


def _fotmob_extract_next_data(page_path: str, fecha_key: str) -> dict:
    if not page_path:
        return {}
    page_suffix = _fotmob_cache_suffix(page_path)
    html = _fotmob_get_text(
        f"https://www.fotmob.com{page_path}",
        cache_name=f"fotmob_matchpage_{fecha_key}_{page_suffix}",
        fecha=fecha_key,
        max_age_min=180,
    )
    if not html:
        return {}

    m = re.search(r'(/_next/data/[^"\']+?\.json[^"\']*)', html)
    if not m:
        return {}

    next_path = m.group(1)
    next_url = f"https://www.fotmob.com{next_path}"
    next_suffix = _fotmob_cache_suffix(next_path)
    data = _fotmob_get_json(
        next_url,
        cache_name=f"fotmob_nextdata_{fecha_key}_{next_suffix}",
        fecha=fecha_key,
        max_age_min=180,
    )
    if not data:
        return {}

    return {
        "url": next_url,
        "data": data,
    }


def _fotmob_collect_lineup_names(next_data: dict) -> list:
    lineup_names = []
    _fotmob_collect_player_names(next_data, lineup_names)
    vistos = set()
    salida = []
    for name in lineup_names:
        key = _fotmob_norm(name)
        if key and key not in vistos:
            vistos.add(key)
            salida.append(name)
    return salida


def _fotmob_get_next_pageprops(next_data: dict) -> dict:
    if not isinstance(next_data, dict):
        return {}
    return (
        next_data.get("pageProps", {})
        or next_data.get("props", {}).get("pageProps", {})
        or {}
    )


def _fotmob_parse_structured_next(next_data: dict) -> dict:
    page = _fotmob_get_next_pageprops(next_data)
    content = page.get("content", {}) if isinstance(page, dict) else {}
    match_facts = content.get("matchFacts", {}) if isinstance(content, dict) else {}
    lineup = content.get("lineup", {}) if isinstance(content, dict) else {}
    h2h = content.get("h2h", {}) if isinstance(content, dict) else {}
    general = page.get("general", {}) if isinstance(page, dict) else {}

    player_names = []
    unavailable = []
    insights = []
    about = ""
    h2h_text = ""
    predicted_xi = {}
    unavailable_by_team = {}
    venue = ""
    referee = ""
    top_scorers_names = []
    team_form = {}
    h2h_recent = []

    for side in ("homeTeam", "awayTeam"):
        side_data = lineup.get(side, {}) if isinstance(lineup, dict) else {}
        team_name = " ".join(str(side_data.get("name", "")).split())
        starters_side = []
        for p in side_data.get("starters", []) or []:
            name = " ".join(str(p.get("name", "")).split())
            if name:
                player_names.append(name)
                starters_side.append(name)
        if team_name and starters_side:
            predicted_xi[team_name] = starters_side[:11]

        unavailable_side = []
        for p in side_data.get("unavailable", []) or []:
            name = " ".join(str(p.get("name", "")).split())
            if name:
                unavailable.append(name)
                player_names.append(name)
                unavailable_side.append(name)
        if team_name and unavailable_side:
            unavailable_by_team[team_name] = unavailable_side[:8]

    for ins in match_facts.get("insights", []) or []:
        txt = " ".join(str(ins.get("text", "")).split())
        if txt:
            insights.append(txt)
        for stat in ins.get("statValues", []) or []:
            if stat.get("type") == "player" and stat.get("name"):
                player_names.append(" ".join(str(stat.get("name", "")).split()))

    top_scorers = match_facts.get("topScorers", {}) if isinstance(match_facts, dict) else {}
    for side in ("homePlayer", "awayPlayer"):
        p = top_scorers.get(side, {}) if isinstance(top_scorers, dict) else {}
        full_name = " ".join(str(p.get("fullName", "")).split())
        if full_name:
            player_names.append(full_name)
            top_scorers_names.append(full_name)

    pre_review = match_facts.get("preReview", []) if isinstance(match_facts, dict) else []
    for item in pre_review:
        title = " ".join(str(item.get("title", "")).split())
        if title:
            insights.append(title)
            break

    raw_team_form = match_facts.get("teamForm", []) if isinstance(match_facts, dict) else []
    team_names_order = [
        " ".join(str(general.get("homeTeam", {}).get("name", "")).split()),
        " ".join(str(general.get("awayTeam", {}).get("name", "")).split()),
    ]
    for idx, bloques in enumerate(raw_team_form[:2]):
        nombre_equipo = team_names_order[idx] if idx < len(team_names_order) else ""
        resultados = []
        for item in bloques[:5]:
            rs = " ".join(str(item.get("resultString", "")).split()).upper()
            marcador = " ".join(str(item.get("score", "")).split())
            rival = ""
            home = item.get("home", {}) if isinstance(item, dict) else {}
            away = item.get("away", {}) if isinstance(item, dict) else {}
            if home.get("isOurTeam"):
                rival = " ".join(str(away.get("name", "")).split())
            elif away.get("isOurTeam"):
                rival = " ".join(str(home.get("name", "")).split())
            if rs:
                resultados.append(f"{rs} {marcador} vs {rival}".strip())
        if nombre_equipo and resultados:
            team_form[nombre_equipo] = resultados

    summary = h2h.get("summary", []) if isinstance(h2h, dict) else []
    home_team = general.get("homeTeam", {}).get("name", "")
    away_team = general.get("awayTeam", {}).get("name", "")
    if len(summary) >= 3 and home_team and away_team:
        h2h_text = f"{home_team} vs {away_team}: H2H {summary[0]}-{summary[1]}-{summary[2]}"
    for item in (h2h.get("matches", []) or [])[:3]:
        status = item.get("status", {}) if isinstance(item, dict) else {}
        home = item.get("home", {}) if isinstance(item, dict) else {}
        away = item.get("away", {}) if isinstance(item, dict) else {}
        hs = " ".join(str(home.get("name", "")).split())
        as_ = " ".join(str(away.get("name", "")).split())
        score = " ".join(str(status.get("scoreStr", "")).split())
        if hs and as_ and score:
            h2h_recent.append(f"{hs} {score} {as_}")

    seo = page.get("seo", {}) if isinstance(page, dict) else {}
    desc = " ".join(str(seo.get("eventJSONLD", {}).get("description", "")).split()) if isinstance(seo, dict) else ""
    if desc:
        about = desc

    info_box = match_facts.get("infoBox", {}) if isinstance(match_facts, dict) else {}
    stadium_info = info_box.get("Stadium", {}) if isinstance(info_box, dict) else {}
    venue_name = " ".join(str(stadium_info.get("name", "")).split())
    venue_city = " ".join(str(stadium_info.get("city", "")).split())
    if venue_name:
        venue = f"{venue_name} ({venue_city})" if venue_city else venue_name
    referee_info = info_box.get("Referee", {}) if isinstance(info_box, dict) else {}
    referee = " ".join(str(referee_info.get("text", "")).split())

    vistos = set()
    player_names_clean = []
    for name in player_names:
        key = _fotmob_norm(name)
        if key and key not in vistos:
            vistos.add(key)
            player_names_clean.append(name)

    vistos = set()
    unavailable_clean = []
    for name in unavailable:
        key = _fotmob_norm(name)
        if key and key not in vistos:
            vistos.add(key)
            unavailable_clean.append(name)

    vistos = set()
    insights_clean = []
    for text in insights:
        key = _fotmob_norm(text)
        if key and key not in vistos:
            vistos.add(key)
            insights_clean.append(text)

    return {
        "player_names": player_names_clean[:24],
        "unavailable": unavailable_clean[:12],
        "insights": insights_clean[:8],
        "about": about,
        "h2h_text": h2h_text,
        "predicted_xi": predicted_xi,
        "unavailable_by_team": unavailable_by_team,
        "venue": venue,
        "referee": referee,
        "top_scorers": top_scorers_names[:4],
        "team_form": team_form,
        "h2h_recent": h2h_recent,
        "league_id": int(general.get("leagueId") or 0) if str(general.get("leagueId", "")).isdigit() else 0,
    }


def _fotmob_extract_league_id(next_data: dict) -> int:
    stack = [next_data]
    seen = 0
    while stack and seen < 15000:
        seen += 1
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k in {"leagueId", "parentLeagueId"}:
                    try:
                        n = int(v)
                        if n > 0:
                            return n
                    except Exception:
                        pass
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)
    return 0


def _fotmob_collect_insights(obj, out: list):
    if isinstance(obj, dict):
        localized = str(obj.get("localizedTextId", "")).lower()
        text = str(obj.get("text", "") or obj.get("defaultText", "")).strip()
        if text and ("insight" in localized or "insights" in localized):
            out.append(text)
        for v in obj.values():
            _fotmob_collect_insights(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _fotmob_collect_insights(item, out)


def _fotmob_collect_player_names(obj, out: list):
    if isinstance(obj, dict):
        candidate_names = []
        if obj.get("type") == "player" and obj.get("name"):
            candidate_names.append(obj.get("name"))
        if obj.get("playerId") is not None:
            candidate_names.extend([
                obj.get("fullName"),
                obj.get("name"),
                obj.get("lastName"),
            ])

        for cand in candidate_names:
            limpio = " ".join(str(cand or "").split())
            norm = _fotmob_norm(limpio)
            if not limpio or len(norm.split()) == 0:
                continue
            if len(norm) < 4:
                continue
            if any(x in norm for x in ["premier league", "la liga", "serie a", "lineup", "coach", "manager"]):
                continue
            out.append(limpio)

        for v in obj.values():
            _fotmob_collect_player_names(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _fotmob_collect_player_names(item, out)


def obtener_contexto_fotmob(home_name: str, away_name: str, fecha_iso: str) -> dict:
    """
    Capa opcional de contexto desde FotMob.
    Si falla el match o el endpoint, devuelve vacío y no rompe el bot.
    """
    meta = _fotmob_guess_match_meta(home_name, away_name, fecha_iso)
    match_id = int(meta.get("match_id") or 0)
    if not match_id:
        return {}

    fecha_key = str(fecha_iso).replace("-", "")[:8]
    details_data = _fotmob_get_json(
        f"https://www.fotmob.com/api/data/matchDetails?matchId={match_id}",
        cache_name=f"fotmob_matchdetails_{match_id}",
        fecha=fecha_key,
        max_age_min=180,
    )

    next_payload = _fotmob_extract_next_data(meta.get("page_path", ""), fecha_key)
    next_data = next_payload.get("data", {}) if isinstance(next_payload, dict) else {}

    structured_next = _fotmob_parse_structured_next(next_data) if next_data else {}

    league_id = structured_next.get("league_id") or _fotmob_extract_league_id(next_data)
    league_data = {}
    if league_id:
        league_data = _fotmob_get_json(
            f"https://www.fotmob.com/api/data/leagueDataForMatch?matchId={match_id}&leagueId={league_id}",
            cache_name=f"fotmob_leaguedata_{match_id}_{league_id}",
            fecha=fecha_key,
            max_age_min=180,
        )

    if not details_data and not next_data and not league_data:
        return {}

    insights = []
    _fotmob_collect_insights(details_data, insights)
    _fotmob_collect_insights(next_data, insights)
    _fotmob_collect_insights(league_data, insights)
    player_names = list(structured_next.get("player_names", []))
    _fotmob_collect_player_names(details_data, player_names)
    _fotmob_collect_player_names(league_data, player_names)
    player_names.extend(_fotmob_collect_lineup_names(next_data))

    unavailable_names = list(structured_next.get("unavailable", []))

    extra_texts = []
    _fotmob_collect_string_values(league_data, extra_texts)
    _fotmob_collect_string_values(next_data, extra_texts)

    vistos = set()
    insights_limpios = []
    for text in insights:
        limpio = " ".join(str(text).split())
        key = _fotmob_norm(limpio)
        if key and key not in vistos:
            vistos.add(key)
            insights_limpios.append(limpio)

    vistos_players = set()
    player_names_limpios = []
    for text in player_names:
        limpio = " ".join(str(text).split())
        key = _fotmob_norm(limpio)
        if key and key not in vistos_players:
            vistos_players.add(key)
            player_names_limpios.append(limpio)

    about_text = structured_next.get("about", "")
    for text in extra_texts:
        low = text.lower()
        if home_name.lower()[:4] in low or away_name.lower()[:4] in low:
            if any(p in low for p in ["faces", "part of", "league", "match", "stadium", "season"]):
                about_text = text
                break

    h2h_text = structured_next.get("h2h_text", "")

    return {
        "match_id": match_id,
        "page_path": meta.get("page_path", ""),
        "league_id": league_id,
        "insights": (structured_next.get("insights", []) + insights_limpios)[:6],
        "player_names": player_names_limpios[:16],
        "unavailable": unavailable_names,
        "about": about_text,
        "h2h": h2h_text,
        "predicted_xi": structured_next.get("predicted_xi", {}),
        "unavailable_by_team": structured_next.get("unavailable_by_team", {}),
        "venue": structured_next.get("venue", ""),
        "referee": structured_next.get("referee", ""),
        "top_scorers": structured_next.get("top_scorers", []),
        "team_form": structured_next.get("team_form", {}),
        "h2h_recent": structured_next.get("h2h_recent", []),
    }


# ═══════════════════════════════════════════
# MAPEO DE ESTADOS
# ═══════════════════════════════════════════

_STATUS_TO_STATE_ID = {
    "NS": 1, "TBD": 1,
    "1H": 2, "HT": 3, "2H": 4,
    "FT": 5, "AET": 5, "PEN": 5,
    "ET": 6, "BT": 6,
    "SUSP": 7, "INT": 7,
    "PST": 8, "CANC": 9, "ABD": 9,
    "AWD": 10, "WO": 10, "LIVE": 2,
}

_STATUS_EMOJI = {
    "NS": "🕐 Sin empezar", "TBD": "🕐 Por definir",
    "1H": "⚡ 1er Tiempo", "HT": "⏸️ Entretiempo",
    "2H": "⚡ 2do Tiempo", "ET": "⚡ Tiempo Extra",
    "BT": "⏸️ Descanso", "FT": "✅ Finalizado",
    "AET": "✅ Finalizado (ET)", "PEN": "✅ Finalizado (Pen)",
    "SUSP": "⚠️ Suspendido", "INT": "⚠️ Interrumpido",
    "PST": "⏳ Pospuesto", "CANC": "❌ Cancelado",
    "ABD": "❌ Abandonado", "AWD": "⚖️ Adjudicado",
    "WO": "⚖️ WO", "LIVE": "⚡ EN VIVO",
}


# ═══════════════════════════════════════════
# 1. PARTIDOS DEL DÍA — Base de Datos Local
# ═══════════════════════════════════════════

def _obtener_partidos_local(fecha_str):
    """
    Lee los partidos directamente de la base de datos local en milisegundos.
    Cero bloqueos, cero llamadas gastadas a la API.
    """
    conn = db._conn()
    rows = conn.execute(
        "SELECT * FROM calendario WHERE fecha = ? ORDER BY league_id, hora", 
        (fecha_str,)
    ).fetchall()
    conn.close()

    partidos = []
    for r in rows:
        lid = r["league_id"]
        liga_info = TODAS_LIGAS.get(lid, {})
        
        partidos.append({
            "fixture_id": r["fixture_id"],
            "league_id": lid,
            "liga_nombre": liga_info.get("nombre", f"Liga {lid}"),
            "liga_pais": liga_info.get("pais", "🌍"),
            "home_name": r["home_name"],
            "away_name": r["away_name"],
            "hora": r["hora"],
            "en_vivo": False,       
            "score": "",
            "needs_af_id": False    # CRUCIAL: Ya son los IDs oficiales
        })
    return partidos


def obtener_partidos_hoy() -> list:
    hoy = str(date.today())
    partidos = _obtener_partidos_local(hoy)
    partidos = _enriquecer_con_estado_live(partidos, hoy)
    # Filtrar los ya terminados — no tiene sentido apostar en ellos
    estados_fin = {"FT", "AET", "PEN", "CANC", "ABD", "AWD", "WO"}
    ahora = datetime.now()
    resultado = []
    for p in partidos:
        # Si la API dijo que terminó, fuera
        if p.get("estado_raw", "") in estados_fin:
            continue
        # Si no tenemos estado en la API, filtrar por hora local:
        # partidos cuya hora programada fue hace más de 115 min casi seguro terminaron
        hora_str = p.get("hora", "")
        if hora_str and hora_str != "?":
            try:
                h, m = map(int, hora_str.split(":"))
                hora_partido = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
                minutos_transcurridos = (ahora - hora_partido).total_seconds() / 60
                if minutos_transcurridos > 115:
                    continue  # Muy probablemente terminó
            except Exception:
                pass
        resultado.append(p)
    return resultado


def _enriquecer_con_estado_live(partidos: list, fecha: str = None) -> list:
    """
    Enriquece los partidos del día con estado real desde la API.
    - live=all  → partidos EN VIVO ahora mismo
    - date+status FT/AET/PEN → partidos terminados hoy
    Cache de 2 minutos. Si la API falla, devuelve los partidos sin bloquear.
    """
    if not partidos:
        return partidos

    if fecha is None:
        fecha = str(date.today())

    try:
        cached = _leer_cache("live_states", max_age_min=2)
        if cached is None:
            cached = {}
            # 1️⃣ En vivo
            data_live = _get("fixtures", {"live": "all"})
            for f in data_live.get("response", []):
                fid = f.get("fixture", {}).get("id")
                if fid:
                    cached[str(fid)] = f
            # 2️⃣ Terminados hoy (para poder filtrarlos correctamente)
            for status_code in ("FT", "AET", "PEN"):
                data_ft = _get("fixtures", {"date": fecha, "status": status_code})
                for f in data_ft.get("response", []):
                    fid = f.get("fixture", {}).get("id")
                    if fid and str(fid) not in cached:
                        cached[str(fid)] = f
            _guardar_cache("live_states", cached)

        for p in partidos:
            fid = str(p.get("fixture_id"))
            live_data = cached.get(fid)
            if live_data:
                status = live_data.get("fixture", {}).get("status", {})
                status_short = status.get("short", "")
                goals = live_data.get("goals", {})
                score_h = goals.get("home")
                score_a = goals.get("away")
                state_id = _STATUS_TO_STATE_ID.get(status_short, 0)
                p["en_vivo"] = state_id in (2, 3, 4, 6)
                p["score"] = (f"{score_h}-{score_a}"
                              if score_h is not None and score_a is not None else "")
                p["estado_raw"] = status_short
                p["estado"] = _STATUS_EMOJI.get(status_short, status_short)
                p["minuto"] = status.get("elapsed")
    except Exception as e:
        print(f"[AF] ⚠️ _enriquecer_con_estado_live falló: {e}")

    return partidos


def obtener_partidos_manana() -> list:
    manana = str(date.today() + timedelta(days=1))
    return _obtener_partidos_local(manana)


def obtener_partidos_fecha_af(fecha: str) -> list:
    """Mantenida como fallback interno heredado"""
    cache_name = f"fixtures_{fecha}"
    cached = _leer_cache(cache_name, fecha, max_age_min=30)
    if cached is not None:
        return cached

    print(f"[AF] 🌐 Descargando fixtures AF {fecha} (fallback)...")
    partidos = []
    for liga_id in LIGA_IDS:
        liga_info = TODAS_LIGAS.get(liga_id, {})
        season = liga_info.get("season", 2025)
        data = _get("fixtures", {"date": fecha, "league": liga_id, "season": season})
        fixtures = data.get("response", [])
        for f in fixtures:
            partidos.append(_formatear_fixture(f))

    partidos.sort(key=lambda p: (
        TODAS_LIGAS.get(p["league_id"], {}).get("tier", 9),
        p.get("starting_at", "")
    ))
    _guardar_cache(cache_name, partidos, fecha)
    return partidos


def buscar_fixture_af(home_name: str, away_name: str, liga_id: int, fecha: str) -> int:
    """Mantenida para compatibilidad profunda con resoluciones legacy"""
    home_short = home_name[:6].lower()
    away_short = away_name[:6].lower()

    cache_liga = f"fixtures_liga_{liga_id}_{fecha}"
    cached_liga = _leer_cache(cache_liga, fecha, max_age_min=120)
    if cached_liga:
        for p in cached_liga:
            if (home_short in p.get("home_name", "").lower() and
                    away_short in p.get("away_name", "").lower()):
                return p.get("fixture_id", 0)

    print(f"[AF] 🔍 Buscando fixture: {home_name} vs {away_name} | Liga {liga_id} | {fecha}")
    liga_info = TODAS_LIGAS.get(liga_id, {})
    season = liga_info.get("season", 2025)
    data = _get("fixtures", {"date": fecha, "league": liga_id, "season": season})
    fixtures = data.get("response", [])

    partidos_liga = []
    for f in fixtures:
        formatted = _formatear_fixture(f)
        partidos_liga.append(formatted)

    if partidos_liga:
        _guardar_cache(cache_liga, partidos_liga, fecha)

    for p in partidos_liga:
        if (home_short in p.get("home_name", "").lower() and
                away_short in p.get("away_name", "").lower()):
            return p.get("fixture_id", 0)

    home_4 = home_name[:4].lower()
    away_4 = away_name[:4].lower()
    for p in partidos_liga:
        if (home_4 in p.get("home_name", "").lower() and
                away_4 in p.get("away_name", "").lower()):
            return p.get("fixture_id", 0)

    return 0


def _formatear_fixture(f: dict) -> dict:
    fix = f.get("fixture", {})
    league = f.get("league", {})
    teams = f.get("teams", {})
    goals = f.get("goals", {})
    venue = fix.get("venue", {})
    status = fix.get("status", {})
    status_short = status.get("short", "")
    liga_id = league.get("id", 0)
    liga_info = TODAS_LIGAS.get(liga_id, {})
    fecha_str = fix.get("date", "")
    hora = _extraer_hora(fecha_str)
    starting_at = fecha_str[:19].replace("T", " ") if fecha_str else ""
    state_id = _STATUS_TO_STATE_ID.get(status_short, 0)
    en_vivo = state_id in (2, 3, 4, 6)

    score_h = goals.get("home")
    score_a = goals.get("away")
    score_str = f"{score_h}-{score_a}" if score_h is not None and score_a is not None else ""

    return {
        "fixture_id": fix.get("id"),
        "ss_event_id": None,
        "needs_af_id": False,
        "league_id": liga_id,
        "liga_nombre": liga_info.get("nombre", league.get("name", "?")),
        "liga_pais": liga_info.get("pais", ""),
        "home_id": teams.get("home", {}).get("id"),
        "home_name": teams.get("home", {}).get("name", "?"),
        "away_id": teams.get("away", {}).get("id"),
        "away_name": teams.get("away", {}).get("name", "?"),
        "score_home": score_h,
        "score_away": score_a,
        "score": score_str,
        "en_vivo": en_vivo,
        "estado": _STATUS_EMOJI.get(status_short, status_short),
        "estado_raw": status_short,
        "state_id": state_id,
        "minuto": status.get("elapsed"),
        "hora": hora,
        "starting_at": starting_at,
        "venue": venue.get("name", "") if isinstance(venue, dict) else "",
        "season_id": league.get("season"),
        "round_id": league.get("round"),
        "referee": fix.get("referee", ""),
    }


def _extraer_hora(fecha_iso: str) -> str:
    try:
        dt = datetime.fromisoformat(fecha_iso.replace("Z", "+00:00"))
        dt_col = dt - timedelta(hours=5)
        return dt_col.strftime("%H:%M")
    except Exception:
        return "?"


# ═══════════════════════════════════════════
# 2. DETALLE COMPLETO DE FIXTURE
# ═══════════════════════════════════════════

def obtener_detalle_fixture(fixture_id: int) -> dict:
    data = _get("fixtures", {"id": fixture_id})
    fixtures = data.get("response", [])
    if not fixtures:
        return {}

    base = _formatear_fixture(fixtures[0])

    stats_data = _get("fixtures/statistics", {"fixture": fixture_id})
    stats_raw = stats_data.get("response", [])
    base["estadisticas"] = _parsear_estadisticas(
        stats_raw, base["home_id"], base["away_id"])

    events_data = _get("fixtures/events", {"fixture": fixture_id})
    base["eventos"] = events_data.get("response", [])

    lineups_data = _get("fixtures/lineups", {"fixture": fixture_id})
    lineups = lineups_data.get("response", [])
    base["alineacion_home"] = lineups[0] if len(lineups) > 0 else {}
    base["alineacion_away"] = lineups[1] if len(lineups) > 1 else {}

    return base


def _parsear_estadisticas(stats_raw: list, home_id: int, away_id: int) -> dict:
    resultado = {"home": {}, "away": {}}
    for team_stats in stats_raw:
        team = team_stats.get("team", {})
        team_id = team.get("id")
        stats = team_stats.get("statistics", [])
        side = "home" if team_id == home_id else "away"
        for s in stats:
            tipo = s.get("type", "?")
            valor = s.get("value", 0)
            if valor is None:
                valor = 0
            resultado[side][tipo] = valor
    return resultado


# ═══════════════════════════════════════════
# 3. FORMA RECIENTE
# ═══════════════════════════════════════════

def _procesar_raw_fixtures(fixtures_raw, team_id):
    forma = []
    for f in fixtures_raw:
        fix = f.get("fixture", {})
        teams = f.get("teams", {})
        goals = f.get("goals", {})
        league = f.get("league", {})
        home_name = teams.get("home", {}).get("name", "?")
        away_name = teams.get("away", {}).get("name", "?")
        home_id_f = teams.get("home", {}).get("id")
        g_home = goals.get("home", 0) or 0
        g_away = goals.get("away", 0) or 0
        es_local = (home_id_f == team_id)
        if es_local:
            res = "W" if g_home > g_away else ("D" if g_home == g_away else "L")
        else:
            res = "W" if g_away > g_home else ("D" if g_home == g_away else "L")
        forma.append({
            "home": home_name, "away": away_name,
            "score": f"{g_home}-{g_away}", "resultado": res,
            "liga": league.get("name", ""), "fecha": fix.get("date", "")[:10],
        })
    return forma


def obtener_forma_equipo(team_id: int, limit: int = 5) -> list:
    cache_name = f"forma_{team_id}"
    cached = _leer_cache(cache_name, max_age_min=120)
    if cached is not None:
        return cached[:limit]

    db_cached = db.get_last_fixtures(team_id, limit, max_hours=24)
    if db_cached and isinstance(db_cached, list) and len(db_cached) > 0:
        if isinstance(db_cached[0], dict) and "resultado" in db_cached[0]:
            return db_cached[:limit]
        elif isinstance(db_cached[0], dict) and "fixture" in db_cached[0]:
            forma = _procesar_raw_fixtures(db_cached, team_id)
            if forma:
                _guardar_cache(cache_name, forma)
                return forma[:limit]

    data = _get("fixtures", {"team": team_id, "last": limit})
    fixtures = data.get("response", [])
    forma = _procesar_raw_fixtures(fixtures, team_id)
    _guardar_cache(cache_name, forma)
    db.save_last_fixtures(team_id, limit, forma)
    return forma


def forma_a_texto(forma: list, nombre_equipo: str) -> str:
    if not forma:
        return f"Sin datos recientes de {nombre_equipo}"
    iconos = {"W": "✅", "D": "🟡", "L": "❌"}
    racha = " ".join([iconos.get(f["resultado"], "?") for f in forma])
    wins = sum(1 for f in forma if f["resultado"] == "W")
    draws = sum(1 for f in forma if f["resultado"] == "D")
    losses = sum(1 for f in forma if f["resultado"] == "L")
    texto = f"📊 {nombre_equipo}: {racha} ({wins}V {draws}E {losses}D)\n"
    for f in forma:
        texto += f"  {f['fecha']}: {f['home']} {f['score']} {f['away']} ({f['liga']})\n"
    return texto


# ═══════════════════════════════════════════
# 4. HEAD-TO-HEAD
# ═══════════════════════════════════════════

def obtener_h2h(team1_id: int, team2_id: int, limit: int = 10) -> list:
    db_cached = db.get_h2h(team1_id, team2_id, max_hours=720)
    if db_cached:
        return db_cached[:limit]

    cache_name = f"h2h_{min(team1_id, team2_id)}_{max(team1_id, team2_id)}"
    cached = _leer_cache(cache_name, max_age_min=1440)
    if cached is not None:
        db.save_h2h(team1_id, team2_id, cached)
        return cached[:limit]

    data = _get("fixtures/headtohead", {
        "h2h": f"{team1_id}-{team2_id}", "last": limit
    })
    fixtures = data.get("response", [])
    resultado = []
    for f in fixtures:
        resultado.append({
            "fixture": f.get("fixture", {}),
            "teams": f.get("teams", {}),
            "goals": f.get("goals", {}),
            "league": f.get("league", {}),
        })
    _guardar_cache(cache_name, resultado)
    db.save_h2h(team1_id, team2_id, resultado)
    return resultado


def h2h_a_texto(h2h: list, home_name: str, away_name: str) -> str:
    if not h2h:
        return "Sin historial de enfrentamientos"
    wins_home, wins_away, draws = 0, 0, 0
    texto = f"⚔️ H2H: {home_name} vs {away_name} (últimos {len(h2h)})\n"
    for f in h2h:
        fix = f.get("fixture", {})
        teams = f.get("teams", {})
        goals = f.get("goals", {})
        h_name = teams.get("home", {}).get("name", "?")
        a_name = teams.get("away", {}).get("name", "?")
        g_home = goals.get("home", 0) or 0
        g_away = goals.get("away", 0) or 0
        fecha = fix.get("date", "")[:10]
        texto += f"  {fecha}: {h_name} {g_home}-{g_away} {a_name}\n"
        if g_home > g_away:
            if h_name == home_name: wins_home += 1
            else: wins_away += 1
        elif g_home < g_away:
            if h_name == home_name: wins_away += 1
            else: wins_home += 1
        else:
            draws += 1
    texto += f"📈 Balance: {home_name} {wins_home}V | {draws}E | {wins_away}V {away_name}\n"
    return texto


# ═══════════════════════════════════════════
# 5. STANDINGS
# ═══════════════════════════════════════════

def obtener_standings(season_id: int, league_id: int = None) -> list:
    if league_id:
        db_cached = db.get_standings(league_id, season_id, max_hours=24)
        if db_cached:
            return db_cached

    cache_name = f"standings_{league_id}_{season_id}"
    cached = _leer_cache(cache_name, max_age_min=120)
    if cached is not None:
        if league_id:
            db.save_standings(league_id, season_id, cached)
        return cached
    if league_id is None:
        return []

    data = _get("standings", {"league": league_id, "season": season_id})
    resp = data.get("response", [])
    _guardar_cache(cache_name, resp)
    db.save_standings(league_id, season_id, resp)
    return resp


def standings_a_texto(standings: list, home_name: str, away_name: str) -> str:
    if not standings:
        return "Sin datos de tabla"
    texto = "🏆 TABLA DE POSICIONES:\n"
    for league_data in standings:
        league_standings = league_data.get("league", {}).get("standings", [])
        for group in league_standings:
            for item in group:
                name = item.get("team", {}).get("name", "")
                if name in [home_name, away_name]:
                    pos = item.get("rank", "?")
                    pts = item.get("points", 0)
                    played = item.get("all", {}).get("played", 0)
                    wins = item.get("all", {}).get("win", 0)
                    draws_t = item.get("all", {}).get("draw", 0)
                    losses = item.get("all", {}).get("lose", 0)
                    gf = item.get("all", {}).get("goals", {}).get("for", 0)
                    gc = item.get("all", {}).get("goals", {}).get("against", 0)
                    form_str = item.get("form", "")
                    texto += (f"  #{pos} {name}: {pts}pts | {played}PJ | "
                              f"{wins}V {draws_t}E {losses}D | {gf}GF {gc}GC")
                    if form_str:
                        texto += f" | Forma: {form_str}"
                    texto += "\n"
    return texto


# ═══════════════════════════════════════════
# 6. ODDS
# ═══════════════════════════════════════════

# Jerarquía de bookmakers de referencia (para usuarios de Betplay Colombia)
# Bet365 (8) → Pinnacle (5) → William Hill (6) → cualquier bookmaker
# Betplay sigue línea de precios de Bet365 y Pinnacle
_BOOKMAKERS_PRIORIDAD = [
    (8,  "Bet365"),       # Principal — más similar a Betplay
    (5,  "Pinnacle"),     # Mejor referencia mundial (cuotas más justas)
    (6,  "William Hill"), # Alternativa europea extendida
]

def obtener_odds(fixture_id: int, en_vivo: bool = False) -> dict:
    if en_vivo:
        data = _get("odds/live", {"fixture": fixture_id})
        odds = data.get("response", [])
        if odds:
            return {
                "odds": odds, "tipo": "live",
                "aviso": "⚠️⚠️ CUOTAS EN VIVO — Cambian cada minuto."
            }

        # Si no hay live, intentar pre-match con jerarquía de bookmakers
        for bk_id, bk_name in _BOOKMAKERS_PRIORIDAD:
            data = _get("odds", {"fixture": fixture_id, "bookmaker": bk_id})
            bk_odds = data.get("response", [])
            if bk_odds:
                return {
                    "odds": bk_odds,
                    "tipo": "prematch_fallback",
                    "aviso": f"⚠️ EN VIVO pero cuotas PRE-MATCH de {bk_name}."
                }
        return {"odds": [], "tipo": "prematch_fallback", "aviso": "⚠️ EN VIVO sin cuotas disponibles."}

    else:
        cache_name = f"odds_{fixture_id}"
        cached = _leer_cache(cache_name, max_age_min=30)
        if cached is not None:
            return {"odds": cached, "tipo": "prematch", "aviso": "Cuotas pre-match (Cache)."}

        # Intentar bookmakers en orden de prioridad
        for bk_id, bk_name in _BOOKMAKERS_PRIORIDAD:
            data = _get("odds", {"fixture": fixture_id, "bookmaker": bk_id})
            odds = data.get("response", [])
            if odds:
                _guardar_cache(cache_name, odds)
                return {
                    "odds": odds,
                    "tipo": "prematch",
                    "aviso": f"Cuotas pre-match ({bk_name})."
                }
            print(f"[ODDS] {bk_name} sin cuotas para fixture {fixture_id}, probando siguiente...")

        # Último recurso: cualquier bookmaker disponible
        print(f"[ODDS] ⚠️ Ningún bookmaker preferido disponible. Buscando en todos...")
        data_all = _get("odds", {"fixture": fixture_id})
        odds_all = data_all.get("response", [])
        if odds_all:
            _guardar_cache(cache_name, odds_all)
            return {"odds": odds_all, "tipo": "prematch", "aviso": "Cuotas pre-match (otros bookmakers)."}

        return {"odds": [], "tipo": "error", "aviso": "No se encontraron cuotas."}



def odds_a_texto(odds_data) -> str:
    if isinstance(odds_data, list):
        odds_list = odds_data
        aviso = ""
    elif isinstance(odds_data, dict):
        odds_list = odds_data.get("odds", [])
        aviso = odds_data.get("aviso", "")
    else:
        return "Sin cuotas disponibles"

    if not odds_list:
        return "Sin cuotas disponibles"

    texto = ""
    if aviso:
        texto += f"{aviso}\n\n"
    texto += "💰 CUOTAS TODOS LOS MERCADOS:\n"

    for bookmaker_data in odds_list[:2]:
        bookmaker = bookmaker_data.get("bookmakers", [])
        for bk in bookmaker[:2]:
            bk_name = bk.get("name", "?")
            bets = bk.get("bets", [])
            for bet in bets:
                market = bet.get("name", "?")
                values = bet.get("values", [])
                if not values:
                    continue
                texto += f"  📌 {market} ({bk_name}):\n"
                for v in values[:10]:
                    label = v.get("value", "?")
                    odd = v.get("odd", "?")
                    texto += f"    {label}: @{odd}\n"
    return texto


# ═══════════════════════════════════════════
# 7. PREDICTIONS
# ═══════════════════════════════════════════

def obtener_predictions(fixture_id: int) -> dict:
    db_cached = db.get_predictions(fixture_id, max_hours=12)
    if db_cached:
        return db_cached

    cache_name = f"pred_{fixture_id}"
    cached = _leer_cache(cache_name, max_age_min=60)
    if cached is not None:
        db.save_predictions(fixture_id, cached)
        return cached

    data = _get("predictions", {"fixture": fixture_id})
    resp = data.get("response", [])
    resultado = resp[0] if resp else {}
    if resultado:
        _guardar_cache(cache_name, resultado)
        db.save_predictions(fixture_id, resultado)
    return resultado


def predictions_a_texto(preds: dict) -> str:
    if not preds:
        return ""
    texto = "🔭 PREDICCIONES IA:\n"
    predictions = preds.get("predictions", {})
    winner = predictions.get("winner", {})
    if winner:
        texto += f"  Ganador probable: {winner.get('name', '?')} ({winner.get('comment', '')})\n"
    advice = predictions.get("advice", "")
    if advice:
        texto += f"  Consejo: {advice}\n"
    percent = predictions.get("percent", {})
    if percent:
        texto += f"  Prob: Local {percent.get('home','?')} | Empate {percent.get('draw','?')} | Visitante {percent.get('away','?')}\n"
    return texto


# ═══════════════════════════════════════════
# 8. LESIONADOS/SUSPENDIDOS
# ═══════════════════════════════════════════

def obtener_sidelined(fixture_id: int) -> list:
    data = _get("injuries", {"fixture": fixture_id})
    return data.get("response", [])


def sidelined_a_texto(sidelined: list) -> str:
    if not sidelined:
        return ""
    texto = "🏥 LESIONADOS/SUSPENDIDOS:\n"
    for s in sidelined:
        player = s.get("player", {})
        team = s.get("team", {})
        texto += f"  🚑 {player.get('name', '?')} ({team.get('name', '?')}) — {player.get('reason', '?')}\n"
    return texto


# ═══════════════════════════════════════════
# 9. EVENTOS (cronología)
# ═══════════════════════════════════════════

def eventos_a_texto(events: list, home_id: int, away_id: int,
                    home_name: str, away_name: str) -> str:
    if not events:
        return ""
    texto = "⚡ CRONOLOGÍA EN VIVO:\n"
    for ev in sorted(events, key=lambda x: x.get("time", {}).get("elapsed", 0)):
        minuto = ev.get("time", {}).get("elapsed", "?")
        tipo = ev.get("type", "")
        detail = ev.get("detail", "")
        player = ev.get("player", {}).get("name", "")
        team_id = ev.get("team", {}).get("id")
        equipo = (home_name if team_id == home_id
                  else away_name if team_id == away_id else "?")
        icono = "📝"
        tl = tipo.lower()
        dl = detail.lower()
        if tl == "goal" and "own" not in dl:
            icono = "⚽"
        elif "own" in dl:
            icono = "🔴⚽"
        elif "yellow" in dl:
            icono = "🟨"
        elif "red" in dl:
            icono = "🟥"
        elif tl == "subst":
            icono = "🔄"
        elif "penalty" in dl:
            icono = "🎯"
        elif "var" in tl or "var" in dl:
            icono = "📺"
        if player:
            texto += f"  {icono} {minuto}' {player} ({equipo}) — {detail}\n"
        else:
            texto += f"  {icono} {minuto}' {detail} ({equipo})\n"
    return texto


# ═══════════════════════════════════════════
# 10. ESTADÍSTICAS TEMPORADA
# ═══════════════════════════════════════════

def obtener_stats_equipo_season(team_id: int, season: int, league_id: int) -> dict:
    db_cached = db.get_team_stats(team_id, league_id, season, max_hours=24)
    if db_cached:
        return db_cached

    cache_name = f"teamstats_{team_id}_{league_id}_{season}"
    cached = _leer_cache(cache_name, max_age_min=240)
    if cached is not None:
        db.save_team_stats(team_id, league_id, season, cached)
        return cached

    data = _get("teams/statistics", {
        "team": team_id, "season": season, "league": league_id
    })
    resp = data.get("response", {})
    if resp:
        _guardar_cache(cache_name, resp)
        db.save_team_stats(team_id, league_id, season, resp)
    return resp


def stats_equipo_a_texto(stats: dict, nombre: str) -> str:
    if not stats:
        return ""
    texto = f"📈 STATS TEMPORADA {nombre}:\n"

    fixtures = stats.get("fixtures", {})
    played_h = fixtures.get("played", {}).get("home", 0)
    played_a = fixtures.get("played", {}).get("away", 0)
    played = played_h + played_a
    if played == 0:
        return ""

    wins_h = fixtures.get("wins", {}).get("home", 0)
    wins_a = fixtures.get("wins", {}).get("away", 0)
    draws_h = fixtures.get("draws", {}).get("home", 0)
    draws_a = fixtures.get("draws", {}).get("away", 0)
    loses_h = fixtures.get("loses", {}).get("home", 0)
    loses_a = fixtures.get("loses", {}).get("away", 0)
    texto += f"  PJ: {played} (Casa {played_h} | Fuera {played_a})\n"
    texto += f"  Casa: {wins_h}V {draws_h}E {loses_h}D | Fuera: {wins_a}V {draws_a}E {loses_a}D\n"

    goals_for = stats.get("goals", {}).get("for", {})
    goals_against = stats.get("goals", {}).get("against", {})
    gf_total = goals_for.get("total", {}).get("total", 0) or 0
    ga_total = goals_against.get("total", {}).get("total", 0) or 0
    gf_home = goals_for.get("total", {}).get("home", 0) or 0
    gf_away = goals_for.get("total", {}).get("away", 0) or 0
    ga_home = goals_against.get("total", {}).get("home", 0) or 0
    ga_away = goals_against.get("total", {}).get("away", 0) or 0

    texto += f"  Goles favor: {gf_total} total ({round(gf_total/played, 2)}/p)"
    if played_h > 0:
        texto += f" | Casa: {gf_home} ({round(gf_home/played_h, 2)}/p)"
    if played_a > 0:
        texto += f" | Fuera: {gf_away} ({round(gf_away/played_a, 2)}/p)"
    texto += "\n"

    texto += f"  Goles contra: {ga_total} total ({round(ga_total/played, 2)}/p)\n"

    cards = stats.get("cards", {})
    yellow = cards.get("yellow", {})
    red = cards.get("red", {})
    total_yellow = sum(
        (v.get("total", 0) or 0) for v in yellow.values() if isinstance(v, dict))
    total_red = sum(
        (v.get("total", 0) or 0) for v in red.values() if isinstance(v, dict))
    texto += f"  Tarjetas: {total_yellow} amarillas ({round(total_yellow/played, 1)}/p) + {total_red} rojas\n"

    lineups = stats.get("lineups", [])
    if lineups:
        formation = lineups[0].get("formation", "")
        played_f = lineups[0].get("played", 0)
        if formation:
            texto += f"  Formación habitual: {formation} (usada {played_f} veces)\n"

    return texto


# ═══════════════════════════════════════════
# 11. JUGADORES CLAVE
# ═══════════════════════════════════════════

def obtener_jugadores_equipo(team_id: int, season: int, league_id: int) -> list:
    db_cached = db.get_players(team_id, league_id, season, max_hours=48)
    if db_cached:
        return db_cached

    cache_name = f"players_{team_id}_{season}_{league_id}"
    cached = _leer_cache(cache_name, max_age_min=360)
    if cached is not None:
        db.save_players(team_id, league_id, season, cached)
        return cached

    data = _get("players", {"team": team_id, "season": season, "league": league_id})
    jugadores = data.get("response", [])

    paging = data.get("paging", {})
    total_pages = paging.get("total", 1)
    if total_pages > 1 and total_pages <= 3:
        for page in range(2, total_pages + 1):
            data2 = _get("players", {"team": team_id, "season": season,
                                      "league": league_id, "page": page})
            jugadores.extend(data2.get("response", []))

    if jugadores:
        _guardar_cache(cache_name, jugadores)
        db.save_players(team_id, league_id, season, jugadores)
    return jugadores


def jugadores_clave_a_texto(jugadores: list, team_name: str, lineup_ids: list = None) -> str:
    if not jugadores:
        return ""

    parsed = []
    for j in jugadores:
        player = j.get("player", {})
        stats_list = j.get("statistics", [])
        if not stats_list:
            continue
        s = stats_list[0]
        pid = player.get("id", 0)
        nombre = player.get("name", "?")
        pos = s.get("games", {}).get("position", "?")
        apariciones = s.get("games", {}).get("appearences", 0) or 0

        if apariciones < 3:
            continue

        goles = s.get("goals", {}).get("total", 0) or 0
        asistencias = s.get("goals", {}).get("assists", 0) or 0
        shots_total = s.get("shots", {}).get("total", 0) or 0
        shots_on = s.get("shots", {}).get("on", 0) or 0
        yellow = s.get("cards", {}).get("yellow", 0) or 0
        red = s.get("cards", {}).get("red", 0) or 0
        fouls_committed = s.get("fouls", {}).get("committed", 0) or 0
        penalty_scored = s.get("penalty", {}).get("scored", 0) or 0
        penalty_won = s.get("penalty", {}).get("won", 0) or 0

        shots_on_avg = round(shots_on / apariciones, 2) if apariciones else 0
        shots_total_avg = round(shots_total / apariciones, 2) if apariciones else 0
        yellow_avg = round(yellow / apariciones, 2) if apariciones else 0
        fouls_avg = round(fouls_committed / apariciones, 2) if apariciones else 0
        goles_avg = round(goles / apariciones, 2) if apariciones else 0

        parsed.append({
            "id": pid, "nombre": nombre, "pos": pos,
            "apariciones": apariciones, "goles": goles, "goles_avg": goles_avg,
            "asistencias": asistencias,
            "shots_total_avg": shots_total_avg, "shots_on_avg": shots_on_avg,
            "yellow": yellow, "yellow_avg": yellow_avg, "red": red,
            "fouls_avg": fouls_avg, "fouls": fouls_committed,
            "penalty_won": penalty_won, "penalty_scored": penalty_scored,
            "es_titular": pid in lineup_ids if lineup_ids else True,
        })

    if not parsed:
        return ""

    if lineup_ids:
        titulares = [p for p in parsed if p["es_titular"]]
    else:
        titulares = parsed

    if not titulares:
        titulares = parsed

    texto = f"\n👤 JUGADORES CLAVE {team_name}:\n"

    tiradores = sorted(titulares, key=lambda x: x["shots_on_avg"], reverse=True)[:3]
    if tiradores and tiradores[0]["shots_on_avg"] > 0:
        texto += "  🎯 TIRADORES (disparos al arco/partido):\n"
        for p in tiradores:
            if p["shots_on_avg"] > 0:
                texto += (f"    {p['nombre']} ({p['pos']}): "
                          f"{p['shots_on_avg']} al arco/p | "
                          f"{p['shots_total_avg']} totales/p | "
                          f"{p['goles']}G en {p['apariciones']}PJ\n")

    goleadores = sorted(titulares, key=lambda x: x["goles"], reverse=True)[:3]
    if goleadores and goleadores[0]["goles"] > 0:
        texto += "  ⚽ GOLEADORES:\n"
        for p in goleadores:
            if p["goles"] > 0:
                texto += (f"    {p['nombre']}: {p['goles']}G {p['asistencias']}A "
                          f"en {p['apariciones']}PJ ({p['goles_avg']} goles/p)\n")

    tarjeteros = sorted(titulares, key=lambda x: x["yellow_avg"], reverse=True)[:3]
    if tarjeteros and tarjeteros[0]["yellow_avg"] > 0.15:
        texto += "  🟨 TARJETEROS (amarillas/partido):\n"
        for p in tarjeteros:
            if p["yellow_avg"] > 0.15:
                texto += (f"    {p['nombre']} ({p['pos']}): "
                          f"{p['yellow_avg']} amarillas/p | "
                          f"{p['yellow']}🟨 {p['red']}🟥 en {p['apariciones']}PJ\n")

    return texto


def _extraer_lineup_ids(alineacion: dict) -> list:
    ids = []
    start_xi = alineacion.get("startXI", [])
    for slot in start_xi:
        player = slot.get("player", {})
        pid = player.get("id")
        if pid:
            ids.append(pid)
    return ids


def obtener_alineaciones(fixture_id: int) -> list:
    """Busca las alineaciones confirmadas. Devuelve lista con local y visitante."""
    data = _get("fixtures/lineups", {"fixture": fixture_id})
    return data.get("response", [])


# ═══════════════════════════════════════════
# 12. PROMEDIOS CORNERS/TARJETAS
# ═══════════════════════════════════════════

def calcular_promedios_equipo(team_id: int, limit: int = 10) -> dict:
    db_cached = db.get_team_stats(team_id, 0, limit, max_hours=24)
    if db_cached:
        return db_cached

    cache_name = f"promedios_{team_id}"
    cached = _leer_cache(cache_name, max_age_min=240)
    if cached is not None:
        db.save_team_stats(team_id, 0, limit, cached)
        return cached

    data = _get("fixtures", {"team": team_id, "last": limit})
    fixtures = data.get("response", [])

    total_corners_favor = 0
    total_corners_contra = 0
    total_cards = 0
    total_shots = 0
    total_shots_on = 0
    partidos_con_stats = 0

    for f in fixtures:
        fix_id = f.get("fixture", {}).get("id")
        teams = f.get("teams", {})
        home_id = teams.get("home", {}).get("id")

        stats_data = _get("fixtures/statistics", {"fixture": fix_id})
        stats_raw = stats_data.get("response", [])

        for team_stats in stats_raw:
            tid = team_stats.get("team", {}).get("id")
            stats = {s.get("type", ""): s.get("value", 0)
                     for s in team_stats.get("statistics", [])}

            corners = _safe_int(stats.get("Corner Kicks", 0))
            cards_y = _safe_int(stats.get("Yellow Cards", 0))
            cards_r = _safe_int(stats.get("Red Cards", 0))
            shots = _safe_int(stats.get("Total Shots", 0))
            shots_on = _safe_int(stats.get("Shots on Goal", 0))

            if tid == team_id:
                total_corners_favor += corners
                total_cards += cards_y + cards_r
                total_shots += shots
                total_shots_on += shots_on
            else:
                total_corners_contra += corners

        if stats_raw:
            partidos_con_stats += 1

    n = max(partidos_con_stats, 1)
    resultado = {
        "partidos": partidos_con_stats,
        "corners_favor_avg": round(total_corners_favor / n, 1),
        "corners_contra_avg": round(total_corners_contra / n, 1),
        "corners_total_avg": round((total_corners_favor + total_corners_contra) / n, 1),
        "tarjetas_avg": round(total_cards / n, 1),
        "disparos_avg": round(total_shots / n, 1),
        "disparos_arco_avg": round(total_shots_on / n, 1),
    }

    _guardar_cache(cache_name, resultado)
    db.save_team_stats(team_id, 0, limit, resultado)
    return resultado


def _safe_int(val) -> int:
    if val is None:
        return 0
    try:
        return int(val)
    except (ValueError, TypeError):
        return 0


# ═══════════════════════════════════════════
# 13. REPORTE COMPLETO — Para análisis Poisson
# ═══════════════════════════════════════════

def generar_reporte_completo(fixture_id: int) -> str:
    """Reporte MEGA con todos los datos para el motor Poisson"""
    print(f"[AF] 🧠 Generando reporte COMPLETO del fixture {fixture_id}...")

    detalle = obtener_detalle_fixture(fixture_id)
    if not detalle:
        return "❌ No se pudo obtener información del partido"

    es_vivo = detalle.get("state_id") in (2, 3, 4, 6)
    reporte = []

    if es_vivo:
        minuto = detalle.get("minuto", "?")
        reporte.append("🔴🔴🔴 PARTIDO EN VIVO 🔴🔴🔴")
        reporte.append(f"⏱️ MINUTO ACTUAL: {minuto}'")
        reporte.append("")

    reporte.append(f"PARTIDO: {detalle['home_name']} vs {detalle['away_name']}")
    reporte.append(f"LIGA: {detalle['liga_pais']} {detalle['liga_nombre']}")
    if detalle['score_home'] is not None:
        minuto_txt = f" | MINUTO {detalle.get('minuto', '?')}'" if detalle.get('minuto') else ""
        reporte.append(f"MARCADOR: {detalle['home_name']} {detalle['score_home']} - "
                       f"{detalle['score_away']} {detalle['away_name']} | {detalle['estado']}{minuto_txt}")
    else:
        reporte.append(f"HORA: {detalle['hora']} | {detalle['estado']}")
    if detalle['venue']:
        reporte.append(f"ESTADIO: {detalle['venue']}")
    if detalle.get('referee'):
        reporte.append(f"ÁRBITRO: {detalle['referee']}")

    # FotMob: insights/contexto opcional sin tocar el cálculo base
    fecha_fotmob = ""
    if detalle.get("starting_at"):
        fecha_fotmob = str(detalle["starting_at"])[:10]
    elif detalle.get("fecha"):
        fecha_fotmob = str(detalle["fecha"])[:10]
    fotmob_ctx = obtener_contexto_fotmob(
        detalle["home_name"],
        detalle["away_name"],
        fecha_fotmob,
    )
    if fotmob_ctx.get("insights"):
        reporte.append("\n▬▬▬ FOTMOB INSIGHTS ▬▬▬")
        for txt in fotmob_ctx["insights"][:4]:
            reporte.append(f"💡 {txt}")
    if fotmob_ctx.get("about"):
        reporte.append("\n▬▬▬ FOTMOB CONTEXTO ▬▬▬")
        reporte.append(f"🧭 {fotmob_ctx['about']}")
    if fotmob_ctx.get("h2h"):
        reporte.append(f"📚 {fotmob_ctx['h2h']}")
    if fotmob_ctx.get("h2h_recent"):
        reporte.append(f"🧩 Últimos cruces: {' | '.join(fotmob_ctx['h2h_recent'][:2])}")
    if fotmob_ctx.get("top_scorers"):
        reporte.append(f"🎯 Referencias arriba: {', '.join(fotmob_ctx['top_scorers'][:2])}")
    team_form_ctx = fotmob_ctx.get("team_form", {}) or {}
    if team_form_ctx.get(detalle["home_name"]):
        reporte.append(
            f"📈 {detalle['home_name']} forma: "
            f"{' | '.join(team_form_ctx[detalle['home_name']][:3])}"
        )
    if team_form_ctx.get(detalle["away_name"]):
        reporte.append(
            f"📉 {detalle['away_name']} forma: "
            f"{' | '.join(team_form_ctx[detalle['away_name']][:3])}"
        )
    if fotmob_ctx.get("unavailable"):
        reporte.append(f"🚑 FotMob bajas: {', '.join(fotmob_ctx['unavailable'][:8])}")
    if fotmob_ctx.get("player_names"):
        reporte.append("\n▬▬▬ FOTMOB JUGADORES VIGENTES ▬▬▬")
        reporte.append(", ".join(fotmob_ctx["player_names"][:12]))

    # Alineaciones
    alin_home = detalle.get("alineacion_home", {})
    alin_away = detalle.get("alineacion_away", {})
    has_xi_home = len(alin_home.get("startXI", [])) > 0
    has_xi_away = len(alin_away.get("startXI", [])) > 0
    alineaciones_confirmadas = has_xi_home or has_xi_away

    reporte.append("\n▬▬▬ ALINEACIONES ▬▬▬")
    if alineaciones_confirmadas:
        reporte.append("✅ ALINEACIONES CONFIRMADAS")
    else:
        reporte.append("⚠️ ALINEACIONES NO CONFIRMADAS")
        predicted_xi = fotmob_ctx.get("predicted_xi", {}) or {}
        if predicted_xi.get(detalle["home_name"]):
            reporte.append(
                f"{detalle['home_name']} (probable XI FotMob): "
                f"{', '.join(predicted_xi[detalle['home_name']][:11])}"
            )
        if predicted_xi.get(detalle["away_name"]):
            reporte.append(
                f"{detalle['away_name']} (probable XI FotMob): "
                f"{', '.join(predicted_xi[detalle['away_name']][:11])}"
            )
        unavailable_by_team = fotmob_ctx.get("unavailable_by_team", {}) or {}
        if unavailable_by_team.get(detalle["home_name"]):
            reporte.append(
                f"{detalle['home_name']} bajas FotMob: "
                f"{', '.join(unavailable_by_team[detalle['home_name']][:6])}"
            )
        if unavailable_by_team.get(detalle["away_name"]):
            reporte.append(
                f"{detalle['away_name']} bajas FotMob: "
                f"{', '.join(unavailable_by_team[detalle['away_name']][:6])}"
            )

    for side, alin, name in [("home", alin_home, detalle["home_name"]),
                              ("away", alin_away, detalle["away_name"])]:
        if alin and alin.get("startXI"):
            formation = alin.get("formation", "?")
            start_xi = alin.get("startXI", [])
            nombres = [s.get("player", {}).get("name", "?") for s in start_xi]
            reporte.append(f"{name} ({formation}): {', '.join(nombres[:11])}")

    # Lesionados
    sidelined = obtener_sidelined(fixture_id)
    sid_txt = sidelined_a_texto(sidelined)
    if sid_txt:
        reporte.append(sid_txt)

    # Eventos en vivo
    if detalle.get("eventos"):
        reporte.append(eventos_a_texto(
            detalle["eventos"], detalle["home_id"], detalle["away_id"],
            detalle["home_name"], detalle["away_name"]))

    # Stats del partido
    if detalle.get("estadisticas", {}).get("home"):
        reporte.append("📊 STATS DEL PARTIDO ACTUAL:")
        stats_h = detalle["estadisticas"]["home"]
        stats_a = detalle["estadisticas"]["away"]
        xg_h = stats_h.get("expected_goals") or stats_h.get("Expected Goals")
        xg_a = stats_a.get("expected_goals") or stats_a.get("Expected Goals")
        if xg_h is not None and xg_a is not None:
            reporte.append(f"  xG: {detalle['home_name']} {xg_h} - {xg_a} {detalle['away_name']}")
        for key in stats_h:
            if key in stats_a:
                reporte.append(f"  {detalle['home_name']} {stats_h[key]} - "
                                f"{key} - {stats_a.get(key, '?')} {detalle['away_name']}")

    # Forma reciente
    reporte.append("\n▬▬▬ FORMA RECIENTE ▬▬▬")
    forma_home = obtener_forma_equipo(detalle["home_id"], 5)
    forma_away = obtener_forma_equipo(detalle["away_id"], 5)
    reporte.append(forma_a_texto(forma_home, detalle["home_name"]))
    reporte.append(forma_a_texto(forma_away, detalle["away_name"]))

    # H2H
    reporte.append("▬▬▬ HEAD TO HEAD ▬▬▬")
    h2h = obtener_h2h(detalle["home_id"], detalle["away_id"], 10)
    reporte.append(h2h_a_texto(h2h, detalle["home_name"], detalle["away_name"]))

    # Standings
    liga_id = detalle.get("league_id")
    season = detalle.get("season_id")
    liga_stats = COPA_A_LIGA.get(liga_id, liga_id)
    season_stats = TODAS_LIGAS.get(liga_stats, {}).get("season", season)
    if liga_id and season:
        reporte.append("\n▬▬▬ TABLA ▬▬▬")
        standings = obtener_standings(season_stats, liga_stats)
        if not standings and liga_stats != liga_id:
            season_orig = TODAS_LIGAS.get(liga_id, {}).get("season", season)
            standings = obtener_standings(season_orig, liga_id)
        reporte.append(standings_a_texto(standings, detalle["home_name"], detalle["away_name"]))

    # Stats temporada
    if liga_id and season:
        reporte.append("▬▬▬ STATS TEMPORADA ▬▬▬")
        stats_home = obtener_stats_equipo_season(detalle["home_id"], season_stats, liga_stats)
        stats_away = obtener_stats_equipo_season(detalle["away_id"], season_stats, liga_stats)
        if not stats_home and not stats_away and liga_stats != liga_id:
            season_orig = TODAS_LIGAS.get(liga_id, {}).get("season", season)
            stats_home = obtener_stats_equipo_season(detalle["home_id"], season_orig, liga_id)
            stats_away = obtener_stats_equipo_season(detalle["away_id"], season_orig, liga_id)
        txt_h = stats_equipo_a_texto(stats_home, detalle["home_name"])
        txt_a = stats_equipo_a_texto(stats_away, detalle["away_name"])
        if txt_h:
            reporte.append(txt_h)
        if txt_a:
            reporte.append(txt_a)

    # Promedios corners/tarjetas
    reporte.append("▬▬▬ PROMEDIOS CORNERS/TARJETAS ▬▬▬")
    prom_home = calcular_promedios_equipo(detalle["home_id"], 10)
    prom_away = calcular_promedios_equipo(detalle["away_id"], 10)
    if prom_home.get("partidos", 0) > 0:
        reporte.append(f"📐 {detalle['home_name']} (últimos {prom_home['partidos']}p):")
        reporte.append(f"  Corners: {prom_home['corners_favor_avg']} favor / {prom_home['corners_contra_avg']} contra")
        reporte.append(f"  Tarjetas: {prom_home['tarjetas_avg']} por partido")
    if prom_away.get("partidos", 0) > 0:
        reporte.append(f"📐 {detalle['away_name']} (últimos {prom_away['partidos']}p):")
        reporte.append(f"  Corners: {prom_away['corners_favor_avg']} favor / {prom_away['corners_contra_avg']} contra")
        reporte.append(f"  Tarjetas: {prom_away['tarjetas_avg']} por partido")

    # Odds
    reporte.append("\n▬▬▬ CUOTAS ▬▬▬")
    odds_data = obtener_odds(fixture_id, en_vivo=es_vivo)
    reporte.append(odds_a_texto(odds_data))

    # Jugadores clave
    if liga_id and season:
        reporte.append("\n▬▬▬ JUGADORES CLAVE ▬▬▬")
        liga_jugadores = COPA_A_LIGA.get(liga_id, liga_id)
        season_jugadores = TODAS_LIGAS.get(liga_jugadores, {}).get("season", season)

        lineup_home_ids = _extraer_lineup_ids(detalle.get("alineacion_home", {}))
        lineup_away_ids = _extraer_lineup_ids(detalle.get("alineacion_away", {}))

        jugadores_home = obtener_jugadores_equipo(detalle["home_id"], season_jugadores, liga_jugadores)
        jugadores_away = obtener_jugadores_equipo(detalle["away_id"], season_jugadores, liga_jugadores)

        if not jugadores_home and not jugadores_away and liga_jugadores != liga_id:
            season_orig = TODAS_LIGAS.get(liga_id, {}).get("season", season)
            jugadores_home = obtener_jugadores_equipo(detalle["home_id"], season_orig, liga_id)
            jugadores_away = obtener_jugadores_equipo(detalle["away_id"], season_orig, liga_id)

        txt_jh = jugadores_clave_a_texto(jugadores_home, detalle["home_name"],
                                          lineup_home_ids if lineup_home_ids else None)
        txt_ja = jugadores_clave_a_texto(jugadores_away, detalle["away_name"],
                                          lineup_away_ids if lineup_away_ids else None)
        if txt_jh:
            reporte.append(txt_jh)
        if txt_ja:
            reporte.append(txt_ja)
        if not txt_jh and not txt_ja:
            reporte.append("Sin datos de jugadores disponibles")

    # Predictions
    reporte.append("▬▬▬ IA PREDICCIONES ▬▬▬")
    preds = obtener_predictions(fixture_id)
    pred_txt = predictions_a_texto(preds)
    if pred_txt:
        reporte.append(pred_txt)

    reporte_final = "\n".join(reporte)
    print(f"[AF] ✅ Reporte COMPLETO: {len(reporte_final)} chars")
    return reporte_final
