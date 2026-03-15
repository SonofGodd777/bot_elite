import sys
import os
import sqlite3
import datetime
from datetime import timedelta

# Añadir el raíz al path para poder importar módulos
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sportmonks
import database as db
from ai_engine import normalizar_nombre
import json
from poisson_engine import poisson_prob

def init_db():
    try:
        conn = sqlite3.connect("bot_elite.db")
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        print(f"Error conectando a BD: {e}")
        return None

def get_past_finished_matches(days=7):
    conn = init_db()
    if not conn: return []
    
    fecha_limite = (datetime.datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
    hoy = datetime.datetime.now().strftime('%Y-%m-%d')
    
    try:
        rows = conn.execute(
            "SELECT fixture_id, home_name, away_name, league_id, fecha, hora FROM calendario WHERE fecha >= ? AND fecha < ? ORDER BY fecha DESC", 
            (fecha_limite, hoy)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

def procesar_partido(partido, stats):
    fid = partido["fixture_id"]
    h_name = partido["home_name"]
    a_name = partido["away_name"]
    lid = partido["league_id"]
    print(f"\n--- Cazando en: {h_name} vs {a_name} (ID: {fid}) ---")
    
    # 1. Obtener Cuotas
    odds_data = sportmonks.obtener_odds(fid, en_vivo=False)
    if not odds_data or "odds" not in odds_data:
        print(" [X] Sin cuotas cacheadas en API.")
        return 0
        
    mercados_jugadores = []
    
    for provider in odds_data.get("odds", []):
        for bookmaker in provider.get("bookmakers", []):
            if bookmaker["name"].lower() not in ["bet365", "betplay"]:
                continue
                
            for market in bookmaker.get("bets", []):
                m_name = str(market.get("name", "")).lower()
                if "player" in m_name and "shot" in m_name:
                    for val in market.get("values", []):
                        val["bookmaker"] = bookmaker["name"]
                        mercados_jugadores.append(val)
                    
    if not mercados_jugadores:
        print(" [X] La API borró (o no guardó) el mercado 'Player Shots' al finalizar el partido.")
        return 0

    # 2. Obtener Alineaciones
    datos_alineacion = sportmonks.obtener_alineaciones(fid)
    titulares = []
    if datos_alineacion:
        for t in datos_alineacion:
            if "startXI" in t and isinstance(t["startXI"], list):
                for p in t["startXI"]:
                    if isinstance(p, dict) and "player" in p and isinstance(p["player"], dict):
                        titulares.append(p["player"])
                        
    if not titulares:
        print(" [X] No se encontraron alineaciones históricas en la API.")
        return 0

    # 3. Cruzar Datos (Lógica Tiburón)
    jugadores_evaluados = 0
    cuotas_encontradas = 0
    
    # Pre-cargar stats del equipo local y visitante para ahorrar llamadas a BD
    team_home_id = next((t["team"]["id"] for t in datos_alineacion if "team" in t and isinstance(t["team"], dict) and "id" in t["team"]), None)
    team_away_id = next((t["team"]["id"] for t in reversed(datos_alineacion) if "team" in t and isinstance(t["team"], dict) and "id" in t["team"]), None)

    for jugador in titulares:
        j_name_norm = normalizar_nombre(jugador.get("name", ""))
        props_del_jugador = []
        
        # Encontrar cuotas de este jugador
        for prop in mercados_jugadores:
            prop_name_norm = normalizar_nombre(str(prop.get("value", "")))
            if j_name_norm in prop_name_norm or any(n in prop_name_norm for n in j_name_norm.split() if len(n)>3):
                # Solo interesa la línea "0.5" (en vivo suele ser 'Over 0.5', en histórico 'Nombre - 0.5')
                if "0.5" in prop_name_norm and "under" not in prop_name_norm.lower():
                    props_del_jugador.append(prop)

        if not props_del_jugador:
            continue
            
        # Si tiene cuota, consultar a la BD Elite Stats
        # *Nota: Como no guardamos en `bot_elite.db` si el jugador es local o visitante en este array simple, 
        # pedimos estadisticas para las dos IDs y tomamos la primera que devuelva.
        stats_jugador = db.get_players(team_home_id, lid, season_id=123) if team_home_id else []
        if not stats_jugador and team_away_id:
            stats_jugador = db.get_players(team_away_id, lid, season_id=123)
            
        # Filtrar exactamente este jugador
        j_stats = next((s for s in (stats_jugador or []) if s["player"]["id"] == jugador["id"]), None)
        
        if not j_stats: continue
        
        # Extraer promedio de tiros al arco
        s_data = j_stats.get("statistics", [])
        if not s_data: continue
        appearances = s_data[0].get("games", {}).get("appearences", 0)
        shots_on = s_data[0].get("shots", {}).get("on", 0)
        
        if appearances > 0 and shots_on > 0:
            promedio = shots_on / appearances
            
            # Poisson para +0.5
            prob_exacta_0 = poisson_prob(0, promedio)
            prob_over_05 = (1 - prob_exacta_0) * 100
            
            # Cruzar con las cuotas
            for prop in props_del_jugador:
                try:
                    odd = float(prop["odd"])
                    prob_implicita_cuota = (1 / odd) * 100
                    ventaja = prob_over_05 - prob_implicita_cuota
                    cuota_justa = round(1 / ((prob_over_05/100) or 0.01), 2)
                    
                    jugadores_evaluados += 1
                    
                    if ventaja >= 10:
                        print(f"   [CUOTA DE ORO ENCONTRADA!] -> {jugador['name']} +0.5 Tiros a puerta")
                        print(f"      - Casa pagaba: @{odd} (Prob: {round(prob_implicita_cuota,1)}%)")
                        print(f"      - El Bot Elite daba: {round(prob_over_05,1)}% (Cuota justa @{cuota_justa})")
                        print(f"      - DESFASE: +{round(ventaja,1)}%")
                        stats["golden_odds"] += 1
                        stats["theory_profit"] += (odd - 1)  # Simulando 1 unidad apostada. Asumimos acierto para la métrica teórica.
                        cuotas_encontradas += 1
                except:
                    pass
    
    if cuotas_encontradas == 0:
        print(f" [!] Se evaluaron {jugadores_evaluados} jugadores, pero no hubo valor (+EV > 10%) en este partido.")
        
    return jugadores_evaluados

def run_backtester():
    print("="*70)
    print("INICIANDO BACKTESTER HISTORICO - MODO TIBURON")
    print("="*70)
    
    partidos = get_past_finished_matches(days=14)
    print(f"Se encontraron {len(partidos)} partidos finalizados en la BD local.")
    
    if not partidos:
        print("No hay partidos para analizar.")
        return
        
    stats = {
        "golden_odds": 0,
        "theory_profit": 0.0,
        "processed_matches": 0,
        "processed_players": 0
    }
    
    for p in partidos[:15]:  # Probando con 15 para rapidez
        evals = procesar_partido(p, stats)
        if evals > 0:
             stats["processed_matches"] += 1
             stats["processed_players"] += evals
            
    print("\n" + "="*70)
    print("REPORTE FINAL DEL SIMULADOR TIBURON")
    print(f" * Partidos con datos históricos compatibles: {stats['processed_matches']}")
    print(f" * Jugadores analizados con matematicas Poisson: {stats['processed_players']}")
    print(f" * Cuotas de Oro que dejamos escapar: {stats['golden_odds']}")
    print(f" * Posible ganancia teorica (Si siempre hubiera acertado): +{round(stats['theory_profit'], 2)} Unidades")
    print("="*70)
    
    with open("historico_resultado.json", "w") as f:
        json.dump(stats, f)

if __name__ == "__main__":
    run_backtester()
