"""
REPARAR AL_ARCO + DISPAROS + TIROS_FUERA + PENALES v3
- al_arco sale desde /event/{mid}/lineups sumando por equipo:
    - onTargetScoringAttempt
    - shotsOnTarget (fallback)
- disparos sale desde totalShots
- tiros_fuera sale desde shotOffTarget
- penales sale desde /event/{mid}/incidents buscando:
    - incidentType == "penalty"
    - incidentType == "goal" y from == "penalty"
    - variantes en detail/text/reason
- actualiza SQLite `partidos_historicos`
- si no existen, crea columnas:
    - tiros_fuera_home
    - tiros_fuera_away
- opcional: sincroniza data/stats_partidos.csv si existe

Uso:
    python reparar_al_arco_y_penales_v3.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
from datetime import datetime
from queue import Empty, Queue
from typing import Any, Dict, List, Optional

import pandas as pd
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"
CSV_PATH = os.path.join("data", "stats_partidos.csv")

NUM_WORKERS = 5
MAIN_BROWSER_VERSION = 145
PAUSE_LINEUPS = 1.0
PAUSE_INC = 0.9
BATCH_SIZE = 40

print_lock = threading.Lock()
csv_lock = threading.Lock()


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


def crear_driver(wid: int | str = 0):
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")
    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_repair_v3_{wid}")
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


def validar_tabla(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (TABLE_NAME,),
    ).fetchone()
    if not row:
        raise SystemExit(f"❌ No existe la tabla `{TABLE_NAME}` en {DB_PATH}.")


def ensure_extra_columns(conn: sqlite3.Connection) -> None:
    existing = {
        r[1] for r in conn.execute(f"PRAGMA table_info({TABLE_NAME})").fetchall()
    }
    needed = {
        "tiros_fuera_home": "REAL DEFAULT 0",
        "tiros_fuera_away": "REAL DEFAULT 0",
    }
    for col, sqltype in needed.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE {TABLE_NAME} ADD COLUMN {col} {sqltype}")
    conn.commit()


def cargar_pendientes(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    validar_tabla(conn)
    ensure_extra_columns(conn)

    rows = conn.execute(
        f"""
        SELECT
            match_id,
            liga,
            season,
            fecha_iso,
            local,
            visitante,
            COALESCE(disparos_home, 0),
            COALESCE(disparos_away, 0),
            COALESCE(al_arco_home, 0),
            COALESCE(al_arco_away, 0),
            COALESCE(tiros_fuera_home, 0),
            COALESCE(tiros_fuera_away, 0),
            COALESCE(penales_home, 0),
            COALESCE(penales_away, 0)
        FROM {TABLE_NAME}
        WHERE
            COALESCE(al_arco_home, 0) = 0
            OR COALESCE(al_arco_away, 0) = 0
            OR COALESCE(disparos_home, 0) = 0
            OR COALESCE(disparos_away, 0) = 0
            OR COALESCE(tiros_fuera_home, 0) = 0
            OR COALESCE(tiros_fuera_away, 0) = 0
            OR COALESCE(penales_home, 0) = 0
            OR COALESCE(penales_away, 0) = 0
        ORDER BY match_id ASC
        """
    ).fetchall()

    out = []
    for r in rows:
        out.append(
            {
                "match_id": int(r[0]),
                "liga": r[1],
                "season": r[2],
                "fecha_iso": r[3],
                "local": r[4],
                "visitante": r[5],
                "disparos_home": safe_float(r[6]),
                "disparos_away": safe_float(r[7]),
                "al_arco_home": safe_float(r[8]),
                "al_arco_away": safe_float(r[9]),
                "tiros_fuera_home": safe_float(r[10]),
                "tiros_fuera_away": safe_float(r[11]),
                "penales_home": safe_float(r[12]),
                "penales_away": safe_float(r[13]),
            }
        )
    return out


def guardar_batch_db(conn: sqlite3.Connection, batch: List[Dict[str, Any]]) -> None:
    if not batch:
        return
    ensure_extra_columns(conn)
    conn.executemany(
        f"""
        UPDATE {TABLE_NAME}
        SET
            disparos_home = :disparos_home,
            disparos_away = :disparos_away,
            al_arco_home = :al_arco_home,
            al_arco_away = :al_arco_away,
            tiros_fuera_home = :tiros_fuera_home,
            tiros_fuera_away = :tiros_fuera_away,
            penales_home = :penales_home,
            penales_away = :penales_away
        WHERE match_id = :match_id
        """,
        batch,
    )
    conn.commit()


def _sum_player_stats(players: List[Dict[str, Any]]) -> Dict[str, float]:
    total_shots = 0.0
    on_target = 0.0
    off_target = 0.0

    for p in players or []:
        stats = (p.get("statistics") or {}).copy()
        # Fallback raro
        if not stats:
            player = p.get("player") or {}
            stats = (player.get("statistics") or {}).copy()

        total_shots += safe_float(stats.get("totalShots", 0))
        on_target += max(
            safe_float(stats.get("onTargetScoringAttempt", 0)),
            safe_float(stats.get("shotsOnTarget", 0)),
        )
        off_target += safe_float(stats.get("shotOffTarget", 0))

    return {
        "disparos": total_shots,
        "al_arco": on_target,
        "tiros_fuera": off_target,
    }


def parse_lineups(data: Optional[Dict[str, Any]]) -> Dict[str, float]:
    out = {
        "disparos_home": 0.0,
        "disparos_away": 0.0,
        "al_arco_home": 0.0,
        "al_arco_away": 0.0,
        "tiros_fuera_home": 0.0,
        "tiros_fuera_away": 0.0,
    }
    if not data:
        return out

    # Estructura principal
    for side_key, suffix in [("home", "home"), ("away", "away")]:
        side = data.get(side_key) or {}
        agg = _sum_player_stats(side.get("players", []) or [])
        out[f"disparos_{suffix}"] = agg["disparos"]
        out[f"al_arco_{suffix}"] = agg["al_arco"]
        out[f"tiros_fuera_{suffix}"] = agg["tiros_fuera"]

    # Fallback si viene lineups[]
    if (
        out["disparos_home"] == 0 and out["disparos_away"] == 0
        and out["al_arco_home"] == 0 and out["al_arco_away"] == 0
    ):
        for team_block in data.get("lineups", []) or []:
            side = str(team_block.get("type", "")).lower()
            agg = _sum_player_stats(team_block.get("players", []) or [])
            if side == "home":
                out["disparos_home"] = agg["disparos"]
                out["al_arco_home"] = agg["al_arco"]
                out["tiros_fuera_home"] = agg["tiros_fuera"]
            elif side == "away":
                out["disparos_away"] = agg["disparos"]
                out["al_arco_away"] = agg["al_arco"]
                out["tiros_fuera_away"] = agg["tiros_fuera"]

    return out


def parse_incidents(data: Optional[Dict[str, Any]]) -> Dict[str, float]:
    out = {"penales_home": 0.0, "penales_away": 0.0}
    if not data:
        return out

    for inc in data.get("incidents", []) or []:
        is_home = inc.get("isHome")
        side = "home" if is_home is True else "away"

        incident_type = str(inc.get("incidentType", "")).strip().lower()
        incident_class = str(inc.get("incidentClass", "")).strip().lower()
        detail = str(inc.get("detail", "")).strip().lower()
        text = str(inc.get("text", "")).strip().lower()
        reason = str(inc.get("reason", "")).strip().lower()
        from_field = str(inc.get("from", "")).strip().lower()

        hit = False

        # Caso 1: penalty explícito
        if incident_type == "penalty":
            if incident_class in {"scored", "goal"} or "score" in detail or "goal" in detail:
                hit = True

        # Caso 2: goal cuyo origen es penalty
        if incident_type == "goal" and from_field == "penalty":
            hit = True

        # Caso 3: scorechange con pista penalty
        if incident_type == "scorechange":
            if from_field == "penalty" or "penalty" in incident_class or "penalty" in detail:
                hit = True

        # Caso 4: texto libre
        if not hit:
            bag = " ".join([incident_class, detail, text, reason, from_field]).lower()
            if "penalty" in bag and "miss" not in bag and "saved" not in bag:
                hit = True

        if hit:
            out[f"penales_{side}"] += 1

    return out


def reparar_partido(driver, item: Dict[str, Any]) -> Dict[str, Any]:
    mid = item["match_id"]

    lineups = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/lineups",
        pausa=PAUSE_LINEUPS,
    )
    incidents = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/incidents",
        pausa=PAUSE_INC,
    )

    vals_lineups = parse_lineups(lineups)
    vals_inc = parse_incidents(incidents)

    return {
        "match_id": mid,
        "liga": item["liga"],
        "season": item["season"],
        "fecha_iso": item["fecha_iso"],
        "local": item["local"],
        "visitante": item["visitante"],

        "disparos_home": max(item["disparos_home"], vals_lineups["disparos_home"]),
        "disparos_away": max(item["disparos_away"], vals_lineups["disparos_away"]),
        "al_arco_home": max(item["al_arco_home"], vals_lineups["al_arco_home"]),
        "al_arco_away": max(item["al_arco_away"], vals_lineups["al_arco_away"]),
        "tiros_fuera_home": max(item["tiros_fuera_home"], vals_lineups["tiros_fuera_home"]),
        "tiros_fuera_away": max(item["tiros_fuera_away"], vals_lineups["tiros_fuera_away"]),
        "penales_home": max(item["penales_home"], vals_inc["penales_home"]),
        "penales_away": max(item["penales_away"], vals_inc["penales_away"]),

        "antes_disparos_home": item["disparos_home"],
        "antes_disparos_away": item["disparos_away"],
        "antes_al_arco_home": item["al_arco_home"],
        "antes_al_arco_away": item["al_arco_away"],
        "antes_tiros_fuera_home": item["tiros_fuera_home"],
        "antes_tiros_fuera_away": item["tiros_fuera_away"],
        "antes_penales_home": item["penales_home"],
        "antes_penales_away": item["penales_away"],
    }


def sincronizar_csv(resultados: List[Dict[str, Any]]) -> None:
    if not resultados or not os.path.exists(CSV_PATH):
        return

    with csv_lock:
        try:
            df = pd.read_csv(CSV_PATH)
        except Exception as e:
            print(f"⚠️ No pude abrir {CSV_PATH}: {e}")
            return

        if "match_id" not in df.columns:
            print(f"⚠️ {CSV_PATH} no tiene `match_id`, no sincronizo CSV.")
            return

        for col in [
            "disparos_home", "disparos_away",
            "al_arco_home", "al_arco_away",
            "tiros_fuera_home", "tiros_fuera_away",
            "penales_home", "penales_away",
        ]:
            if col not in df.columns:
                df[col] = 0.0

        update_map = {int(r["match_id"]): r for r in resultados}

        def _upd(row):
            mid = int(row["match_id"])
            item = update_map.get(mid)
            if item:
                for col in [
                    "disparos_home", "disparos_away",
                    "al_arco_home", "al_arco_away",
                    "tiros_fuera_home", "tiros_fuera_away",
                    "penales_home", "penales_away",
                ]:
                    row[col] = item[col]
            return row

        df = df.apply(_upd, axis=1)
        df.to_csv(CSV_PATH, index=False, encoding="utf-8")
        print(f"💾 CSV sincronizado: {CSV_PATH}")


def worker(wid: int, cola: Queue, contador: List[int], total: int, resultados_globales: List[Dict[str, Any]]) -> None:
    log(wid, "🚀 Iniciando Chrome...")
    driver = crear_driver(wid)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)

    batch_db: List[Dict[str, Any]] = []
    batch_log: List[Dict[str, Any]] = []

    try:
        ensure_extra_columns(conn)

        while True:
            try:
                item = cola.get(timeout=8)
            except Empty:
                break

            with print_lock:
                contador[0] += 1
                num = contador[0]

            try:
                log(wid, f"[{num}/{total}] {item['local']} vs {item['visitante']} | {item['liga']} {item['season']}")
                reparado = reparar_partido(driver, item)

                batch_db.append(
                    {
                        "match_id": reparado["match_id"],
                        "disparos_home": reparado["disparos_home"],
                        "disparos_away": reparado["disparos_away"],
                        "al_arco_home": reparado["al_arco_home"],
                        "al_arco_away": reparado["al_arco_away"],
                        "tiros_fuera_home": reparado["tiros_fuera_home"],
                        "tiros_fuera_away": reparado["tiros_fuera_away"],
                        "penales_home": reparado["penales_home"],
                        "penales_away": reparado["penales_away"],
                    }
                )
                batch_log.append(reparado)

                cambio_al_arco = (
                    reparado["antes_al_arco_home"] != reparado["al_arco_home"]
                    or reparado["antes_al_arco_away"] != reparado["al_arco_away"]
                )
                cambio_penales = (
                    reparado["antes_penales_home"] != reparado["penales_home"]
                    or reparado["antes_penales_away"] != reparado["penales_away"]
                )
                cambio_disparos = (
                    reparado["antes_disparos_home"] != reparado["disparos_home"]
                    or reparado["antes_disparos_away"] != reparado["disparos_away"]
                )
                cambio_fuera = (
                    reparado["antes_tiros_fuera_home"] != reparado["tiros_fuera_home"]
                    or reparado["antes_tiros_fuera_away"] != reparado["tiros_fuera_away"]
                )

                log(
                    wid,
                    f"✅ disp {reparado['disparos_home']}-{reparado['disparos_away']} | "
                    f"al_arco {reparado['al_arco_home']}-{reparado['al_arco_away']} | "
                    f"fuera {reparado['tiros_fuera_home']}-{reparado['tiros_fuera_away']} | "
                    f"penales {reparado['penales_home']}-{reparado['penales_away']} | "
                    f"chg_disp={'sí' if cambio_disparos else 'no'} | "
                    f"chg_arco={'sí' if cambio_al_arco else 'no'} | "
                    f"chg_fuera={'sí' if cambio_fuera else 'no'} | "
                    f"chg_pen={'sí' if cambio_penales else 'no'}"
                )

                if len(batch_db) >= BATCH_SIZE:
                    guardar_batch_db(conn, batch_db)
                    with csv_lock:
                        resultados_globales.extend(batch_log)
                    batch_db.clear()
                    batch_log.clear()

            except Exception as e:
                log(wid, f"❌ Error partido {item.get('match_id')}: {e}")
            finally:
                cola.task_done()

        if batch_db:
            guardar_batch_db(conn, batch_db)
            with csv_lock:
                resultados_globales.extend(batch_log)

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


def guardar_reporte(resultados: List[Dict[str, Any]]) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = f"reporte_reparacion_v3_{ts}.txt"

    total = len(resultados)
    con_disp = sum(1 for r in resultados if (r["disparos_home"] > 0 or r["disparos_away"] > 0))
    con_arco = sum(1 for r in resultados if (r["al_arco_home"] > 0 or r["al_arco_away"] > 0))
    con_fuera = sum(1 for r in resultados if (r["tiros_fuera_home"] > 0 or r["tiros_fuera_away"] > 0))
    con_pen = sum(1 for r in resultados if (r["penales_home"] > 0 or r["penales_away"] > 0))

    lines = [
        "REPORTE REPARACION v3",
        f"Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Total partidos procesados: {total}",
        f"Partidos con disparos recuperados: {con_disp}",
        f"Partidos con al_arco recuperado: {con_arco}",
        f"Partidos con tiros_fuera recuperado: {con_fuera}",
        f"Partidos con penales recuperados: {con_pen}",
        "",
        "MUESTRA:",
    ]

    for r in resultados[:80]:
        lines.append(
            f"{r['match_id']} | {r['fecha_iso']} | {r['liga']} | "
            f"{r['local']} vs {r['visitante']} | "
            f"disp {r['antes_disparos_home']}-{r['antes_disparos_away']} -> {r['disparos_home']}-{r['disparos_away']} | "
            f"arco {r['antes_al_arco_home']}-{r['antes_al_arco_away']} -> {r['al_arco_home']}-{r['al_arco_away']} | "
            f"fuera {r['antes_tiros_fuera_home']}-{r['antes_tiros_fuera_away']} -> {r['tiros_fuera_home']}-{r['tiros_fuera_away']} | "
            f"pen {r['antes_penales_home']}-{r['antes_penales_away']} -> {r['penales_home']}-{r['penales_away']}"
        )

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def main() -> None:
    print("=" * 70)
    print("🔧 REPARACION v3: DISPAROS + AL_ARCO + TIROS_FUERA + PENALES")
    print(f"   DB: {DB_PATH}")
    print(f"   Tabla: {TABLE_NAME}")
    print(f"   Workers: {NUM_WORKERS}")
    print("=" * 70)

    conn_main = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        pendientes = cargar_pendientes(conn_main)
    finally:
        conn_main.close()

    total = len(pendientes)
    print(f"\n📋 Partidos pendientes a revisar: {total:,}")
    if total == 0:
        print("✅ No hay partidos pendientes.")
        return

    cola: Queue = Queue()
    for item in pendientes:
        cola.put(item)

    contador = [0]
    resultados_globales: List[Dict[str, Any]] = []

    print(f"\n📡 Reparando con {NUM_WORKERS} workers...")
    hilos = []
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(
            target=worker,
            args=(i, cola, contador, total, resultados_globales),
            daemon=True,
        )
        hilos.append(t)
        t.start()
        time.sleep(1.2)

    for t in hilos:
        t.join()

    print("\n💾 Sincronizando CSV si existe...")
    sincronizar_csv(resultados_globales)

    print("\n📝 Guardando reporte...")
    reporte = guardar_reporte(resultados_globales)

    conn_end = sqlite3.connect(DB_PATH)
    try:
        resumen = conn_end.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN COALESCE(disparos_home,0)>0 OR COALESCE(disparos_away,0)>0 THEN 1 ELSE 0 END) AS con_disp,
                SUM(CASE WHEN COALESCE(al_arco_home,0)>0 OR COALESCE(al_arco_away,0)>0 THEN 1 ELSE 0 END) AS con_arco,
                SUM(CASE WHEN COALESCE(tiros_fuera_home,0)>0 OR COALESCE(tiros_fuera_away,0)>0 THEN 1 ELSE 0 END) AS con_fuera,
                SUM(CASE WHEN COALESCE(penales_home,0)>0 OR COALESCE(penales_away,0)>0 THEN 1 ELSE 0 END) AS con_pen
            FROM {TABLE_NAME}
            """
        ).fetchone()
    finally:
        conn_end.close()

    print("\n" + "=" * 70)
    print("✅ REPARACION v3 COMPLETADA")
    print(f"   Total partidos en tabla: {resumen[0]:,}")
    print(f"   Partidos con disparos > 0: {resumen[1]:,}")
    print(f"   Partidos con al_arco > 0: {resumen[2]:,}")
    print(f"   Partidos con tiros_fuera > 0: {resumen[3]:,}")
    print(f"   Partidos con penales > 0: {resumen[4]:,}")
    print(f"   Reporte: {reporte}")
    print("=" * 70)


if __name__ == "__main__":
    main()
