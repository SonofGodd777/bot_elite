"""
📅 descargar_calendario.py — Creador de Calendario Local (MODO FRANCOTIRADOR)
Solo descarga las 3 ligas que fallaron por timeout.
"""
import sqlite3
import requests
from datetime import date, timedelta
import config
import database as db
import time

def descargar_faltantes():
    hoy = date.today()
    fin_mes = hoy + timedelta(days=30)
    str_hoy = hoy.strftime("%Y-%m-%d")
    str_fin = fin_mes.strftime("%Y-%m-%d")

    headers = {
        "x-apisports-key": config.APIFOOTBALL_KEY
    }

    conn = db._conn()
    total_insertados = 0

    print("=" * 50)
    print(f"🎯 MODO FRANCOTIRADOR: RECUPERANDO LIGAS CAÍDAS")
    print("=" * 50)

    # Solo las 3 ligas que fallaron por timeout
    LIGAS_FALTANTES = {
        239: {"nombre": "Liga BetPlay", "season": 2026},
        48:  {"nombre": "League Cup", "season": 2025},
        140: {"nombre": "La Liga", "season": 2025}
    }

    for league_id, info in LIGAS_FALTANTES.items():
        season = info["season"]
        nombre_liga = info["nombre"]
        print(f"⏳ Descargando {nombre_liga}...")

        url = f"{config.APIFOOTBALL_BASE}/fixtures"
        params = {
            "league": league_id,
            "season": season,
            "from": str_hoy,
            "to": str_fin,
            "timezone": "America/Bogota" 
        }

        # 3 reintentos y 30 segundos de paciencia para evitar la "cascarita" del timeout
        intentos = 3
        for i in range(intentos):
            try:
                res = requests.get(url, headers=headers, params=params, timeout=30)
                data = res.json()
                
                if data.get("errors") and len(data["errors"]) > 0:
                    print(f"❌ Error de la API en {nombre_liga}: {data['errors']}")
                    break 

                fixtures = data.get("response", [])
                
                for f in fixtures:
                    fix_id = f["fixture"]["id"]
                    fecha_completa = f["fixture"]["date"] 
                    fecha = fecha_completa[:10]           
                    hora = fecha_completa[11:16]          
                    status = f["fixture"]["status"]["short"]
                    h_id = f["teams"]["home"]["id"]
                    h_name = f["teams"]["home"]["name"]
                    a_id = f["teams"]["away"]["id"]
                    a_name = f["teams"]["away"]["name"]

                    conn.execute("""
                        INSERT OR REPLACE INTO calendario
                        (fixture_id, league_id, season, fecha, hora, home_id, home_name, away_id, away_name, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (fix_id, league_id, season, fecha, hora, h_id, h_name, a_id, a_name, status))
                    total_insertados += 1

                print(f"  ✅ {len(fixtures)} partidos guardados.")
                break 

            except requests.exceptions.Timeout:
                if i < intentos - 1:
                    print(f"  ⚠️ Servidor lento. Reintentando {nombre_liga} ({i+2}/{intentos})...")
                    time.sleep(2)
                else:
                    print(f"❌ Fallo definitivo por timeout en {nombre_liga}")
            except Exception as e:
                print(f"❌ Fallo crítico en {nombre_liga}: {e}")
                break

    conn.commit()
    conn.close()
    print("=" * 50)
    print(f"🎯 Misión cumplida. Se agregaron {total_insertados} partidos.")
    print("=" * 50)

if __name__ == "__main__":
    descargar_faltantes()