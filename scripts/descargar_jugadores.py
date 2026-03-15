"""
🔫 SOLO JUGADORES — Descarga stats de jugadores que NO tenemos
Usa los match_ids del CSV existente y solo baja lineups
"""
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
import pandas as pd
import json
import time
import os
import threading
from queue import Queue
import tempfile

NUM_WORKERS = 5
CSV_JUGADORES = "stats_jugadores_nuevo.csv"

STATS_JUGADOR = [
    "minutesPlayed", "totalShots", "shotsOnTarget",
    "goalAssist", "accuratePass", "totalPass",
    "duelWon", "aerialWon", "totalClearance",
    "ballRecovery", "possessionLost", "expectedAssist", "rating",
    "yellowCard", "redCard",
]

# Ligas con IDs de SofaScore para buscar MAS partidos
LIGAS = {
    17:    "Premier League",
    8:     "La Liga",
    23:    "Serie A",
    35:    "Bundesliga",
    34:    "Ligue 1",
    7:     "Champions League",
    679:   "Europa League",
    11539: "Liga BetPlay Apertura",
    155:   "Liga Profesional ARG",
    325:   "Brasileirao Serie A",
    242:   "MLS",
    384:   "Copa Libertadores",
}

ESTADOS_TERMINADO = {"Ended", "FT", "Finished", "AET", "AP", "After ET", "After Pen."}
PARTIDOS_POR_LIGA = 40  # Mas partidos = mas datos de jugadores

csv_lock = threading.Lock()
print_lock = threading.Lock()


def log(wid, msg):
    with print_lock:
        print(f"[W-{wid}] {msg}")


def crear_driver(wid=0):
    options = uc.ChromeOptions()
    options.add_argument("--disable-features=Translate")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_jug_{wid}")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=145)


def leer_json(driver, url, pausa=2):
    driver.get(url)
    time.sleep(pausa)
    try:
        return json.loads(driver.find_element(By.TAG_NAME, "pre").text)
    except:
        return None


def guardar_jugadores_csv(rows):
    with csv_lock:
        if rows:
            df = pd.DataFrame(rows)
            header = not os.path.isfile(CSV_JUGADORES)
            df.to_csv(CSV_JUGADORES, mode='a', header=header, index=False, encoding='utf-8')


def extraer_jugadores(data_lineups, match_id, liga, local, visitante):
    filas = []
    for lado in ["home", "away"]:
        equipo_data = data_lineups.get(lado, {})
        equipo_nombre = equipo_data.get("team", {}).get("name", lado)
        es_local = (lado == "home")
        for j in equipo_data.get("players", []):
            stats = j.get("statistics", {})
            minutos = stats.get("minutesPlayed", None)
            if minutos in [None, "-", ""]:
                continue
            fila = {
                "match_id": match_id, "liga": liga,
                "local": local, "visitante": visitante,
                "equipo": equipo_nombre, "es_local": es_local,
                "jugador": j.get("player", {}).get("name", "?"),
                "posicion": j.get("position", "?"),
            }
            for stat in STATS_JUGADOR:
                val = stats.get(stat, None)
                fila[stat] = val if val not in ["-", "", None] else None
            filas.append(fila)
    return filas


def obtener_ids_nuevos(driver):
    """Busca partidos que NO tenemos en el CSV de jugadores existente"""
    # Cargar IDs ya procesados
    ids_existentes = set()
    for csv_file in ["stats_jugadores.csv", CSV_JUGADORES]:
        if os.path.isfile(csv_file):
            try:
                df = pd.read_csv(csv_file, usecols=["match_id"])
                ids_existentes.update(df["match_id"].astype(str).tolist())
            except:
                pass
    print(f"⏭️ Ya tenemos jugadores de {len(ids_existentes)} partidos\n")

    todos = []
    for tid, nombre in LIGAS.items():
        print(f"🔍 {nombre}")
        data_s = leer_json(driver, f"https://api.sofascore.com/api/v1/unique-tournament/{tid}/seasons", pausa=1)
        if not data_s or not data_s.get("seasons"):
            continue
        season_id = data_s["seasons"][0]["id"]

        # Página 0
        data_e = leer_json(driver, f"https://api.sofascore.com/api/v1/unique-tournament/{tid}/season/{season_id}/events/last/0", pausa=1)
        if not data_e:
            continue

        eventos = data_e.get("events", [])

        # Página 1 para tener más partidos
        data_e2 = leer_json(driver, f"https://api.sofascore.com/api/v1/unique-tournament/{tid}/season/{season_id}/events/last/1", pausa=1)
        if data_e2 and data_e2.get("events"):
            eventos.extend(data_e2["events"])

        tomados = 0
        for ev in reversed(eventos):
            if tomados >= PARTIDOS_POR_LIGA:
                break
            if ev.get("status", {}).get("description", "") not in ESTADOS_TERMINADO:
                continue
            mid = str(ev.get("id"))
            if mid in ids_existentes:
                continue  # YA LO TENEMOS
            home = ev.get("homeTeam", {}).get("name", "?")
            away = ev.get("awayTeam", {}).get("name", "?")
            todos.append({"match_id": int(mid), "liga": nombre, "home": home, "away": away})
            tomados += 1

        nuevos = sum(1 for t in todos if t["liga"] == nombre)
        print(f"   🆕 {nuevos} nuevos")

    print(f"\n📋 Total nuevos: {len(todos)} partidos")
    return todos


def worker(wid, cola, contador, total, lock_contador):
    log(wid, "🚀 Iniciando Chrome...")
    driver = crear_driver(wid)
    try:
        while True:
            try:
                entrada = cola.get(timeout=5)
            except:
                break

            mid = entrada["match_id"]
            liga = entrada["liga"]
            home = entrada.get("home", "?")
            away = entrada.get("away", "?")

            with lock_contador:
                contador[0] += 1
                num = contador[0]
            log(wid, f"[{num}/{total}] {home} vs {away} ({liga})")

            # Solo descargar LINEUPS (jugadores)
            data_l = leer_json(driver, f"https://api.sofascore.com/api/v1/event/{mid}/lineups", pausa=2)
            if data_l:
                rows_j = extraer_jugadores(data_l, mid, liga, home, away)
                guardar_jugadores_csv(rows_j)
                log(wid, f"✅ {len(rows_j)} jugadores")
            else:
                log(wid, f"⚠️ Sin lineups")

            cola.task_done()
    finally:
        driver.quit()
        log(wid, f"🔒 Listo | Procesados: {contador[0]}")


def main():
    print("=" * 60)
    print("🔫 SOLO JUGADORES — Datos que nos faltan")
    print(f"   Ligas: {len(LIGAS)} | Max partidos/liga: {PARTIDOS_POR_LIGA}")
    print(f"   Workers: {NUM_WORKERS}")
    print("=" * 60)

    print("\n📡 Fase 1: Buscando partidos NUEVOS...")
    driver_main = crear_driver(0)
    try:
        lista = obtener_ids_nuevos(driver_main)
    finally:
        driver_main.quit()

    if not lista:
        print("✅ No hay partidos nuevos.")
        return

    cola = Queue()
    for e in lista:
        cola.put(e)

    contador = [0]
    lock_c = threading.Lock()
    total = len(lista)

    print(f"\n📡 Fase 2: Descargando jugadores de {total} partidos...")
    hilos = []
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(target=worker, args=(i, cola, contador, total, lock_c), daemon=True)
        hilos.append(t)
        t.start()
        time.sleep(3)

    for t in hilos:
        t.join()

    # Resumen
    if os.path.isfile(CSV_JUGADORES):
        df = pd.read_csv(CSV_JUGADORES)
        print(f"\n✅ Completado: {len(df)} registros de jugadores")
        print(f"   Partidos únicos: {df['match_id'].nunique()}")
        print(f"   Jugadores únicos: {df['jugador'].nunique()}")
        print(f"   Archivo: {CSV_JUGADORES}")
    else:
        print("\n❌ No se descargaron datos")


if __name__ == "__main__":
    main()
