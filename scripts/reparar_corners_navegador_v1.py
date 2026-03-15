"""
reparar_corners_navegador_v1.py

Repara corners en `partidos_historicos` usando navegador (10 workers),
leyendo directamente desde:
    /api/v1/event/{match_id}/statistics

Busca el bloque:
- key = "cornerKicks"
o
- name = "Corner kicks"

y actualiza:
- corners_home
- corners_away

Uso:
    pip install undetected-chromedriver selenium
    python reparar_corners_navegador_v1.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from collections import deque
from queue import Empty, Queue
from typing import Any, Dict, Optional, Tuple
from pathlib import Path
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

NUM_WORKERS = 10
MAIN_BROWSER_VERSION = 145
PAUSE_STATS = 0.9

OUT_TXT = "REPORTE_REPARACION_CORNERS_NAVEGADOR_V1.txt"

print_lock = threading.Lock()


def log(wid: int | str, msg: str) -> None:
    with print_lock:
        print(f"[W-{wid}] {msg}")


def to_num(x: Any) -> Optional[int]:
    try:
        if x is None or x == "":
            return None
        return int(round(float(str(x).replace(",", "."))))
    except Exception:
        return None


def crear_driver(wid: int | str = 0):
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_corners_fix_{wid}")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=MAIN_BROWSER_VERSION)


def leer_json(driver, url: str, pausa: float) -> Optional[Any]:
    try:
        driver.get(url)
        time.sleep(pausa)
        raw = driver.find_element(By.TAG_NAME, "pre").text
        return json.loads(raw)
    except Exception:
        return None


def find_corner_kicks(obj: Any) -> Optional[Tuple[int, int]]:
    q = deque([obj])
    seen = 0

    while q and seen < 10000:
        seen += 1
        cur = q.popleft()

        if isinstance(cur, dict):
            key = str(cur.get("key", "")).strip().lower()
            name = str(cur.get("name", "")).strip().lower()

            if key == "cornerkicks" or name == "corner kicks":
                hv = to_num(cur.get("homeValue"))
                av = to_num(cur.get("awayValue"))
                if hv is not None and av is not None:
                    return hv, av

            for v in cur.values():
                if isinstance(v, (dict, list)):
                    q.append(v)

        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    q.append(item)

    return None


def detectar_corners(driver, match_id: int) -> Optional[Tuple[int, int]]:
    url = f"https://api.sofascore.com/api/v1/event/{match_id}/statistics"
    data = leer_json(driver, url, PAUSE_STATS)
    if data is None:
        return None
    return find_corner_kicks(data)


def cargar_match_ids(conn: sqlite3.Connection):
    conn.row_factory = sqlite3.Row
    rows = conn.execute(f"""
        SELECT
            match_id,
            COALESCE(local, '') AS local,
            COALESCE(visitante, '') AS visitante,
            COALESCE(corners_home, 0) AS corners_home,
            COALESCE(corners_away, 0) AS corners_away
        FROM {TABLE_NAME}
        ORDER BY match_id ASC
    """).fetchall()
    return rows


def update_corners(conn: sqlite3.Connection, match_id: int, home: int, away: int) -> int:
    cur = conn.execute(
        f"""
        UPDATE {TABLE_NAME}
        SET corners_home = ?, corners_away = ?
        WHERE match_id = ?
        """,
        (home, away, match_id),
    )
    conn.commit()
    return cur.rowcount


def worker(wid: int, cola: Queue, contador: list[int], total: int, stats: dict[str, int]) -> None:
    driver = crear_driver(wid)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)

    try:
        while True:
            try:
                row = cola.get(timeout=8)
            except Empty:
                break

            match_id = int(row["match_id"])
            local = row["local"]
            visitante = row["visitante"]
            old_home = to_num(row["corners_home"]) or 0
            old_away = to_num(row["corners_away"]) or 0

            with print_lock:
                contador[0] += 1
                num = contador[0]

            try:
                log(wid, f"[{num}/{total}] {local} vs {visitante} | prev={old_home}-{old_away}")
                got = detectar_corners(driver, match_id)

                if got is None:
                    stats["no_detectado"] += 1
                    log(wid, "❌ no detectado")
                else:
                    new_home, new_away = got
                    if (new_home, new_away) != (old_home, old_away):
                        update_corners(conn, match_id, new_home, new_away)
                        stats["reparados"] += 1
                        log(wid, f"✅ reparado -> {new_home}-{new_away}")
                    else:
                        stats["sin_cambio"] += 1
                        log(wid, f"↔ sin cambio -> {new_home}-{new_away}")

            except Exception as e:
                stats["errores"] += 1
                log(wid, f"❌ error: {e}")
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
    print("=" * 80)
    print("REPARAR CORNERS NAVEGADOR V1")
    print(f"DB: {DB_PATH}")
    print(f"Tabla: {TABLE_NAME}")
    print(f"Workers: {NUM_WORKERS}")
    print("=" * 80)

    conn = sqlite3.connect(DB_PATH)
    try:
        rows = cargar_match_ids(conn)
    finally:
        conn.close()

    total = len(rows)
    print(f"Partidos a revisar: {total:,}")

    cola: Queue = Queue()
    for r in rows:
        cola.put(r)

    contador = [0]
    stats = {
        "reparados": 0,
        "sin_cambio": 0,
        "no_detectado": 0,
        "errores": 0,
    }

    threads = []
    print(f"\n📡 Procesando con {NUM_WORKERS} workers...")
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(target=worker, args=(i, cola, contador, total, stats), daemon=True)
        threads.append(t)
        t.start()
        time.sleep(0.8)

    for t in threads:
        t.join()

    conn = sqlite3.connect(DB_PATH)
    try:
        total_rows = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
        avg_total = conn.execute(f"SELECT AVG(COALESCE(corners_home,0)+COALESCE(corners_away,0)) FROM {TABLE_NAME}").fetchone()[0] or 0
        over85 = conn.execute(f"SELECT AVG(CASE WHEN (COALESCE(corners_home,0)+COALESCE(corners_away,0)) > 8.5 THEN 1.0 ELSE 0.0 END) FROM {TABLE_NAME}").fetchone()[0] or 0
        zero_zero = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE COALESCE(corners_home,0)=0 AND COALESCE(corners_away,0)=0").fetchone()[0]
    finally:
        conn.close()

    lines = [
        "REPARACION CORNERS NAVEGADOR V1",
        "=" * 80,
        f"Partidos revisados: {total:,}",
        f"Reparados: {stats['reparados']:,}",
        f"Sin cambio: {stats['sin_cambio']:,}",
        f"No detectados: {stats['no_detectado']:,}",
        f"Errores: {stats['errores']:,}",
        "",
        f"Total partidos tabla: {total_rows:,}",
        f"Promedio global total_corners: {avg_total:.2f}",
        f"Over 8.5 global: {over85:.2%}",
        f"Partidos 0-0 corners: {zero_zero:,}",
    ]
    Path(OUT_TXT).write_text("\n".join(lines), encoding="utf-8")

    print("\n" + "=" * 80)
    print("✅ REPARACION CORNERS NAVEGADOR V1 COMPLETADA")
    print(f"Partidos revisados: {total:,}")
    print(f"Reparados: {stats['reparados']:,}")
    print(f"Sin cambio: {stats['sin_cambio']:,}")
    print(f"No detectados: {stats['no_detectado']:,}")
    print(f"Errores: {stats['errores']:,}")
    print(f"Promedio global total_corners: {avg_total:.2f}")
    print(f"Over 8.5 global: {over85:.2%}")
    print(f"Partidos 0-0 corners: {zero_zero:,}")
    print(f"Reporte: {OUT_TXT}")


if __name__ == "__main__":
    main()
