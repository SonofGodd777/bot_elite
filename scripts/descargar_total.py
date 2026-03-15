"""
🔫 DESCARGA TOTAL v2.0
- Últimas 3 temporadas por liga
- Fechas FIFA incluidas
- Lineups (disparos, rating) + Incidents (amarillas) en una sola pasada
- 3 workers paralelos
"""
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
import sqlite3
import pandas as pd
import json
import time
import os
import tempfile
import threading
from queue import Queue
from datetime import datetime

DB_PATH = "bot_elite.db"
CSV_OUT = "stats_jugadores_total.csv"
NUM_WORKERS = 3
PARTIDOS_POR_TEMPORADA = 60  # Por liga por temporada

csv_lock = threading.Lock()
db_lock = threading.Lock()
print_lock = threading.Lock()

LIGAS = {
    17:    "Premier League",
    8:     "La Liga",
    23:    "Serie A",
    35:    "Bundesliga",
    34:    "Ligue 1",
    7:     "Champions League",
    679:   "Europa League",
    11539: "Liga BetPlay",
    155:   "Liga Profesional ARG",
    325:   "Brasileirao Serie A",
    242:   "MLS",
    384:   "Copa Libertadores",
    # Fechas FIFA
    16:    "Nations League",
    14:    "Copa America",
    679:   "Copa del Mundo Clasificatorias",
}

ESTADOS_TERMINADO = {"Ended", "FT", "Finished", "AET", "AP", "After ET", "After Pen."}

STATS_LINEUP = [
    "minutesPlayed", "totalShots", "shotsOnTarget",
    "goalAssist", "accuratePass", "totalPass",
    "duelWon", "aerialWon", "totalClearance",
    "ballRecovery", "possessionLost", "rating",
    "fouls", "wasFouled",
]


def log(wid, msg):
    with print_lock:
        print(f"[W-{wid}] {msg}")


def crear_driver(wid=0):
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_total_{wid}")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=145)


def leer_json(driver, url, pausa=1.5):
    driver.get(url)
    time.sleep(pausa)
    try:
        return json.loads(driver.find_element(By.TAG_NAME, "pre").text)
    except:
        return None


def obtener_ids_existentes():
    """Lee match_ids ya en la DB para no duplicar"""
    ids = set()
    try:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute(
            "SELECT DISTINCT match_id FROM backtest_jugadores WHERE match_id != 0"
        ).fetchall()
        ids = {str(r[0]) for r in rows}
        conn.close()
    except:
        pass
    # También del CSV si existe
    if os.path.isfile(CSV_OUT):
        try:
            df = pd.read_csv(CSV_OUT, usecols=["match_id"])
            ids.update(df["match_id"].astype(str).tolist())
        except:
            pass
    return ids


def obtener_partidos(driver, ids_existentes):
    """Obtiene partidos de últimas 3 temporadas que NO tenemos"""
    todos = []
    vistos = set()

    for tid, liga_nombre in LIGAS.items():
        print(f"\n🔍 {liga_nombre}")

        # Obtener temporadas
        data_s = leer_json(
            driver,
            f"https://api.sofascore.com/api/v1/unique-tournament/{tid}/seasons",
            pausa=1
        )
        if not data_s or not data_s.get("seasons"):
            print(f"   ⚠️ Sin temporadas")
            continue

        temporadas = data_s["seasons"][:3]  # Últimas 3
        print(f"   📅 {len(temporadas)} temporadas: {[s.get('name','?') for s in temporadas]}")

        for season in temporadas:
            season_id = season["id"]
            season_name = season.get("name", "?")
            nuevos_temporada = 0

            # Páginas 0, 1, 2 para tener más partidos
            eventos = []
            for pagina in range(3):
                data_e = leer_json(
                    driver,
                    f"https://api.sofascore.com/api/v1/unique-tournament/{tid}/season/{season_id}/events/last/{pagina}",
                    pausa=1
                )
                if not data_e or not data_e.get("events"):
                    break
                eventos.extend(data_e["events"])
                if not data_e.get("hasNextPage", False):
                    break

            tomados = 0
            for ev in reversed(eventos):
                if tomados >= PARTIDOS_POR_TEMPORADA:
                    break
                if ev.get("status", {}).get("description", "") not in ESTADOS_TERMINADO:
                    continue
                mid = str(ev.get("id"))
                if mid in ids_existentes or mid in vistos:
                    continue
                home = ev.get("homeTeam", {}).get("name", "?")
                away = ev.get("awayTeam", {}).get("name", "?")
                todos.append({
                    "match_id": int(mid),
                    "liga": liga_nombre,
                    "home": home,
                    "away": away,
                    "season": season_name,
                })
                vistos.add(mid)
                tomados += 1
                nuevos_temporada += 1

            print(f"   ✅ {season_name}: {nuevos_temporada} nuevos partidos")

    print(f"\n📋 Total nuevos: {len(todos)} partidos")
    return todos


def procesar_partido(driver, mid, liga, home, away, season):
    """Descarga lineups + incidents y retorna filas de jugadores (con morbo del partido)"""
    filas = []
    morbo_partido = ""

    # ── 1. LINEUPS — disparos, rating, etc. ──
    data_l = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/lineups",
        pausa=1.5
    )

    jugadores_por_nombre = {}
    if data_l:
        for lado in ["home", "away"]:
            equipo_data = data_l.get(lado, {})
            equipo_nombre = equipo_data.get("team", {}).get("name", lado)
            es_local = (lado == "home")
            for j in equipo_data.get("players", []):
                stats = j.get("statistics", {})
                minutos = stats.get("minutesPlayed", None)
                if minutos in [None, "-", "", 0]:
                    continue
                nombre = j.get("player", {}).get("name", "?")
                if nombre == "?":
                    continue
                fila = {
                    "match_id": mid,
                    "liga": liga,
                    "home": home,
                    "away": away,
                    "season": season,
                    "equipo": equipo_nombre,
                    "es_local": es_local,
                    "jugador": nombre,
                    "posicion": j.get("position", "?"),
                    "tarjetas_amarillas": 0,
                    "tarjetas_rojas": 0,
                    "morbo": "",
                }
                for stat in STATS_LINEUP:
                    val = stats.get(stat, None)
                    fila[stat] = val if val not in ["-", "", None] else 0
                jugadores_por_nombre[nombre] = fila

    # ── 2. INCIDENTS — amarillas y rojas ──
    data_i = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/incidents",
        pausa=1.5
    )

    if data_i:
        for inc in data_i.get("incidents", []):
            if inc.get("incidentType") != "card":
                continue
            nombre = inc.get("player", {}).get("name", "")
            clase = inc.get("incidentClass", "")
            if not nombre:
                continue
            if nombre in jugadores_por_nombre:
                if clase == "yellow":
                    jugadores_por_nombre[nombre]["tarjetas_amarillas"] += 1
                elif clase in ["red", "yellowRed"]:
                    jugadores_por_nombre[nombre]["tarjetas_rojas"] += 1
                    morbo_partido += f"🟥 Roja a {nombre}. "
                
                # Extraer morbo del jugador (Goles en contra, Penales fallados)
                if inc.get("incidentType") == "goal" and inc.get("incidentClass") == "ownGoal":
                    morbo_partido += f"🤦‍♂️ Autogol de {nombre}. "
                elif inc.get("incidentType") == "penalty" and inc.get("incidentClass") == "missed":
                    morbo_partido += f"❌ Penal fallado por {nombre}. "

            else:
                # Jugador que salió antes del minuto 1 o no está en lineup
                jugadores_por_nombre[nombre] = {
                    "match_id": mid, "liga": liga,
                    "home": home, "away": away, "season": season,
                    "equipo": "?", "es_local": False,
                    "jugador": nombre, "posicion": "?",
                    "tarjetas_amarillas": 1 if clase == "yellow" else 0,
                    "tarjetas_rojas": 1 if clase in ["red", "yellowRed"] else 0,
                    "morbo": f"🟥 Roja a {nombre}. " if clase in ["red", "yellowRed"] else "",
                    "minutesPlayed": 0, "totalShots": 0,
                    "shotsOnTarget": 0, "rating": 0,
                    "goalAssist": 0, "fouls": 0, "wasFouled": 0,
                }

    # Asignar el morbo general del partido a todos los jugadores que participaron
    for nombre in jugadores_por_nombre:
        jugadores_por_nombre[nombre]["morbo"] = morbo_partido.strip()

    filas = list(jugadores_por_nombre.values())
    return filas


def guardar_csv(filas):
    with csv_lock:
        if filas:
            df = pd.DataFrame(filas)
            header = not os.path.isfile(CSV_OUT)
            df.to_csv(CSV_OUT, mode='a', header=header, index=False, encoding='utf-8')


def worker(wid, cola, contador, total, conn):
    log(wid, "🚀 Iniciando Chrome...")
    driver = crear_driver(wid)
    try:
        while True:
            try:
                entrada = cola.get(timeout=8)
            except:
                break

            mid  = entrada["match_id"]
            liga = entrada["liga"]
            home = entrada["home"]
            away = entrada["away"]
            season = entrada.get("season", "?")

            with print_lock:
                contador[0] += 1
                num = contador[0]
            log(wid, f"[{num}/{total}] {home} vs {away} ({liga} {season})")

            try:
                filas = procesar_partido(driver, mid, liga, home, away, season)
                if filas:
                    # Guardar en CSV
                    guardar_csv(filas)
                    # Insertar en DB
                    with db_lock:
                        for f in filas:
                            conn.execute("""
                                INSERT OR IGNORE INTO backtest_jugadores
                                (match_id, liga, home, away, equipo, es_local,
                                 jugador, posicion, minutos, disparos_total,
                                 disparos_arco, tarjetas_amarillas, rating, fecha_carga)
                                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            """, (
                                f["match_id"], f["liga"], f["home"], f["away"],
                                f["equipo"], int(f["es_local"]),
                                f["jugador"], f["posicion"],
                                f.get("minutesPlayed", 0),
                                f.get("totalShots", 0),
                                f.get("shotsOnTarget", 0),
                                f.get("tarjetas_amarillas", 0),
                                f.get("rating", 0),
                                datetime.now().strftime("%Y-%m-%d"),
                            ))
                            
                            # Log del morbo si hay
                            if f.get("morbo") and f["jugador"] == list(jugadores_por_nombre.keys())[0]:
                                log(wid, f"🔥 Morbo detectado: {f['morbo']}")
                                
                        conn.commit()
                    log(wid, f"✅ {len(filas)} jugadores | "
                             f"⚽{sum(f.get('totalShots',0) for f in filas):.0f} disp | "
                             f"🟨{sum(f.get('tarjetas_amarillas',0) for f in filas):.0f} amarillas")
                else:
                    log(wid, "⚠️ Sin datos")
            except Exception as e:
                log(wid, f"❌ Error: {e}")

            cola.task_done()
    finally:
        driver.quit()
        log(wid, f"🔒 Listo | Procesados: {contador[0]}")


def main():
    print("=" * 60)
    print("🔫 DESCARGA TOTAL v2.0")
    print(f"   Ligas: {len(LIGAS)} | Temporadas: 3 | Partidos/temp: {PARTIDOS_POR_TEMPORADA}")
    print(f"   Workers: {NUM_WORKERS}")
    print("=" * 60)

    # Conectar DB
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)

    # IDs que ya tenemos
    print("\n📊 Leyendo IDs existentes...")
    ids_existentes = obtener_ids_existentes()
    print(f"   Ya tenemos {len(ids_existentes)} partidos en DB/CSV")

    # Obtener lista de partidos nuevos
    print("\n📡 Fase 1: Buscando partidos nuevos...")
    driver_main = crear_driver(0)
    try:
        lista = obtener_partidos(driver_main, ids_existentes)
    finally:
        driver_main.quit()

    if not lista:
        print("✅ No hay partidos nuevos. La DB está al día.")
        conn.close()
        input("Presiona Enter para cerrar...")
        return

    # Encolar
    cola = Queue()
    for e in lista:
        cola.put(e)

    contador = [0]
    total = len(lista)

    # Lanzar workers
    print(f"\n📡 Fase 2: Descargando {total} partidos con {NUM_WORKERS} workers...")
    hilos = []
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(
            target=worker,
            args=(i, cola, contador, total, conn),
            daemon=True
        )
        hilos.append(t)
        t.start()
        time.sleep(3)

    for t in hilos:
        t.join()

    # Resumen final
    print("\n" + "=" * 60)
    total_db = conn.execute("SELECT COUNT(*) FROM backtest_jugadores").fetchone()[0]
    jug_db   = conn.execute("SELECT COUNT(DISTINCT jugador) FROM backtest_jugadores").fetchone()[0]
    eq_db    = conn.execute("SELECT COUNT(DISTINCT home) FROM backtest_jugadores WHERE home != 'N/A'").fetchone()[0]
    am_db    = conn.execute("SELECT COUNT(*) FROM backtest_jugadores WHERE tarjetas_amarillas > 0").fetchone()[0]

    print(f"✅ DESCARGA COMPLETADA")
    print(f"   Registros en DB:      {total_db:,}")
    print(f"   Jugadores únicos:     {jug_db:,}")
    print(f"   Equipos únicos:       {eq_db:,}")
    print(f"   Registros con amarilla: {am_db:,}")

    print(f"\n🔫 Top 10 Pistoleros:")
    rows = conn.execute("""
        SELECT jugador, AVG(disparos_total) as avg_d, COUNT(*) as p
        FROM backtest_jugadores WHERE disparos_total > 0
        GROUP BY jugador HAVING p >= 3
        ORDER BY avg_d DESC LIMIT 10
    """).fetchall()
    for r in rows:
        print(f"   🔫 {r[0]} — {r[1]:.1f} disp/p ({r[2]} partidos)")

    print(f"\n🟨 Top 10 Carniceros:")
    rows = conn.execute("""
        SELECT jugador, AVG(tarjetas_amarillas) as avg_a, COUNT(*) as p
        FROM backtest_jugadores WHERE tarjetas_amarillas > 0
        GROUP BY jugador HAVING p >= 3
        ORDER BY avg_a DESC LIMIT 10
    """).fetchall()
    for r in rows:
        print(f"   🟨 {r[0]} — {r[1]:.2f} amarillas/p ({r[2]} partidos)")

    conn.close()
    print(f"\n🚀 Radar listo con datos completos. Reinicia el bot.")
    input("\nPresiona Enter para cerrar...")


if __name__ == "__main__":
    main()
