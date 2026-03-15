"""
contexto_noticias_v1.py

- Lee RSS simples
- Detecta señales de contexto:
    lesión, baja, suspensión, convocados, rotación
    ambiente general: presión, clásico, desgaste, clima, ánimo
- NO decide apuestas solo; solo ajusta confianza

Instalar:
    pip install feedparser

Uso:
    python contexto_noticias_v1.py
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

import feedparser

RSS_SOURCES = [
    {"name": "ESPN FC", "url": "https://www.espn.com/espn/rss/soccer/news"},
    {"name": "CBS Sports Soccer", "url": "https://www.cbssports.com/rss/headlines/soccer/"},
]

HARD_SIGNALS = {
    "lesion_baja": [
        "injury", "injured", "out injured", "ruled out",
        "lesión", "lesionado", "baja", "se pierde", "no estará", "queda fuera",
    ],
    "suspension": [
        "suspended", "suspension", "ban",
        "suspendido", "suspensión",
    ],
    "convocados_once": [
        "squad", "call-up", "lineup", "starting xi",
        "convocados", "convocado", "alineación", "once", "titulares",
    ],
    "rotacion": [
        "rotation", "rotated", "rested", "backup",
        "rotación", "descanso", "suplentes", "alterno",
    ],
    "tecnico": [
        "coach", "manager", "sacked", "appointed",
        "técnico", "entrenador", "despedido", "nuevo técnico",
    ],
}

AMBIENCE_SIGNALS = {
    "presion_alta": [
        "must win", "under pressure", "decisive",
        "obligado a ganar", "presión", "partido decisivo", "todo o nada",
    ],
    "ambiente_caliente": [
        "derby", "rivalry", "heated", "hostile",
        "clásico", "rivalidad", "ambiente caliente", "hostil", "tensión",
    ],
    "desgaste_viaje": [
        "travel", "fatigue", "fixture congestion",
        "viaje", "desgaste", "cansancio", "acumulación de partidos",
    ],
    "clima_cancha": [
        "rain", "storm", "weather", "pitch",
        "lluvia", "tormenta", "clima", "cancha", "campo pesado",
    ],
    "animo_equipo": [
        "crisis", "poor form", "winning streak", "confidence", "morale",
        "crisis", "mal momento", "racha", "confianza", "ánimo", "moral",
    ],
}

TEAM_ALIASES = {
    "millonarios": ["millonarios", "millonarios fc"],
    "nacional": ["nacional", "atletico nacional", "atlético nacional"],
    "junior": ["junior", "junior de barranquilla"],
    "america": ["america de cali", "américa de cali", "america"],
    "medellin": ["independiente medellin", "independiente medellín", "dim", "medellin"],
    "tolima": ["deportes tolima", "tolima"],
    "santa fe": ["santa fe", "independiente santa fe"],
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
    return (text or "").strip().lower()


def expand_team_aliases(name: str) -> List[str]:
    n = norm(name)
    return TEAM_ALIASES.get(n, [n])


def detect_flags(text: str):
    t = norm(text)
    hard = []
    amb = []

    for key, words in HARD_SIGNALS.items():
        if any(w in t for w in words):
            hard.append(key)

    for key, words in AMBIENCE_SIGNALS.items():
        if any(w in t for w in words):
            amb.append(key)

    return hard, amb


def score_flags(hard_flags: List[str], ambience_flags: List[str]) -> float:
    return len(hard_flags) * 2.0 + len(ambience_flags) * 1.0


def analizar_contexto_partido(local: str, visitante: str, torneo: str = "") -> ContextResult:
    local_aliases = expand_team_aliases(local)
    visitante_aliases = expand_team_aliases(visitante)
    torneo_n = norm(torneo)

    items: List[NewsItem] = []

    for source in RSS_SOURCES:
        feed = feedparser.parse(source["url"])
        for entry in feed.entries:
            title = getattr(entry, "title", "") or ""
            summary = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
            link = getattr(entry, "link", "") or ""
            published = getattr(entry, "published", None)

            text = f"{title} {summary}".lower()
            hard_flags, ambience_flags = detect_flags(text)

            matched_teams = []
            if any(alias in text for alias in local_aliases):
                matched_teams.append(local)
            if any(alias in text for alias in visitante_aliases):
                matched_teams.append(visitante)

            matched_torneo = torneo_n in text if torneo_n else False

            if not matched_teams and not matched_torneo:
                continue
            if not hard_flags and not ambience_flags:
                continue

            score = score_flags(hard_flags, ambience_flags)
            if len(matched_teams) == 2:
                score += 2.0
            elif len(matched_teams) == 1:
                score += 1.0
            if matched_torneo:
                score += 0.5

            items.append(
                NewsItem(
                    source=source["name"],
                    title=title,
                    summary=summary,
                    link=link,
                    published=published,
                    matched_teams=matched_teams,
                    matched_torneo=matched_torneo,
                    hard_flags=hard_flags,
                    ambience_flags=ambience_flags,
                    score=round(score, 2),
                )
            )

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
        resumen.append("Hay señales de lesión o baja relevante.")
    if hard_counts.get("suspension", 0):
        resumen.append("Hay señales de suspensión o sanción.")
    if hard_counts.get("convocados_once", 0):
        resumen.append("Hay señales sobre convocados o alineación.")
    if hard_counts.get("rotacion", 0):
        resumen.append("Hay señales de rotación o descanso.")
    if ambience_counts.get("presion_alta", 0):
        resumen.append("Se detecta presión alta o partido decisivo.")
    if ambience_counts.get("ambiente_caliente", 0):
        resumen.append("Se detecta ambiente caliente o rivalidad.")
    if ambience_counts.get("desgaste_viaje", 0):
        resumen.append("Se detecta desgaste o viaje.")
    if ambience_counts.get("clima_cancha", 0):
        resumen.append("Se detecta factor clima/cancha.")
    if ambience_counts.get("animo_equipo", 0):
        resumen.append("Se detecta señal de ánimo, crisis o racha.")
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

    conf = max(0.05, min(0.95, conf))
    return round(conf, 3)


if __name__ == "__main__":
    data = analizar_contexto_partido("Millonarios", "Nacional", torneo="Sudamericana")

    print("=" * 70)
    print("CONTEXTO NOTICIAS v1")
    print("=" * 70)
    print(f"Partido: {data.local} vs {data.visitante}")
    print(f"Torneo: {data.torneo}")
    print(f"Nivel alerta: {data.nivel_alerta}")
    print(f"Cambio serio contexto: {data.cambio_serio_contexto}")
    print(f"Items relevantes: {data.relevant_items}")

    print("\nResumen:")
    for r in data.resumen:
        print(f"- {r}")

    print("\nHard flags:")
    for k, v in data.hard_flags.items():
        print(f"- {k}: {v}")

    print("\nAmbience flags:")
    for k, v in data.ambience_flags.items():
        print(f"- {k}: {v}")

    print("\nTop noticias:")
    for i, item in enumerate(data.items[:5], 1):
        print(f"{i}. [{item['source']}] {item['title']}")
        print(f"   score={item['score']} | equipos={item['matched_teams']} | torneo={item['matched_torneo']}")
        print(f"   hard={item['hard_flags']} | amb={item['ambience_flags']}")
        print(f"   {item['link']}")
