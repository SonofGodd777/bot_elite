import sys
import os
import datetime
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sportmonks
import database as db
from ai_engine import calcular_sniper_partido

def run_mocked_sniper():
    print("--- INICIANDO MOCK SNIPER TIBURON ---")
    
    # 1. Mockear la llamada a la DB para un jugador
    # Usaremos un jugador falso pero con buena estadistica
    original_get_players = db.get_players
    def mock_get_players(team_id, league_id, season_id, max_hours=48):
        return [{
            "player": {"id": 999123, "name": "Pedro Tiburon"},
            "statistics": [{
                "games": {"appearences": 10},
                "shots": {"on": 12} # Promedio 1.2 tiros a puerta / partido
            }]
        }]
    db.get_players = mock_get_players
    
    # 2. Mockear la llamada a alineaciones
    original_obtener_alineaciones = sportmonks.obtener_alineaciones
    def mock_obtener_alineaciones(fixture_id):
        return [
            {
                "team": {"id": 111},
                "startXI": [
                    {"player": {"id": 999123, "name": "Pedro Tiburon"}}
                ]
            }
        ]
    sportmonks.obtener_alineaciones = mock_obtener_alineaciones
    
    # 3. Mockear la llamada a Cuotas (odds)
    original_obtener_odds = sportmonks.obtener_odds
    def mock_obtener_odds(fixture_id, en_vivo=False):
        return {
            "odds": [{
                "bookmakers": [{
                    "id": 8, "name": "Bet365",
                    "bets": [{
                        "name": "Player Shots On Target",
                        "values": [
                            {"value": "Pedro Tiburon Over 0.5", "odd": 1.95} # Cuota muy generosa para el promedio 1.2
                        ]
                    }]
                }]
            }]
        }
    sportmonks.obtener_odds = mock_obtener_odds
    
    # Ejecutar
    try:
        resultado = calcular_sniper_partido(123456, "Cruzeiro", "Flamengo", 999)
        print("\n\n[RESULTADO DE LA PRUEBA]")
        if resultado:
            print(resultado)
            print("LA PRUEBA FUNCIONA CON EXITO!")
        else:
            print("El bot no genero alerta.")
    finally:
        # Restaurar
        db.get_players = original_get_players
        sportmonks.obtener_alineaciones = original_obtener_alineaciones
        sportmonks.obtener_odds = original_obtener_odds

if __name__ == "__main__":
    run_mocked_sniper()
