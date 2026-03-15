"""
contexto_noticias_v1_1.py

Mejoras sobre v1:
- Desambiguación de equipos ambiguos (ej. Inter)
- Coincidencia más estricta:
    * ideal: ambos equipos
    * aceptable: un equipo + torneo correcto + señal fuerte
- Más aliases sudamericanos
- Menos peso a noticias genéricas de preview/champions que no correspondan
- Sigue sin decidir apuestas; solo devuelve alertas/contexto

Instalar:
    pip install feedparser

Uso:
    python contexto_noticias_v1_1.py
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import feedparser

RSS_SOURCES = [
    {"name": "ESPN FC", "url": "https://www.espn.com/espn/rss/soccer/news"},
    {"name": "CBS Sports Soccer", "url": "https://www.cbssports.com/rss/headlines/soccer/"},
]

HARD_SIGNALS = {
    "lesion_baja": [
        "injury", "injured", "out injured", "ruled out", "misses out",
        "lesión", "lesionado", "baja", "se pierde", "no estará", "queda fuera",
    ],
    "suspension": [
        "suspended", "suspension", "ban", "banned",
        "suspendido", "suspensión",
    ],
    "convocados_once": [
        "squad", "call-up", "call up", "lineup", "starting xi", "predicted lineup",
        "convocados", "convocado", "alineación", "once", "titulares",
    ],
    "rotacion": [
        "rotation", "rotated", "rested", "backup", "resting players",
        "rotación", "descanso", "suplentes", "alterno", "mixto",
    ],
    "tecnico": [
        "coach", "manager", "sacked", "fired", "appointed",
        "técnico", "entrenador", "despedido", "nuevo técnico",
    ],
}

AMBIENCE_SIGNALS = {
    "presion_alta": [
        "must win", "under pressure", "decisive", "do or die",
        "obligado a ganar", "presión", "partido decisivo", "todo o nada",
    ],
    "ambiente_caliente": [
        "derby", "rivalry", "heated", "hostile", "tension",
        "clásico", "rivalidad", "ambiente caliente", "hostil", "tensión",
    ],
    "desgaste_viaje": [
        "travel", "fatigue", "fixture congestion", "busy schedule",
        "viaje", "desgaste", "cansancio", "acumulación de partidos",
    ],
    "clima_cancha": [
        "rain", "storm", "weather", "pitch", "bad pitch",
        "lluvia", "tormenta", "clima", "cancha", "campo pesado",
    ],
    "animo_equipo": [
        "crisis", "poor form", "winning streak", "confidence", "morale", "bad run", "good run",
        "crisis", "mal momento", "racha", "confianza", "ánimo", "moral",
    ],
}

TORNEO_ALIASES = {
    "premier league": ["premier league", "epl", "english premier league"],
    "laliga": ["laliga", "la liga", "spanish league"],
    "serie a": ["serie a", "italian serie a"],
    "bundesliga": ["bundesliga"],
    "ligue 1": ["ligue 1"],
    "liga argentina": ["liga argentina", "argentine league", "argentina", "superclasico", "superclásico"],
    "brasileirao": ["brasileirao", "brasileirão", "brazilian league", "serie a brasil"],
    "sudamericana": ["sudamericana", "conmebol sudamericana", "copa sudamericana"],
    "libertadores": ["libertadores", "conmebol libertadores", "copa libertadores"],
    "champions league": ["champions league", "uefa champions league", "ucl"],
}

TEAM_ALIASES = {
    "millonarios": ["millonarios", "millonarios fc", "millos", "embajador", "embajadores"],
    "nacional": ["atletico nacional", "atlético nacional", "nacional medellin", "nacional de medellin", "verdolaga"],
    "junior": ["junior", "junior de barranquilla", "tiburón", "tiburon"],
    "america": ["america de cali", "américa de cali", "america cali", "escarlata"],
    "medellin": ["independiente medellin", "independiente medellín", "dim", "medellin", "medellín"],
    "tolima": ["deportes tolima", "tolima", "pijao"],
    "santa fe": ["santa fe", "independiente santa fe", "cardenal"],
    "river plate": ["river plate", "river"],
    "boca juniors": ["boca juniors", "boca"],
    "flamengo": ["flamengo"],
    "palmeiras": ["palmeiras"],
    "liverpool": ["liverpool"],
    "arsenal": ["arsenal"],
    "manchester city": ["manchester city", "man city", "city"],
    "chelsea": ["chelsea"],
    "real madrid": ["real madrid", "madrid"],
    "barcelona": ["barcelona", "fc barcelona", "barca", "barça"],
    "atletico madrid": ["atletico madrid", "atlético madrid", "atleti"],
    "sevilla": ["sevilla"],
    "inter": ["inter milan", "internazionale", "inter de milan", "inter de milán"],
    "juventus": ["juventus", "juve"],
    "milan": ["ac milan", "milan"],
    "napoli": ["napoli"],
    "bayern munich": ["bayern munich", "bayern", "bayern münchen"],
    "borussia dortmund": ["borussia dortmund", "dortmund", "bvb"],
    "psg": ["psg", "paris saint-germain", "paris saint germain"],
    "marseille": ["marseille", "olympique de marseille"],
}

BLOCK_PATTERNS = [
    "inter miami",
    "preview:",
    "footy fix:",
]

GENERIC_WORDS = {
    "inter": ["inter miami"],
    "city": ["manchester city"],
    "madrid": ["real madrid", "atletico madrid", "atlético madrid"],
    "nacional": ["atletico nacional", "atlético nacional", "nacional medellin", "nacional de medellin"],
}

@dataclass
class NewsItem:
    source: str
    title: str
    summary: str
    link: str
    published: Optional[str]
    matched_teams: List[str]
    matched_torneo: bool
    hard_flags: List[str]
    ambience_flags: List[str]
    score: float
    strict_ok: bool


@dataclass
class ContextResult:
    local: str
    visitante: str
    torneo: str
    fetched_at: str
    relevant_items: int
    nivel_alerta: str
    hard_flags: Dict[str, int]
    ambience_flags: Dict[str, int]
    cambio_serio_contexto: bool
    resumen: List[str]
    items: List[Dict]


def norm(text: str) -> str:
    text = (text or "").lower().strip()
    text = text.replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u").replace("ü", "u")
    return text


def expand_team_aliases(name: str) -> List[str]:
    n = norm(name)
    return TEAM_ALIASES.get(n, [n])


def expand_torneo_aliases(name: str) -> List[str]:
    n = norm(name)
    return TORNEO_ALIASES.get(n, [n]) if n else []


def detect_flags(text: str) -> Tuple[List[str], List[str]]:
    t = norm(text)
    hard, amb = [], []
    for key, words in HARD_SIGNALS.items():
        if any(w in t for w in words):
            hard.append(key)
    for key, words in AMBIENCE_SIGNALS.items():
        if any(w in t for w in words):
            amb.append(key)
    return hard, amb


def score_flags(hard_flags: List[str], ambience_flags: List[str]) -> float:
    return len(hard_flags) * 2.0 + len(ambience_flags) * 1.0


def contains_alias(text: str, aliases: List[str]) -> bool:
    t = f" {norm(text)} "
    for a in aliases:
        a2 = f" {norm(a)} "
        if a2 in t:
            return True
    return False


def blocked_text(text: str) -> bool:
    t = norm(text)
    return any(p in t for p in BLOCK_PATTERNS)


def strict_team_match(text: str, team_name: str, aliases: List[str]) -> bool:
    t = norm(text)

    # bloqueos por ambigüedad
    if team_name == "inter" and "inter miami" in t:
        return False

    # alias completos
    if contains_alias(t, aliases):
        return True

    # palabra base muy ambigua: solo permitir si también aparece una forma reforzada
    base = norm(team_name)
    if base in GENERIC_WORDS:
        return contains_alias(t, GENERIC_WORDS[base])

    return False


def analyze_item(local: str, visitante: str, torneo: str, source_name: str, title: str, summary: str, link: str, published: Optional[str]) -> Optional[NewsItem]:
    text = f"{title} {summary}"
    t = norm(text)

    if blocked_text(t):
        return None

    local_aliases = expand_team_aliases(local)
    visitante_aliases = expand_team_aliases(visitante)
    torneo_aliases = expand_torneo_aliases(torneo)

    hard_flags, ambience_flags = detect_flags(t)

    matched_teams = []
    local_hit = strict_team_match(t, norm(local), local_aliases)
    visitante_hit = strict_team_match(t, norm(visitante), visitante_aliases)

    if local_hit:
        matched_teams.append(local)
    if visitante_hit:
        matched_teams.append(visitante)

    matched_torneo = any(a in t for a in torneo_aliases) if torneo_aliases else False

    if not matched_teams and not matched_torneo:
        return None
    if not hard_flags and not ambience_flags:
        return None

    # Regla estricta
    # OK si:
    # - menciona ambos equipos
    # - o un equipo + torneo correcto + señal hard
    # - o un equipo + 2 señales o más
    strict_ok = False
    if len(matched_teams) == 2:
        strict_ok = True
    elif len(matched_teams) == 1 and matched_torneo and len(hard_flags) >= 1:
        strict_ok = True
    elif len(matched_teams) == 1 and (len(hard_flags) + len(ambience_flags)) >= 2:
        strict_ok = True

    if not strict_ok:
        return None

    score = score_flags(hard_flags, ambience_flags)
    if len(matched_teams) == 2:
        score += 3.0
    elif len(matched_teams) == 1:
        score += 1.0
    if matched_torneo:
        score += 1.0

    return NewsItem(
        source=source_name,
        title=title,
        summary=summary,
        link=link,
        published=published,
        matched_teams=matched_teams,
        matched_torneo=matched_torneo,
        hard_flags=hard_flags,
        ambience_flags=ambience_flags,
        score=round(score, 2),
        strict_ok=strict_ok,
    )


def analizar_contexto_partido(local: str, visitante: str, torneo: str = "") -> ContextResult:
    items: List[NewsItem] = []

    for source in RSS_SOURCES:
        feed = feedparser.parse(source["url"])
        for entry in feed.entries:
            title = getattr(entry, "title", "") or ""
            summary = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
            link = getattr(entry, "link", "") or ""
            published = getattr(entry, "published", None)

            item = analyze_item(local, visitante, torneo, source["name"], title, summary, link, published)
            if item:
                items.append(item)

    items.sort(key=lambda x: x.score, reverse=True)

    hard_counts: Dict[str, int] = {}
    ambience_counts: Dict[str, int] = {}

    for item in items:
        for f in item.hard_flags:
            hard_counts[f] = hard_counts.get(f, 0) + 1
        for f in item.ambience_flags:
            ambience_counts[f] = ambience_counts.get(f, 0) + 1

    cambio_serio = any(hard_counts.get(k, 0) > 0 for k in ["lesion_baja", "suspension", "rotacion", "tecnico"])
    total_score = sum(i.score for i in items[:5])

    if cambio_serio and total_score >= 6:
        nivel_alerta = "alto"
    elif total_score >= 4:
        nivel_alerta = "medio"
    elif total_score > 0:
        nivel_alerta = "bajo"
    else:
        nivel_alerta = "sin_alerta"

    resumen = []
    if hard_counts.get("lesion_baja", 0):
        resumen.append("Hay señales de lesion o baja relevante.")
    if hard_counts.get("suspension", 0):
        resumen.append("Hay señales de suspension o sancion.")
    if hard_counts.get("convocados_once", 0):
        resumen.append("Hay señales sobre convocados o alineacion.")
    if hard_counts.get("rotacion", 0):
        resumen.append("Hay señales de rotacion o descanso.")
    if ambience_counts.get("presion_alta", 0):
        resumen.append("Se detecta presion alta o partido decisivo.")
    if ambience_counts.get("ambiente_caliente", 0):
        resumen.append("Se detecta ambiente caliente o rivalidad.")
    if ambience_counts.get("desgaste_viaje", 0):
        resumen.append("Se detecta desgaste o viaje.")
    if ambience_counts.get("clima_cancha", 0):
        resumen.append("Se detecta factor clima/cancha.")
    if ambience_counts.get("animo_equipo", 0):
        resumen.append("Se detecta señal de animo, crisis o racha.")
    if not resumen:
        resumen.append("No aparecieron señales claras de contexto fuerte.")

    return ContextResult(
        local=local,
        visitante=visitante,
        torneo=torneo,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        relevant_items=len(items),
        nivel_alerta=nivel_alerta,
        hard_flags=hard_counts,
        ambience_flags=ambience_counts,
        cambio_serio_contexto=cambio_serio,
        resumen=resumen[:6],
        items=[asdict(i) for i in items[:10]],
    )


def ajustar_confianza_por_contexto(confianza_base: float, contexto: ContextResult) -> float:
    conf = float(confianza_base)
    if contexto.cambio_serio_contexto:
        conf -= 0.08
    if contexto.ambience_flags.get("presion_alta", 0):
        conf -= 0.03
    if contexto.ambience_flags.get("ambiente_caliente", 0):
        conf -= 0.02
    if contexto.ambience_flags.get("desgaste_viaje", 0):
        conf -= 0.03
    if contexto.ambience_flags.get("animo_equipo", 0):
        conf += 0.01
    return round(max(0.05, min(0.95, conf)), 3)


if __name__ == "__main__":
    casos = [
        ("Liverpool", "Arsenal", "Premier League"),
        ("Inter", "Juventus", "Serie A"),
        ("River Plate", "Boca Juniors", "Liga Argentina"),
        ("Flamengo", "Palmeiras", "Brasileirao"),
        ("Millonarios", "Nacional", "Sudamericana"),
    ]
    print("=" * 80)
    print("CONTEXTO NOTICIAS v1.1")
    print("=" * 80)
    for local, visitante, torneo in casos:
        data = analizar_contexto_partido(local, visitante, torneo)
        print(f"\n{local} vs {visitante} | {torneo}")
        print(f"nivel_alerta={data.nivel_alerta} | cambio_serio={data.cambio_serio_contexto} | items={data.relevant_items}")
        for r in data.resumen[:3]:
            print(f"- {r}")
        if data.items:
            top = data.items[0]
            print(f"top: [{top['source']}] {top['title']}")
        else:
            print("top: sin coincidencias")
