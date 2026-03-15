from pathlib import Path

code = r'''"""
recalcular_corners_sin_concacaf_v1.py

Recalcula auditoría de corners excluyendo ligas sospechosas de CONCACAF
solo para el mercado de corners.

Salidas:
- AUDITORIA_CORNERS_SIN_CONCACAF_V1.txt
- auditoria_corners_sin_concacaf_por_liga.csv
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

OUT_TXT = "AUDITORIA_CORNERS_SIN_CONCACAF_V1.txt"
OUT_CSV = "auditoria_corners_sin_concacaf_por_liga.csv"


EXCLUDE_PATTERNS = [
    "concacaf",
    "world cup qualif",
    "world cup qualification",
    "qualification",
]


def parse_fecha(df: pd.DataFrame) -> pd.DataFrame:
    if "fecha_iso" in df.columns:
        dt = pd.to_datetime(df["fecha_iso"], errors="coerce")
        if dt.notna().sum() > 0:
            df["fecha_dt"] = dt
            return df
    if "fecha" in df.columns:
        num = pd.to_numeric(df["fecha"], errors="coerce")
        if num.notna().sum() > 0:
            dt = pd.to_datetime(num, unit="s", errors="coerce")
            if dt.notna().sum() > 0:
                df["fecha_dt"] = dt
                return df
        dt = pd.to_datetime(df["fecha"], errors="coerce")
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


def cargar() -> pd.DataFrame:
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"❌ No existe {DB_PATH}.")
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query(f"SELECT * FROM {TABLE_NAME}", conn)
        if df.empty:
            raise SystemExit(f"❌ La tabla `{TABLE_NAME}` está vacía.")
        return df
    finally:
        conn.close()


def is_excluded_liga(liga: str) -> bool:
    t = str(liga).lower()
    return any(p in t for p in EXCLUDE_PATTERNS)


def main() -> None:
    df = cargar()
    df = parse_fecha(df)

    for c in ["match_id", "liga", "season", "corners_home", "corners_away"]:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta columna `{c}`.")

    df = df.drop_duplicates(subset=["match_id"], keep="last").copy()
    df["corners_home"] = pd.to_numeric(df["corners_home"], errors="coerce").fillna(0)
    df["corners_away"] = pd.to_numeric(df["corners_away"], errors="coerce").fillna(0)
    df["total_corners"] = df["corners_home"] + df["corners_away"]
    df["season_key"] = df["season"].map(season_key)

    base = df[df["season_key"] > 0].copy()

    partes = []
    for liga, sub in base.groupby("liga"):
        seasons = sorted(sub["season_key"].dropna().unique().tolist(), reverse=True)
        keep = set(seasons[:3])
        partes.append(sub[sub["season_key"].isin(keep)].copy())
    base = pd.concat(partes, ignore_index=True) if partes else base.iloc[0:0].copy()

    total_original = len(base)
    excluidas = base["liga"].apply(is_excluded_liga)
    excluidas_count = int(excluidas.sum())

    filtrada = base[~excluidas].copy()

    rows = []
    for liga, sub in filtrada.groupby("liga"):
        rows.append({
            "liga": liga,
            "muestra": len(sub),
            "prom_total_corners": round(float(sub["total_corners"].mean()), 3),
            "mediana_total_corners": round(float(sub["total_corners"].median()), 3),
            "over_8_5": round(float((sub["total_corners"] > 8.5).mean()), 4),
            "pct_both_zero": round(float(((sub["corners_home"] == 0) & (sub["corners_away"] == 0)).mean()), 4),
        })

    ligas = pd.DataFrame(rows).sort_values(["prom_total_corners", "over_8_5"], ascending=[False, False])
    ligas.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    total_filtrada = len(filtrada)
    prom = float(filtrada["total_corners"].mean()) if total_filtrada else 0.0
    over85 = float((filtrada["total_corners"] > 8.5).mean()) if total_filtrada else 0.0
    both_zero = int(((filtrada["corners_home"] == 0) & (filtrada["corners_away"] == 0)).sum())

    txt = []
    txt.append("AUDITORIA CORNERS SIN CONCACAF V1")
    txt.append("=" * 72)
    txt.append(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    txt.append(f"Partidos base original: {total_original:,}")
    txt.append(f"Partidos excluidos por CONCACAF sospechoso: {excluidas_count:,}")
    txt.append(f"Partidos usados finales: {total_filtrada:,}")
    txt.append(f"Promedio global total_corners: {prom:.2f}")
    txt.append(f"Over 8.5 global: {over85:.2%}")
    txt.append(f"Partidos con corners 0-0: {both_zero:,}")
    txt.append("")
    txt.append(f"CSV ligas: {OUT_CSV}")

    Path(OUT_TXT).write_text("\\n".join(txt), encoding="utf-8")

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Partidos base original: {total_original:,}")
    print(f"Partidos excluidos por CONCACAF sospechoso: {excluidas_count:,}")
    print(f"Partidos usados finales: {total_filtrada:,}")
    print(f"Promedio global total_corners: {prom:.2f}")
    print(f"Over 8.5 global: {over85:.2%}")
    print(f"Partidos con corners 0-0: {both_zero:,}")
    print(f"Reporte: {OUT_TXT}")
    print(f"CSV ligas: {OUT_CSV}")


if __name__ == "__main__":
    main()
'''
Path('/mnt/data/recalcular_corners_sin_concacaf_v1.py').write_text(code, encoding='utf-8')
print("Wrote /mnt/data/recalcular_corners_sin_concacaf_v1.py")