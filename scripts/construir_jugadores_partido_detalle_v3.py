"""
construir_jugadores_partido_detalle_v3.py

Descarga UNA sola vez el detalle de jugadores desde lineups y construye
la tabla robusta `jugadores_partido_detalle_v3` usando 8 navegadores.

Qué guarda:
- contexto partido:
    match_id, fecha_iso, liga, season, equipo, rival, side
- identidad robusta:
    player_id, player_slug, team_id, jugador
- contexto jugador:
    position, titular, minutos
- stats ofensivas:
    disparos, al_arco, tiros_fuera, goles, asistencias, key_pass
- disciplina:
    amarillas, rojas, fouls, was_fouled, offsides
- volumen / circulación:
    touches, accurate_pass, total_pass
- valoración:
    rating

Requisitos:
    pip install undetected-chromedriver selenium

Uso:
    python construir_jugadores_partido_detalle_v3.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from queue import Empty, Queue
from typing import Any, Dict, List, Optional

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

DB_PATH = "bot_elite.db"
SOURCE_TABLE = "partidos_historicos"
TARGET_TABLE = "jugadores_partido_detalle_v3"

NUM_WORKERS = 8
MAIN_BROWSER_VERSION = 145
PAUSE_LINEUPS = 1.0
BATCH_SIZE = 150

print_lock = threading.Lock()


def log(wid: int | str, msg: str) -> None:
    with print_lock:
        print(f"[W-{wid}] {msg}")


def safe_float(x: Any, default: float = 0.0) -> float:
    try:
        if x is None or x == "":
            return default
        return float(str(x).replace(",", "."))
    except Exception:
        return default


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
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_players_v3_{wid}")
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


def ensure_target_table(conn: sqlite3.Connection) -> None:
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {TARGET_TABLE} (
            match_id INTEGER,
            fecha_iso TEXT,
            liga TEXT,
            season TEXT,
            equipo TEXT,
            rival TEXT,
            side TEXT,
            player_id INTEGER,
            player_slug TEXT,
            team_id INTEGER,
            jugador TEXT,
            position TEXT,
            titular INTEGER,
            minutos INTEGER,
            disparos REAL,
            al_arco REAL,
            tiros_fuera REAL,
            goles INTEGER,
            asistencias INTEGER,
            key_pass REAL,
            amarillas INTEGER,
            rojas INTEGER,
            fouls REAL,
            was_fouled REAL,
            offsides REAL,
            touches REAL,
            accurate_pass REAL,
            total_pass REAL,
            rating REAL,
            PRIMARY KEY (match_id, side, player_id, jugador)
        )
    """)
    conn.commit()


def cargar_partidos(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    exists = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (SOURCE_TABLE,),
    ).fetchone()
    if not exists:
        raise SystemExit(f"❌ No existe la tabla `{SOURCE_TABLE}` en {DB_PATH}.")

    rows = conn.execute(f"""
        SELECT
            match_id,
            COALESCE(fecha_iso, ''),
            COALESCE(liga, ''),
            COALESCE(season, ''),
            COALESCE(local, ''),
            COALESCE(visitante, '')
        FROM {SOURCE_TABLE}
        ORDER BY match_id ASC
    """).fetchall()

    return [
        {
            "match_id": int(r[0]),
            "fecha_iso": r[1],
            "liga": r[2],
            "season": r[3],
            "local": r[4],
            "visitante": r[5],
        }
        for r in rows
    ]


def already_done_match_ids(conn: sqlite3.Connection) -> set[int]:
    ensure_target_table(conn)
    rows = conn.execute(f"SELECT DISTINCT match_id FROM {TARGET_TABLE}").fetchall()
    return {int(r[0]) for r in rows}


def parse_cards(stats: Dict[str, Any]) -> tuple[int, int]:
    yellow = 0
    red = 0
    for key in ["yellowCards", "yellowcards", "yellowCard", "yellowcard", "yellow"]:
        yellow = max(yellow, safe_int(stats.get(key, 0)))
    for key in ["redCards", "redcards", "redCard", "redcard", "red"]:
        red = max(red, safe_int(stats.get(key, 0)))
    return yellow, red


def get_stat(stats: Dict[str, Any], *keys: str, default_num: float = 0.0) -> float:
    for key in keys:
        if key in stats and stats.get(key) not in (None, ""):
            return safe_float(stats.get(key), default_num)
    return default_num


def extract_players(item: Dict[str, Any], lineups: Dict[str, Any], side_key: str) -> List[Dict[str, Any]]:
    out = []
    side = lineups.get(side_key) or {}
    players = side.get("players", []) or []

    equipo = item["local"] if side_key == "home" else item["visitante"]
    rival = item["visitante"] if side_key == "home" else item["local"]

    for p in players:
        player_obj = p.get("player") or {}
        stats = p.get("statistics") or player_obj.get("statistics") or {}

        jugador = player_obj.get("name") or p.get("name") or ""
        if not jugador:
            continue

        out.append(
            {
                "match_id": item["match_id"],
                "fecha_iso": item["fecha_iso"],
                "liga": item["liga"],
                "season": item["season"],
                "equipo": equipo,
                "rival": rival,
                "side": side_key,
                "player_id": safe_int(player_obj.get("id"), 0),
                "player_slug": str(player_obj.get("slug") or "").strip(),
                "team_id": safe_int(p.get("teamId"), 0),
                "jugador": jugador,
                "position": str(p.get("position") or player_obj.get("position") or "").strip(),
                "titular": 0 if bool(p.get("substitute", False)) else 1,
                "minutos": safe_int(stats.get("minutesPlayed"), 0),
                "disparos": get_stat(stats, "totalShots"),
                "al_arco": max(
                    get_stat(stats, "onTargetScoringAttempt"),
                    get_stat(stats, "shotsOnTarget")
                ),
                "tiros_fuera": get_stat(stats, "shotOffTarget"),
                "goles": safe_int(stats.get("goals"), 0),
                "asistencias": safe_int(stats.get("goalAssist"), 0),
                "key_pass": get_stat(stats, "keyPass", "keyPasses"),
                "amarillas": parse_cards(stats)[0],
                "rojas": parse_cards(stats)[1],
                "fouls": get_stat(stats, "fouls"),
                "was_fouled": get_stat(stats, "wasFouled"),
                "offsides": get_stat(stats, "totalOffside", "offsides"),
                "touches": get_stat(stats, "touches"),
                "accurate_pass": get_stat(stats, "accuratePass"),
                "total_pass": get_stat(stats, "totalPass"),
                "rating": get_stat(stats, "rating"),
            }
        )

    return out


def guardar_batch(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        return
    ensure_target_table(conn)
    conn.executemany(
        f"""
        INSERT OR REPLACE INTO {TARGET_TABLE} (
            match_id, fecha_iso, liga, season, equipo, rival, side,
            player_id, player_slug, team_id, jugador, position, titular,
            minutos, disparos, al_arco, tiros_fuera, goles, asistencias,
            key_pass, amarillas, rojas, fouls, was_fouled, offsides,
            touches, accurate_pass, total_pass, rating
        ) VALUES (
            :match_id, :fecha_iso, :liga, :season, :equipo, :rival, :side,
            :player_id, :player_slug, :team_id, :jugador, :position, :titular,
            :minutos, :disparos, :al_arco, :tiros_fuera, :goles, :asistencias,
            :key_pass, :amarillas, :rojas, :fouls, :was_fouled, :offsides,
            :touches, :accurate_pass, :total_pass, :rating
        )
        """,
        rows,
    )
    conn.commit()


def procesar_partido(driver, item: Dict[str, Any]) -> List[Dict[str, Any]]:
    mid = item["match_id"]
    lineups = leer_json(driver, f"https://api.sofascore.com/api/v1/event/{mid}/lineups", PAUSE_LINEUPS)
    if not lineups:
        return []
    rows = []
    rows.extend(extract_players(item, lineups, "home"))
    rows.extend(extract_players(item, lineups, "away"))
    return rows


def worker(wid: int, cola: Queue, contador: List[int], total: int) -> None:
    driver = crear_driver(wid)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    batch: List[Dict[str, Any]] = []

    try:
        ensure_target_table(conn)
        while True:
            try:
                item = cola.get(timeout=8)
            except Empty:
                break

            with print_lock:
                contador[0] += 1
                num = contador[0]

            try:
                log(wid, f"[{num}/{total}] {item['local']} vs {item['visitante']}")
                rows = procesar_partido(driver, item)
                if rows:
                    batch.extend(rows)
                    log(wid, f"✅ jugadores extraídos: {len(rows)}")
                else:
                    log(wid, "⚠️ sin lineups útiles")

                if len(batch) >= BATCH_SIZE:
                    guardar_batch(conn, batch)
                    batch.clear()

            except Exception as e:
                log(wid, f"❌ Error partido {item.get('match_id')}: {e}")
            finally:
                cola.task_done()

        if batch:
            guardar_batch(conn, batch)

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
    print("CONSTRUIR JUGADORES PARTIDO DETALLE v3")
    print(f"DB: {DB_PATH}")
    print(f"Fuente: {SOURCE_TABLE}")
    print(f"Destino: {TARGET_TABLE}")
    print(f"Workers: {NUM_WORKERS}")
    print("=" * 72)

    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_target_table(conn)
        partidos = cargar_partidos(conn)
        done = already_done_match_ids(conn)
    finally:
        conn.close()

    pendientes = [p for p in partidos if p["match_id"] not in done]

    print(f"Partidos totales fuente: {len(partidos):,}")
    print(f"Partidos ya construidos: {len(done):,}")
    print(f"Partidos pendientes: {len(pendientes):,}")

    if not pendientes:
        print("✅ No hay pendientes.")
        return

    cola: Queue = Queue()
    for item in pendientes:
        cola.put(item)

    contador = [0]
    hilos = []
    print(f"\n📡 Procesando con {NUM_WORKERS} workers...")
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(target=worker, args=(i, cola, contador, len(pendientes)), daemon=True)
        hilos.append(t)
        t.start()
        time.sleep(0.8)

    for t in hilos:
        t.join()

    conn = sqlite3.connect(DB_PATH)
    try:
        total_rows = conn.execute(f"SELECT COUNT(*) FROM {TARGET_TABLE}").fetchone()[0]
        total_matches = conn.execute(f"SELECT COUNT(DISTINCT match_id) FROM {TARGET_TABLE}").fetchone()[0]
        total_with_pid = conn.execute(f"SELECT COUNT(*) FROM {TARGET_TABLE} WHERE player_id > 0").fetchone()[0]
        total_with_tid = conn.execute(f"SELECT COUNT(*) FROM {TARGET_TABLE} WHERE team_id > 0").fetchone()[0]
    finally:
        conn.close()

    print("\n" + "=" * 72)
    print("✅ CONSTRUCCIÓN V3 COMPLETADA")
    print(f"Filas en {TARGET_TABLE}: {total_rows:,}")
    print(f"Partidos con detalle jugador: {total_matches:,}")
    print(f"Filas con player_id válido: {total_with_pid:,}")
    print(f"Filas con team_id válido: {total_with_tid:,}")
    print("=" * 72)


if __name__ == "__main__":
    main()
