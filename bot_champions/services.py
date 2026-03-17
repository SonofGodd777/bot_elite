from __future__ import annotations

import sys
from datetime import date, timedelta
from typing import Dict, List, Optional

from bot_champions.settings import CHAMPIONS_LEAGUE_ID, DEFAULT_MODE, SCRIPTS_DIR


if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sportmonks  # type: ignore  # noqa: E402
from ai_engine import analizar_partido  # type: ignore  # noqa: E402


def obtener_partidos_champions(dia: str) -> List[Dict]:
    if hasattr(sportmonks, "_obtener_partidos_local"):
        delta = 1 if dia == "manana" else 0
        fecha = (date.today() + timedelta(days=delta)).isoformat()
        partidos = sportmonks._obtener_partidos_local(fecha)
    elif dia == "manana":
        partidos = sportmonks.obtener_partidos_manana()
    else:
        partidos = sportmonks.obtener_partidos_hoy()

    filtrados = [
        p for p in partidos
        if int(p.get("league_id") or 0) == CHAMPIONS_LEAGUE_ID
    ]

    filtrados.sort(key=lambda p: (p.get("hora", "99:99"), p.get("home_name", "")))
    return filtrados


def buscar_partido(partidos: List[Dict], fixture_id: int) -> Optional[Dict]:
    for partido in partidos:
        if int(partido.get("fixture_id") or 0) == int(fixture_id):
            return partido
    return None


def generar_analisis_champions(partido: Dict, modo: str = DEFAULT_MODE) -> Dict[str, str]:
    fixture_id = int(partido.get("fixture_id") or 0)
    if fixture_id <= 0:
        return {
            "ok": "0",
            "texto": "❌ Fixture inválido para este partido.",
            "reporte": "",
        }

    reporte = sportmonks.generar_reporte_completo(fixture_id)
    if not reporte or reporte.startswith("❌"):
        return {
            "ok": "0",
            "texto": reporte or "❌ No se pudo generar el reporte del partido.",
            "reporte": reporte or "",
        }

    texto = analizar_partido(reporte, modo=modo)
    return {
        "ok": "1",
        "texto": texto,
        "reporte": reporte,
    }
