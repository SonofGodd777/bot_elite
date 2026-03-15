"""
Reconstruye backtest_tendencias desde la base histórica grande,
no solo desde bet_tracking.

Fuente principal:
- tabla `partidos_historicos` para mercados de partido
- `data/stats_jugadores_total.csv` para disparos al arco de jugador

Objetivo:
- dejar al bot con tendencias activas reales por liga/mercado
- usando últimas 3 temporadas por liga
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable

import pandas as pd


ROOT_DIR = Path(__file__).resolve().parents[1]
DB_PATH = ROOT_DIR / "bot_elite.db"
OUT_DIR = ROOT_DIR / "salidas" / "tendencias"
PARTIDOS_TABLE = "partidos_historicos"
PLAYER_CSV = ROOT_DIR / "data" / "stats_jugadores_total.csv"

MIN_MUESTRA = 8
MIN_PLAYER_MUESTRA = 8


def nota_tendencia(precision_pct: float, total: int) -> str:
    if total < 5:
        base = f"⏳ POCOS DATOS ({total})"
    elif precision_pct >= 68:
        base = f"✅ CONFIABLE ({precision_pct:.0f}% | {total})"
    elif precision_pct >= 58:
        base = f"🟡 ACEPTABLE ({precision_pct:.0f}% | {total})"
    elif precision_pct >= 48:
        base = f"⚠️ NEUTRAL ({precision_pct:.0f}% | {total})"
    else:
        base = f"🔴 EVITAR ({precision_pct:.0f}% | {total})"
    return f"{base} | histórico 3 temporadas"


def parse_fecha(df: pd.DataFrame) -> pd.DataFrame:
    if "fecha_iso" in df.columns:
        dt = pd.to_datetime(df["fecha_iso"], errors="coerce")
        if dt.notna().sum() > 0:
            df["fecha_dt"] = dt
            return df
    if "fecha" in df.columns:
        dt = pd.to_datetime(df["fecha"], errors="coerce")
        if dt.notna().sum() > 0:
            df["fecha_dt"] = dt
            return df
    if "fecha_ts" in df.columns:
        dt = pd.to_datetime(pd.to_numeric(df["fecha_ts"], errors="coerce"), unit="s", errors="coerce")
        if dt.notna().sum() > 0:
            df["fecha_dt"] = dt
            return df
    df["fecha_dt"] = pd.NaT
    return df


def season_key(season: str) -> int:
    s = str(season or "").strip()
    if not s:
        return -1
    if "/" in s:
        left = s.split("/")[0].strip()
        if left.isdigit():
            y = int(left)
            return 2000 + y if y < 100 else y
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 4:
        return int(digits[:4])
    return -1


def cargar_partidos() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query(f"SELECT * FROM {PARTIDOS_TABLE}", conn)
    finally:
        conn.close()

    if df.empty:
        raise SystemExit("No hay partidos_historicos.")

    df = parse_fecha(df)
    df = df[df["fecha_dt"].notna()].copy()
    df["season_key"] = df["season"].map(season_key)
    df = df[df["season_key"] > 0].copy()

    num_cols = [
        "goles_home", "goles_away",
        "corners_home", "corners_away",
        "amarillas_home", "amarillas_away",
        "rojas_home", "rojas_away",
        "penales_home", "penales_away",
        "disparos_home", "disparos_away",
        "al_arco_home", "al_arco_away",
        "tiros_fuera_home", "tiros_fuera_away",
    ]
    for c in num_cols:
        if c not in df.columns:
            df[c] = 0
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    df["total_goles"] = df["goles_home"] + df["goles_away"]
    df["total_corners"] = df["corners_home"] + df["corners_away"]
    df["total_amarillas"] = df["amarillas_home"] + df["amarillas_away"]
    df["total_rojas"] = df["rojas_home"] + df["rojas_away"]
    df["total_penales"] = df["penales_home"] + df["penales_away"]
    df["total_disparos"] = df["disparos_home"] + df["disparos_away"]
    df["total_al_arco"] = df["al_arco_home"] + df["al_arco_away"]
    df["total_tiros_fuera"] = df["tiros_fuera_home"] + df["tiros_fuera_away"]
    df["btts_si"] = ((df["goles_home"] > 0) & (df["goles_away"] > 0)).astype(int)
    df["home_win"] = (df["goles_home"] > df["goles_away"]).astype(int)
    df["draw"] = (df["goles_home"] == df["goles_away"]).astype(int)
    df["away_win"] = (df["goles_home"] < df["goles_away"]).astype(int)
    return df


def filtrar_3_temporadas(df: pd.DataFrame) -> pd.DataFrame:
    partes = []
    for liga, sub in df.groupby("liga"):
        seasons = sorted(sub["season_key"].dropna().unique().tolist(), reverse=True)
        keep = set(seasons[:3])
        partes.append(sub[sub["season_key"].isin(keep)].copy())
    return pd.concat(partes, ignore_index=True) if partes else df.iloc[0:0].copy()


def add_row(rows: list[tuple], liga: str, mercado: str, total: int, aciertos: int):
    if total < MIN_MUESTRA:
        return
    precision = round(aciertos / total * 100, 1) if total else 0.0
    rows.append((liga, mercado, total, aciertos, precision, nota_tendencia(precision, total)))


def build_match_rows(df: pd.DataFrame) -> list[tuple]:
    rows: list[tuple] = []
    for liga, sub in df.groupby("liga"):
        total = int(len(sub))
        add_row(rows, liga, "Over 1.5 Goles", total, int((sub["total_goles"] > 1.5).sum()))
        add_row(rows, liga, "Over 2.5 Goles", total, int((sub["total_goles"] > 2.5).sum()))
        add_row(rows, liga, "Over 3.5 Goles", total, int((sub["total_goles"] > 3.5).sum()))
        add_row(rows, liga, "Under 2.5 Goles", total, int((sub["total_goles"] < 2.5).sum()))
        add_row(rows, liga, "Under 3.5 Goles", total, int((sub["total_goles"] < 3.5).sum()))
        btts_hits = int(sub["btts_si"].sum())
        add_row(rows, liga, "BTTS", total, btts_hits)
        add_row(rows, liga, "BTTS Sí", total, btts_hits)
        add_row(rows, liga, "Victoria Local", total, int(sub["home_win"].sum()))
        add_row(rows, liga, "Empate", total, int(sub["draw"].sum()))
        add_row(rows, liga, "Victoria Visitante", total, int(sub["away_win"].sum()))
        add_row(rows, liga, "Corners +7.5", total, int((sub["total_corners"] > 7.5).sum()))
        add_row(rows, liga, "Corners +8.5", total, int((sub["total_corners"] > 8.5).sum()))
        add_row(rows, liga, "Corners +9.5", total, int((sub["total_corners"] > 9.5).sum()))
        add_row(rows, liga, "Corners Over 7.5", total, int((sub["total_corners"] > 7.5).sum()))
        add_row(rows, liga, "Corners Over 8.5", total, int((sub["total_corners"] > 8.5).sum()))
        add_row(rows, liga, "Corners Over 9.5", total, int((sub["total_corners"] > 9.5).sum()))
        add_row(rows, liga, "Tarjetas Over 3.5", total, int((sub["total_amarillas"] > 3.5).sum()))
        add_row(rows, liga, "Disparos Over 20.5", total, int((sub["total_disparos"] > 20.5).sum()))
        add_row(rows, liga, "Al arco Over 7.5", total, int((sub["total_al_arco"] > 7.5).sum()))
        add_row(rows, liga, "Tiros fuera Over 8.5", total, int((sub["total_tiros_fuera"] > 8.5).sum()))
    return rows


def build_player_rows() -> list[tuple]:
    if not PLAYER_CSV.exists():
        return []

    df = pd.read_csv(PLAYER_CSV)
    rename = {
        "minutesPlayed": "minutos",
        "shotsOnTarget": "al_arco",
        "totalShots": "disparos_total",
    }
    for old, new in rename.items():
        if old in df.columns and new not in df.columns:
            df[new] = df[old]

    needed = {"liga", "jugador", "posicion", "minutos", "al_arco"}
    if not needed.issubset(df.columns):
        return []

    df["minutos"] = pd.to_numeric(df["minutos"], errors="coerce").fillna(0)
    df["al_arco"] = pd.to_numeric(df["al_arco"], errors="coerce").fillna(0)
    df["posicion"] = df["posicion"].fillna("")

    atacantes = df[df["posicion"].isin(["F", "M"])].copy()
    if atacantes.empty:
        return []

    grouped = (
        atacantes.groupby(["liga", "jugador"], as_index=False)
        .agg(
            muestra=("jugador", "size"),
            prom_minutos=("minutos", "mean"),
            freq_1_al_arco=("al_arco", lambda s: float((s >= 1).mean())),
            freq_2_al_arco=("al_arco", lambda s: float((s >= 2).mean())),
        )
    )
    grouped = grouped[(grouped["muestra"] >= MIN_PLAYER_MUESTRA) & (grouped["prom_minutos"] >= 35)].copy()

    rows: list[tuple] = []
    for liga, sub in grouped.groupby("liga"):
        total = int(sub["muestra"].sum())
        if total < MIN_MUESTRA:
            continue
        hits_05 = int(round((sub["freq_1_al_arco"] * sub["muestra"]).sum()))
        hits_15 = int(round((sub["freq_2_al_arco"] * sub["muestra"]).sum()))
        add_row(rows, liga, "Jugador +0.5 Disparos Arco", total, hits_05)
        add_row(rows, liga, "Jugador +1.5 Disparos Arco", total, hits_15)
    return rows


def save_rows(rows: Iterable[tuple]) -> int:
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM backtest_tendencias")
        cur.executemany(
            """
            INSERT INTO backtest_tendencias
            (liga, mercado, total, aciertos, precision_pct, nota, fecha_actualizado)
            VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            list(rows),
        )
        conn.commit()
        return cur.execute("SELECT COUNT(*) FROM backtest_tendencias").fetchone()[0]
    finally:
        conn.close()


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = filtrar_3_temporadas(cargar_partidos())
    rows = build_match_rows(df)
    rows.extend(build_player_rows())
    total_rows = save_rows(rows)
    print(f"Tendencias activas reconstruidas: {total_rows}")
    print(f"Ligas históricas usadas: {df['liga'].nunique()}")
    print(f"Partidos históricos usados: {len(df)}")


if __name__ == "__main__":
    main()
