"""
reparar_amarillas_jugadores_v1.py

Objetivo:
- Completar/ajustar amarillas y rojas por jugador en `jugadores_partido_detalle_v3`
- Fuente principal: endpoint `incidents` de SofaScore
- Usa 8 navegadores
- Actualiza la tabla existente, no crea otra distinta

Qué hace:
1. Lee los `match_id` desde `jugadores_partido_detalle_v3`
2. Consulta:
   https://api.sofascore.com/api/v1/event/{match_id}/incidents
3. Cuenta tarjetas por jugador:
   - yellow
   - red
4. Actualiza:
   - amarillas
   - rojas
   en `jugadores_partido_detalle_v3`

Requisitos:
    pip install undetected-chromedriver selenium

Uso:
    python reparar_amarillas_jugadores_v1.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from collections import defaultdict
from queue import Empty, Queue
from typing import Any, Dict, List, Optional, Tuple

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

DB_PATH = "bot_elite.db"
TABLE_NAME = "jugadores_partido_detalle_v3"

NUM_WORKERS = 8
MAIN_BROWSER_VERSION = 145
PAUSE_INCIDENTS = 1.0
BATCH_SIZE = 200

print_lock = threading.Lock()


def log(wid: int | str, msg: str) -> None:
    with print_lock:
        print(f"[W-{wid}] {msg}")


def safe_int(x: Any, default: int = 0) -> int:
    try:
        if x is None or x == "":
            return default
        return int(float(str(x).replace(",", ".")))
    except Exception:
        return default


def crear_driver(wid: int | str = 0):
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_cards_fix_{wid}")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=MAIN_BROWSER_VERSION)


def leer_json(driver, url: str, pausa: float) -> Optional[Dict[str, Any]]:
    try:
        driver.get(url)
        time.sleep(pausa)
        raw = driver.find_element(By.TAG_NAME, "pre").text
        return json.loads(raw)
    except Exception:
        return None


def cargar_match_ids(conn: sqlite3.Connection) -> List[int]:
    rows = conn.execute(f"SELECT DISTINCT match_id FROM {TABLE_NAME} ORDER BY match_id ASC").fetchall()
    return [int(r[0]) for r in rows]


def contar_tarjetas(incidents_json: Dict[str, Any]) -> Dict[Tuple[int, str], Dict[str, int]]:
    """
    Devuelve:
    {
      (player_id, side): {"amarillas": n, "rojas": n}
    }
    """
    counts: Dict[Tuple[int, str], Dict[str, int]] = defaultdict(lambda: {"amarillas": 0, "rojas": 0})

    incidents = incidents_json.get("incidents", []) or []
    for inc in incidents:
        itype = str(inc.get("incidentType", "")).lower()
        iclass = str(inc.get("incidentClass", "")).lower()

        if itype != "card":
            continue

        player = inc.get("player") or {}
        pid = safe_int(player.get("id"), 0)
        if pid <= 0:
            continue

        side = "home" if bool(inc.get("isHome", False)) else "away"

        # Amarilla
        if iclass == "yellow":
            counts[(pid, side)]["amarillas"] += 1
        # Roja directa o segunda amarilla -> roja
        elif iclass in {"red", "yellowred"}:
            counts[(pid, side)]["rojas"] += 1
        else:
            # fallback textual por si cambia la clase
            txt = f"{itype} {iclass}".lower()
            if "yellow" in txt:
                counts[(pid, side)]["amarillas"] += 1
            if "red" in txt:
                counts[(pid, side)]["rojas"] += 1

    return counts


def aplicar_updates(conn: sqlite3.Connection, match_id: int, updates: Dict[Tuple[int, str], Dict[str, int]]) -> int:
    if not updates:
        return 0

    updated = 0
    for (player_id, side), vals in updates.items():
        amarillas = safe_int(vals.get("amarillas", 0), 0)
        rojas = safe_int(vals.get("rojas", 0), 0)

        cur = conn.execute(
            f"""
            UPDATE {TABLE_NAME}
            SET amarillas = ?,
                rojas = CASE WHEN ? > rojas THEN ? ELSE rojas END
            WHERE match_id = ?
              AND player_id = ?
              AND side = ?
            """,
            (amarillas, rojas, rojas, match_id, player_id, side),
        )
        updated += cur.rowcount

    conn.commit()
    return updated


def procesar_match(driver, match_id: int) -> Dict[Tuple[int, str], Dict[str, int]]:
    url = f"https://api.sofascore.com/api/v1/event/{match_id}/incidents"
    data = leer_json(driver, url, PAUSE_INCIDENTS)
    if not data:
        return {}
    return contar_tarjetas(data)


def worker(wid: int, cola: Queue, contador: List[int], total: int) -> None:
    driver = crear_driver(wid)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)

    try:
        while True:
            try:
                match_id = cola.get(timeout=8)
            except Empty:
                break

            with print_lock:
                contador[0] += 1
                num = contador[0]

            try:
                log(wid, f"[{num}/{total}] match_id={match_id}")
                updates = procesar_match(driver, match_id)
                changed = aplicar_updates(conn, match_id, updates)
                log(wid, f"✅ jugadores actualizados: {changed}")
            except Exception as e:
                log(wid, f"❌ Error match_id={match_id}: {e}")
            finally:
                cola.task_done()

    finally:
        try:
            conn.close()
        except Exception:
            pass
        try:
            driver.quit()
        except Exception:
            pass
        log(wid, "🔒 Worker cerrado")


def main() -> None:
    print("=" * 72)
    print("REPARAR AMARILLAS JUGADORES v1")
    print(f"DB: {DB_PATH}")
    print(f"Tabla: {TABLE_NAME}")
    print(f"Workers: {NUM_WORKERS}")
    print("=" * 72)

    conn = sqlite3.connect(DB_PATH)
    try:
        match_ids = cargar_match_ids(conn)
    finally:
        conn.close()

    print(f"Partidos a revisar: {len(match_ids):,}")

    if not match_ids:
        print("⚠️ No hay partidos para revisar.")
        return

    cola: Queue = Queue()
    for mid in match_ids:
        cola.put(mid)

    contador = [0]
    hilos = []

    print(f"\n📡 Procesando con {NUM_WORKERS} workers...")
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(target=worker, args=(i, cola, contador, len(match_ids)), daemon=True)
        hilos.append(t)
        t.start()
        time.sleep(0.8)

    for t in hilos:
        t.join()

    conn = sqlite3.connect(DB_PATH)
    try:
        total_yellow = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE amarillas > 0").fetchone()[0]
        total_red = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE rojas > 0").fetchone()[0]
        matches_yellow = conn.execute(f"SELECT COUNT(DISTINCT match_id) FROM {TABLE_NAME} WHERE amarillas > 0").fetchone()[0]
    finally:
        conn.close()

    print("\n" + "=" * 72)
    print("✅ REPARACIÓN DE TARJETAS COMPLETADA")
    print(f"Filas con amarillas > 0: {total_yellow:,}")
    print(f"Filas con rojas > 0: {total_red:,}")
    print(f"Partidos con al menos una amarilla cargada: {matches_yellow:,}")
    print("=" * 72)


if __name__ == "__main__":
    main()
