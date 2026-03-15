"""
listar_ligas_sospechosas_corners_v1.py

Lista las ligas exactas sospechosas para corners usando la base actual.

Salidas:
- ligas_sospechosas_corners.csv
- ligas_sospechosas_corners.txt

Criterios de sospecha:
- prom_total_corners < 6.0
- over_8_5 < 0.30
- pct_both_zero > 0.15
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

OUT_CSV = "ligas_sospechosas_corners.csv"
OUT_TXT = "ligas_sospechosas_corners.txt"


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

    rows = []
    for liga, sub in base.groupby("liga"):
        muestra = len(sub)
        prom_total = float(sub["total_corners"].mean())
        over85 = float((sub["total_corners"] > 8.5).mean())
        both_zero = float(((sub["corners_home"] == 0) & (sub["corners_away"] == 0)).mean())
        flags = []
        if prom_total < 6.0:
            flags.append("prom_bajo")
        if over85 < 0.30:
            flags.append("over85_bajo")
        if both_zero > 0.15:
            flags.append("muchos_0_0")
        rows.append({
            "liga": liga,
            "muestra": muestra,
            "prom_total_corners": round(prom_total, 3),
            "over_8_5": round(over85, 4),
            "pct_both_zero": round(both_zero, 4),
            "flags": ",".join(flags) if flags else "ok",
        })

    ligas = pd.DataFrame(rows).sort_values(
        ["flags", "prom_total_corners", "over_8_5", "pct_both_zero"],
        ascending=[False, True, True, False]
    )

    sospechosas = ligas[ligas["flags"] != "ok"].copy()
    sospechosas.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    lines = ["LIGAS SOSPECHOSAS CORNERS V1", "=" * 72]
    if sospechosas.empty:
        lines.append("No salieron ligas sospechosas.")
    else:
        for _, r in sospechosas.iterrows():
            lines.append(
                f"- {r['liga']} | muestra={int(r['muestra'])} | prom={r['prom_total_corners']:.2f} | "
                f"over8.5={r['over_8_5']:.2%} | both_zero={r['pct_both_zero']:.2%} | flags={r['flags']}"
            )
    Path(OUT_TXT).write_text("\n".join(lines), encoding="utf-8")

    print(f"Partidos base: {len(base):,}")
    print(f"Ligas sospechosas: {len(sospechosas):,}")
    print(f"CSV: {OUT_CSV}")
    print(f"TXT: {OUT_TXT}")


if __name__ == "__main__":
    main()
