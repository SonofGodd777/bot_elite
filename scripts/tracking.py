"""
📊 TRACKING v1.0 — Sistema de calibración científica
Parsea respuestas de Claude, guarda recomendaciones, verifica resultados.
"""
import re
import time
import requests
from datetime import datetime
from config import APIFOOTBALL_KEY, APIFOOTBALL_BASE
import database as db

_session = requests.Session()
_session.headers.update({"x-apisports-key": APIFOOTBALL_KEY})


# ═══════════════════════════════════════════
# PARSEAR RESPUESTA DE CLAUDE → Extraer recomendaciones
# ═══════════════════════════════════════════

def extraer_recomendaciones(texto_claude: str, fixture_id: int,
                            home: str, away: str, liga: str,
                            fecha: str, es_vivo: bool = False,
                            usuario: str = "") -> int:
    """
    Parsea la respuesta de Claude y extrae las recomendaciones.
    Guarda cada una en bet_tracking.
    Retorna cantidad de recomendaciones guardadas.
    """
    guardadas = 0

    # Buscar patrones de probabilidad: "Probabilidad: X% vs Casa: Y%"
    # o "📊 X% real vs Y% casa"
    patron_prob = r'(\d+(?:\.\d+)?)%\s*(?:real\s*)?vs\s*(?:(?:la\s+)?casa:?\s*)?(\d+(?:\.\d+)?)%'
    patron_cuota = r'@(\d+\.?\d*)'

    lineas = texto_claude.split('\n')

    mercado_actual = ""
    cuota_actual = 0
    prob_actual = 0
    tipo_actual = ""

    for i, linea in enumerate(lineas):
        linea_clean = linea.strip()

        # Detectar mercado en la línea o línea anterior
        # Clasificar tipo de mercado
        tipo = clasificar_mercado(linea_clean)

        # Buscar cuota
        cuota_match = re.search(patron_cuota, linea_clean)
        cuota = float(cuota_match.group(1)) if cuota_match else 0

        # Buscar probabilidad
        prob_match = re.search(patron_prob, linea_clean)
        prob = float(prob_match.group(1)) if prob_match else 0

        # Si encontramos probabilidad Y cuota, es una recomendación
        if prob > 0 and cuota > 0 and tipo:
            try:
                db.save_bet_tracking(
                    fixture_id=fixture_id,
                    home=home,
                    away=away,
                    liga=liga,
                    fecha_partido=fecha,
                    mercado=linea_clean[:100],
                    seleccion=tipo,
                    cuota=cuota,
                    prob_bot=prob,
                    tipo_mercado=tipo,
                    es_vivo=es_vivo,
                    usuario=usuario
                )
                guardadas += 1
            except Exception as e:
                print(f"[TRACK] Error guardando: {e}")

        # Si solo hay cuota sin prob, buscar prob en línea siguiente
        elif cuota > 0 and tipo and i + 1 < len(lineas):
            next_line = lineas[i + 1].strip()
            prob_match2 = re.search(patron_prob, next_line)
            if prob_match2:
                prob = float(prob_match2.group(1))
                try:
                    db.save_bet_tracking(
                        fixture_id=fixture_id,
                        home=home,
                        away=away,
                        liga=liga,
                        fecha_partido=fecha,
                        mercado=linea_clean[:100],
                        seleccion=tipo,
                        cuota=cuota,
                        prob_bot=prob,
                        tipo_mercado=tipo,
                        es_vivo=es_vivo,
                        usuario=usuario
                    )
                    guardadas += 1
                except Exception as e:
                    print(f"[TRACK] Error guardando: {e}")

    if guardadas > 0:
        print(f"[TRACK] {guardadas} recomendaciones guardadas para {home} vs {away}")

    return guardadas


def clasificar_mercado(texto: str) -> str:
    """Clasifica una línea de texto en tipo de mercado."""
    t = texto.lower()

    # Jugador
    if any(x in t for x in ['disparo', 'arco', 'gol ', 'anota', 'tarjeta', 'falta']):
        if any(x in t for x in ['disparo', 'arco', 'tiro']):
            return "jugador_disparos"
        elif 'gol' in t or 'anota' in t:
            return "jugador_goles"
        elif 'tarjeta' in t or 'amarilla' in t:
            return "jugador_tarjetas"
        elif 'falta' in t:
            return "jugador_faltas"
        return "jugador_otro"

    # Goles
    if any(x in t for x in ['mas de', 'menos de', 'over', 'under']):
        if 'gol' in t:
            return "over_under_goles"
        if 'corner' in t:
            return "corners"
        if 'tarjeta' in t:
            return "tarjetas"
        return "over_under_otro"

    # BTTS
    if 'ambos' in t and 'anot' in t:
        return "btts"

    # Resultado
    if 'victoria' in t or 'gana' in t or 'empate' in t:
        return "resultado"

    # Doble chance
    if 'doble' in t or 'chance' in t:
        return "doble_chance"

    # Handicap
    if 'handicap' in t:
        return "handicap"

    # Si tiene cuota pero no clasificamos
    if '@' in texto:
        return "otro"

    return ""


# ═══════════════════════════════════════════
# VERIFICAR RESULTADOS VÍA API-FOOTBALL
# ═══════════════════════════════════════════

def verificar_resultados_pendientes() -> dict:
    """
    Consulta API-Football para verificar resultados de apuestas pendientes.
    Retorna resumen de verificaciones.
    """
    pendientes = db.get_pending_verifications()
    if not pendientes:
        return {"verificados": 0, "mensaje": "No hay apuestas pendientes."}

    verificados = 0
    ganadas = 0

    # Agrupar por fixture_id para hacer menos API calls
    fixtures = {}
    for bet in pendientes:
        fid = bet["fixture_id"]
        if fid not in fixtures:
            fixtures[fid] = []
        fixtures[fid].append(bet)

    for fixture_id, bets in fixtures.items():
        # Consultar resultado
        try:
            url = f"{APIFOOTBALL_BASE}/fixtures"
            r = _session.get(url, params={"id": fixture_id}, timeout=15)
            if r.status_code != 200:
                continue

            data = r.json()
            resp = data.get("response", [])
            if not resp:
                continue

            fixture = resp[0]
            status = fixture.get("fixture", {}).get("status", {}).get("short", "")

            # Solo verificar partidos terminados
            if status not in ["FT", "AET", "PEN"]:
                continue

            goals_home = fixture.get("goals", {}).get("home", 0) or 0
            goals_away = fixture.get("goals", {}).get("away", 0) or 0
            total_goles = goals_home + goals_away

            # Verificar cada apuesta de este fixture
            for bet in bets:
                tipo = bet["tipo_mercado"]
                mercado = bet["mercado"].lower()
                gano = evaluar_resultado(tipo, mercado, goals_home, goals_away)

                if gano is not None:
                    db.update_bet_result(
                        bet["id"],
                        f"{goals_home}-{goals_away}",
                        gano,
                        goals_home,
                        goals_away
                    )
                    # ✅ Alimentar sistema de tendencias automáticamente
                    db.actualizar_tendencia(
                        liga=bet.get("liga", "Desconocida"),
                        mercado=bet.get("mercado", ""),
                        gano=gano,
                        tipo=bet.get("tipo_mercado", "")
                    )
                    verificados += 1
                    if gano:
                        ganadas += 1

            time.sleep(0.5)

        except Exception as e:
            print(f"[TRACK] Error verificando fixture {fixture_id}: {e}")

    return {
        "verificados": verificados,
        "ganadas": ganadas,
        "perdidas": verificados - ganadas,
    }


def evaluar_resultado(tipo: str, mercado: str, gh: int, ga: int) -> bool:
    """
    Evalúa si una apuesta ganó o perdió basándose en el resultado.
    Retorna True (ganó), False (perdió), None (no se puede determinar).
    """
    total = gh + ga
    m = mercado.lower()

    # ═══ OVER/UNDER GOLES ═══
    if tipo == "over_under_goles" or any(k in m for k in ["goles", "over", "under", "mas de", "menos de"]):
        if any(k in m for k in ["mas de 4.5", "over 4.5"]):  return total >= 5
        if any(k in m for k in ["menos de 4.5", "under 4.5"]): return total <= 4
        if any(k in m for k in ["mas de 3.5", "over 3.5"]):  return total >= 4
        if any(k in m for k in ["menos de 3.5", "under 3.5"]): return total <= 3
        if any(k in m for k in ["mas de 2.5", "over 2.5"]):  return total >= 3
        if any(k in m for k in ["menos de 2.5", "under 2.5"]): return total <= 2
        if any(k in m for k in ["mas de 1.5", "over 1.5"]):  return total >= 2
        if any(k in m for k in ["menos de 1.5", "under 1.5"]): return total <= 1
        if any(k in m for k in ["mas de 0.5", "over 0.5"]):  return total >= 1

    # ═══ BTTS — AMBOS ANOTAN ═══
    if tipo == "btts" or any(k in m for k in ["ambos anotan", "btts", "both teams"]):
        if "no" in m:
            return gh == 0 or ga == 0
        return gh > 0 and ga > 0  # Sí

    # ═══ RESULTADO 1X2 — ✅ Ahora se puede calcular con el score ═══
    if tipo == "resultado" or any(k in m for k in ["victoria", "empate", "draw", "home win", "away win", "gana local", "gana visitante"]):
        if any(k in m for k in ["empate", "draw"]):
            return gh == ga
        elif any(k in m for k in ["victoria local", "home win", "gana local", "local gana"]):
            return gh > ga
        elif any(k in m for k in ["victoria visitante", "away win", "gana visitante", "visitante gana"]):
            return ga > gh
        # Fallback: si dice "victoria [nombre equipo]" no podemos determinar sin saber quién es local
        return None

    # ═══ DOBLE OPORTUNIDAD ═══
    if any(k in m for k in ["doble oportunidad", "double chance"]):
        if "1x" in m:   return gh >= ga   # Local gana o empata
        if "x2" in m:   return ga >= gh   # Visitante gana o empata
        if "12" in m:   return gh != ga   # Hay ganador (no empate)

    # ═══ Corners, tarjetas, jugadores: requieren endpoint separado de la API ═══
    return None


# ═══════════════════════════════════════════
# FORMATEAR ESTADÍSTICAS PARA TELEGRAM
# ═══════════════════════════════════════════

def formato_calibracion() -> str:
    """Formatea las stats de calibración para mostrar en Telegram."""
    stats = db.get_calibration_stats()

    if stats["total"] == 0:
        resumen = db.get_tracking_resumen()
        return f"""📊 SISTEMA DE CALIBRACIÓN
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
📝 Recomendaciones registradas: {resumen['total']}
⏳ Pendientes de verificar: {resumen['pendientes']}
✅ Verificadas: {resumen['verificados']}

⚠️ Necesitas mínimo 20 apuestas verificadas para ver calibración.
El bot registra automáticamente cada recomendación.
Usa /verificar para actualizar resultados."""

    # Header
    txt = f"""📊 CALIBRACIÓN CIENTÍFICA DEL BOT
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬
📝 Total verificadas: {stats['total']}
✅ Ganadas: {stats['ganadas']} ({stats['pct_global']}%)
❌ Perdidas: {stats['perdidas']}
▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬

📐 CALIBRACIÓN POR CONFIANZA:
(¿Cuando dice X%, realmente acierta X%?)
"""

    # Rangos
    for rango, data in stats["rangos"].items():
        if data["total"] > 0:
            emoji = "✅" if abs(data["pct"] - int(rango.split("-")[0])) < 10 else "⚠️" if abs(data["pct"] - int(rango.split("-")[0])) < 20 else "❌"
            txt += f"  Dice {rango}%: acierta {data['pct']}% ({data['wins']}/{data['total']}) {emoji}\n"

    # Mercados
    txt += "\n🏷️ POR TIPO DE MERCADO:\n"
    for mercado, data in stats["mercados"].items():
        if data["total"] >= 3:  # Mínimo 3 para mostrar
            roi_emoji = "🔥" if data["roi"] > 5 else "✅" if data["roi"] > 0 else "⚠️" if data["roi"] > -10 else "❌"
            nombre = mercado.replace("_", " ").title()
            txt += f"  {roi_emoji} {nombre}: {data['pct']}% acierto | ROI {data['roi']:+.1f}% ({data['total']} apuestas)\n"

    # Pre-match vs En vivo
    pm = stats["prematch"]
    ev = stats["envivo"]
    if pm["total"] > 0:
        pm_pct = round(pm["wins"]/pm["total"]*100, 1)
        txt += f"\n📋 Pre-match: {pm_pct}% acierto ({pm['wins']}/{pm['total']})"
    if ev["total"] > 0:
        ev_pct = round(ev["wins"]/ev["total"]*100, 1)
        txt += f"\n🔴 En vivo: {ev_pct}% acierto ({ev['wins']}/{ev['total']})"

    # Recomendación final
    if stats["total"] >= 20:
        mejores = sorted(stats["mercados"].items(), key=lambda x: x[1]["roi"], reverse=True)
        peores = sorted(stats["mercados"].items(), key=lambda x: x[1]["roi"])

        txt += "\n\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬"
        txt += "\n💡 RECOMENDACIÓN BASADA EN DATOS:"
        if mejores and mejores[0][1]["roi"] > 0:
            txt += f"\n🔥 APOSTAR: {mejores[0][0].replace('_', ' ').title()} (ROI {mejores[0][1]['roi']:+.1f}%)"
        if peores and peores[0][1]["roi"] < -5:
            txt += f"\n❌ EVITAR: {peores[0][0].replace('_', ' ').title()} (ROI {peores[0][1]['roi']:+.1f}%)"

    return txt
