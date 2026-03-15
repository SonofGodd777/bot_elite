import sys
import os
import datetime
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sportmonks
import database as db
from ai_engine import calcular_sniper_partido

def get_past_match_with_odds():
    print("--- BUSCANDO PARTIDO HISTORICO CON CUOTAS ---")
    conn = db._conn()
    
    # Buscar partidos de los ultimos dias que tengan cache de alineaciones y cuotas
    # Esto es un truco basandose en lo comun, normalmente el ID esta en varios lados
    # Usaremos el historial de apuestas o fixtures terminados si no hay una forma directa.
    
    # Trataremos de agarrar cualquier fixture ID reciente
    rows = conn.execute("SELECT fixture_id, home_name, away_name, league_id, fecha FROM calendario WHERE fecha >= date('now', '-7 days') ORDER BY fecha DESC LIMIT 50").fetchall()
    conn.close()

    if not rows:
        print("No hay partidos en calendario")
        return None
        
    for r in rows:
        fid = r["fixture_id"]
        # Fake a call to see if it responds fast
        # En sportmonks.py, odds_a_texto can be checked via obtener_odds, but let's just run the scanner engine directly
        # because the scanner uses cache natively.
        
        # Test directly
        print(f"Probando {r['home_name']} vs {r['away_name']} (ID: {fid})")
        
        # Modificaremos temporalmente el sportmonks cache policy dentro de ai_engine si es necesario, 
        # pero para esta prueba solo queremos ver si el motor sobrevive (no explota) 
        # y si CASUALMENTE cachea algun resultado.
        
        res = calcular_sniper_partido(fid, r['home_name'], r['away_name'], r['league_id'])
        if res:
            print("\n[BINGO! ENCONTRAMOS UNO CON VALOR + LINEUPS]")
            print(res)
            return True

    print("Ningun partido reciente genero alerta (o faltan lineups/odds cacheadas para calcular +EV).")
    return False

if __name__ == "__main__":
    get_past_match_with_odds()
