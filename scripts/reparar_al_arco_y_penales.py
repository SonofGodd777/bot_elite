"""
REPARAR AL_ARCO Y PENALES
- Repara al_arco_home / al_arco_away
- Repara penales_home / penales_away
- Usa match_id desde SQLite partidos_historicos
- Consulta SofaScore por partido faltante
- Actualiza SQLite y opcionalmente sincroniza CSV

Uso:
    python reparar_al_arco_y_penales.py

Requisitos:
    pip install undetected-chromedriver selenium pandas
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unicodedata
from datetime import datetime
from queue import Empty, Queue
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By


# =========================
# CONFIG
# =========================
DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"
CSV_PATH = os.path.join("data", "stats_partidos.csv")

NUM_WORKERS = 5
MAIN_BROWSER_VERSION = 145
PAUSE_STATS = 1.2
PAUSE_INC = 0.9
BATCH_SIZE = 40

print_lock = threading.Lock()
csv_lock = threading.Lock()


# =========================
# LOG
# =========================
def log(wid: int | str, msg: str) -> None:
    with print_lock:
        print(f"[W-{wid}] {msg}")


# =========================
# DRIVER
# =========================
def crear_driver(wid: int | str = 0):
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")

    user_data_dir = os.path.join(tempfile.gettempdir(), f"chrome_repair_{wid}")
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


# =========================
# UTILS
# =========================
def normalize_text(s: Any) -> str:
    s = str(s or "").strip().lower()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.replace("%", "").replace("  ", " ").strip()
    return s


def safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace("%", "").replace(",", ".")
    if s in {"", "-", "None", "null"}:
        return default
    try:
        return float(s)
    except Exception:
        return default


def match_alias(name: str, aliases: List[str]) -> bool:
    n = normalize_text(name)
    for alias in aliases:
        a = normalize_text(alias)
        if n == a or a in n or n in a:
            return True
    return False


ALIASES = {
    "al_arco": [
        "shots on target",
        "shots on target inside box",
        "shots on goal",
    ],
    "penales": [
        "penalty goals",
        "penalties scored",
        "penalty scored",
        "penalties",
    ],
}


# =========================
# DB
# =========================
def validar_tabla(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (TABLE_NAME,),
    ).fetchone()
    if not row:
        raise SystemExit(f"❌ No existe la tabla `{TABLE_NAME}` en {DB_PATH}.")


def cargar_pendientes(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    validar_tabla(conn)

    rows = conn.execute(
        f"""
        SELECT
            match_id,
            liga,
            season,
            fecha_iso,
            local,
            visitante,
            al_arco_home,
            al_arco_away,
            penales_home,
            penales_away
        FROM {TABLE_NAME}
        WHERE
            COALESCE(al_arco_home, 0) = 0
            OR COALESCE(al_arco_away, 0) = 0
            OR COALESCE(penales_home, 0) = 0
            OR COALESCE(penales_away, 0) = 0
        ORDER BY fecha_ts ASC, match_id ASC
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
                "al_arco_home": safe_float(r[6]),
                "al_arco_away": safe_float(r[7]),
                "penales_home": safe_float(r[8]),
                "penales_away": safe_float(r[9]),
            }
        )
    return out


def guardar_batch_db(conn: sqlite3.Connection, batch: List[Dict[str, Any]]) -> None:
    if not batch:
        return

    conn.executemany(
        f"""
        UPDATE {TABLE_NAME}
        SET
            al_arco_home = :al_arco_home,
            al_arco_away = :al_arco_away,
            penales_home = :penales_home,
            penales_away = :penales_away
        WHERE match_id = :match_id
        """,
        batch,
    )
    conn.commit()


# =========================
# PARSER STATS
# =========================
def iter_stat_candidates(node: Any) -> Iterable[Tuple[str, Any, Any]]:
    if isinstance(node, list):
        for item in node:
            yield from iter_stat_candidates(item)
        return

    if not isinstance(node, dict):
        return

    name = (
        node.get("name")
        or node.get("key")
        or node.get("title")
        or node.get("groupName")
        or node.get("label")
        or ""
    )

    home = None
    away = None
    for hk, ak in [
        ("home", "away"),
        ("homeValue", "awayValue"),
        ("homeTeam", "awayTeam"),
        ("valueHome", "valueAway"),
    ]:
        if hk in node or ak in node:
            home = node.get(hk)
            away = node.get(ak)
            break

    if name and (home is not None or away is not None):
        yield str(name), home, away

    for child_key in [
        "statistics",
        "groups",
        "items",
        "statisticsItems",
        "periods",
        "children",
        "rows",
    ]:
        child = node.get(child_key)
        if child:
            yield from iter_stat_candidates(child)


def parsear_stats(data_stats: Optional[Dict[str, Any]]) -> Dict[str, float]:
    out = {
        "al_arco_home": 0.0,
        "al_arco_away": 0.0,
        "penales_home": 0.0,
        "penales_away": 0.0,
    }

    if not data_stats:
        return out

    entries = list(iter_stat_candidates(data_stats))
    for name, home, away in entries:
        if match_alias(name, ALIASES["al_arco"]):
            out["al_arco_home"] = max(out["al_arco_home"], safe_float(home))
            out["al_arco_away"] = max(out["al_arco_away"], safe_float(away))

        if match_alias(name, ALIASES["penales"]):
            out["penales_home"] = max(out["penales_home"], safe_float(home))
            out["penales_away"] = max(out["penales_away"], safe_float(away))

    return out


def parsear_incidents(data_inc: Optional[Dict[str, Any]]) -> Dict[str, float]:
    out = {
        "penales_home": 0.0,
        "penales_away": 0.0,
    }

    if not data_inc:
        return out

    for inc in data_inc.get("incidents", []):
        side = inc.get("isHome")
        side_key = "home" if side is True else "away"

        inc_type = normalize_text(inc.get("incidentType", ""))
        inc_class = normalize_text(inc.get("incidentClass", ""))

        if inc_type == "penalty":
            if inc_class in {"scored", "goal"}:
                out[f"penales_{side_key}"] += 1

    return out


# =========================
# PROCESO PARTIDO
# =========================
def reparar_partido(driver, item: Dict[str, Any]) -> Dict[str, Any]:
    mid = item["match_id"]

    stats = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/statistics",
        pausa=PAUSE_STATS,
    )

    inc = leer_json(
        driver,
        f"https://api.sofascore.com/api/v1/event/{mid}/incidents",
        pausa=PAUSE_INC,
    )

    vals_stats = parsear_stats(stats)
    vals_inc = parsear_incidents(inc)

    nuevo_al_arco_home = max(item["al_arco_home"], vals_stats["al_arco_home"])
    nuevo_al_arco_away = max(item["al_arco_away"], vals_stats["al_arco_away"])
    nuevo_penales_home = max(item["penales_home"], vals_stats["penales_home"], vals_inc["penales_home"])
    nuevo_penales_away = max(item["penales_away"], vals_stats["penales_away"], vals_inc["penales_away"])

    return {
        "match_id": mid,
        "liga": item["liga"],
        "season": item["season"],
        "fecha_iso": item["fecha_iso"],
        "local": item["local"],
        "visitante": item["visitante"],
        "al_arco_home": nuevo_al_arco_home,
        "al_arco_away": nuevo_al_arco_away,
        "penales_home": nuevo_penales_home,
        "penales_away": nuevo_penales_away,
        "antes_al_arco_home": item["al_arco_home"],
        "antes_al_arco_away": item["al_arco_away"],
        "antes_penales_home": item["penales_home"],
        "antes_penales_away": item["penales_away"],
    }


# =========================
# CSV SYNC
# =========================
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

        update_map = {
            int(r["match_id"]): r for r in resultados
        }

        for col in ["al_arco_home", "al_arco_away", "penales_home", "penales_away"]:
            if col not in df.columns:
                df[col] = 0.0

        def _update_row(row):
            mid = int(row["match_id"])
            item = update_map.get(mid)
            if not item:
                return row
            row["al_arco_home"] = item["al_arco_home"]
            row["al_arco_away"] = item["al_arco_away"]
            row["penales_home"] = item["penales_home"]
            row["penales_away"] = item["penales_away"]
            return row

        df = df.apply(_update_row, axis=1)
        df.to_csv(CSV_PATH, index=False, encoding="utf-8")
        print(f"💾 CSV sincronizado: {CSV_PATH}")


# =========================
# WORKER
# =========================
def worker(
    wid: int,
    cola: Queue,
    contador: List[int],
    total: int,
    resultados_globales: List[Dict[str, Any]],
) -> None:
    log(wid, "🚀 Iniciando Chrome...")
    driver = crear_driver(wid)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)

    batch_db: List[Dict[str, Any]] = []
    batch_log: List[Dict[str, Any]] = []

    try:
        while True:
            try:
                item = cola.get(timeout=8)
            except Empty:
                break

            with print_lock:
                contador[0] += 1
                num = contador[0]

            try:
                log(
                    wid,
                    f"[{num}/{total}] {item['local']} vs {item['visitante']} | "
                    f"{item['liga']} {item['season']}"
                )
                reparado = reparar_partido(driver, item)

                batch_db.append(
                    {
                        "match_id": reparado["match_id"],
                        "al_arco_home": reparado["al_arco_home"],
                        "al_arco_away": reparado["al_arco_away"],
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

                log(
                    wid,
                    f"✅ al_arco {reparado['al_arco_home']}-{reparado['al_arco_away']} "
                    f"| penales {reparado['penales_home']}-{reparado['penales_away']} "
                    f"| cambio_al_arco={'sí' if cambio_al_arco else 'no'} "
                    f"| cambio_penales={'sí' if cambio_penales else 'no'}"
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


# =========================
# REPORTE
# =========================
def guardar_reporte(resultados: List[Dict[str, Any]]) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = f"reporte_reparacion_al_arco_penales_{ts}.txt"

    total = len(resultados)
    con_al_arco = sum(
        1 for r in resultados if (r["al_arco_home"] > 0 or r["al_arco_away"] > 0)
    )
    con_penales = sum(
        1 for r in resultados if (r["penales_home"] > 0 or r["penales_away"] > 0)
    )

    lineas = [
        "REPORTE REPARACION AL_ARCO Y PENALES",
        f"Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Total partidos procesados: {total}",
        f"Partidos con al_arco recuperado: {con_al_arco}",
        f"Partidos con penales recuperados: {con_penales}",
        "",
        "MUESTRA:",
    ]

    muestra = resultados[:80]
    for r in muestra:
        lineas.append(
            f"{r['match_id']} | {r['fecha_iso']} | {r['liga']} | "
            f"{r['local']} vs {r['visitante']} | "
            f"al_arco {r['antes_al_arco_home']}-{r['antes_al_arco_away']} -> "
            f"{r['al_arco_home']}-{r['al_arco_away']} | "
            f"penales {r['antes_penales_home']}-{r['antes_penales_away']} -> "
            f"{r['penales_home']}-{r['penales_away']}"
        )

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas))

    return path


# =========================
# MAIN
# =========================
def main():
    print("=" * 70)
    print("🔧 REPARACION AL_ARCO Y PENALES")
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

    hilos = []
    print(f"\n📡 Reparando con {NUM_WORKERS} workers...")
    for i in range(1, NUM_WORKERS + 1):
        t = threading.Thread(
            target=worker,
            args=(i, cola, contador, total, resultados_globales),
            daemon=True,
        )
        hilos.append(t)
        t.start()
        time.sleep(1.3)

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
                SUM(CASE WHEN COALESCE(al_arco_home,0)>0 OR COALESCE(al_arco_away,0)>0 THEN 1 ELSE 0 END) AS con_al_arco,
                SUM(CASE WHEN COALESCE(penales_home,0)>0 OR COALESCE(penales_away,0)>0 THEN 1 ELSE 0 END) AS con_penales
            FROM {TABLE_NAME}
            """
        ).fetchone()
    finally:
        conn_end.close()

    print("\n" + "=" * 70)
    print("✅ REPARACION COMPLETADA")
    print(f"   Total partidos en tabla: {resumen[0]:,}")
    print(f"   Partidos con al_arco > 0: {resumen[1]:,}")
    print(f"   Partidos con penales > 0: {resumen[2]:,}")
    print(f"   Reporte: {reporte}")
    print("=" * 70)


if __name__ == "__main__":
    main()