"""
auditar_corners_v1.py

Audita la calidad de corners en `partidos_historicos` antes de meterlos al motor final.

Qué revisa:
- cobertura de corners por partido
- % de partidos con corners > 0
- promedio total de corners por liga
- % Over 8.5 corners por liga
- valores sospechosos (todo 0, promedios muy bajos, outliers)
- muestra de partidos raros

Salidas:
- AUDITORIA_CORNERS_V1.txt
- auditoria_corners_por_liga.csv
- auditoria_corners_partidos_sospechosos.csv
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

OUT_TXT = "AUDITORIA_CORNERS_V1.txt"
OUT_LIGAS = "auditoria_corners_por_liga.csv"
OUT_SOS = "auditoria_corners_partidos_sospechosos.csv"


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
        exists = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            conn, params=(TABLE_NAME,)
        )
        if exists.empty:
            raise SystemExit(f"❌ No existe la tabla `{TABLE_NAME}`.")
        df = pd.read_sql_query(f"SELECT * FROM {TABLE_NAME}", conn)
        if df.empty:
            raise SystemExit(f"❌ La tabla `{TABLE_NAME}` está vacía.")
        return df
    finally:
        conn.close()


def main() -> None:
    df = cargar()
    df = parse_fecha(df)

    for c in ["match_id", "liga", "season", "local", "visitante", "corners_home", "corners_away"]:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta columna `{c}`.")

    df = df.drop_duplicates(subset=["match_id"], keep="last").copy()
    df["corners_home"] = pd.to_numeric(df["corners_home"], errors="coerce").fillna(0)
    df["corners_away"] = pd.to_numeric(df["corners_away"], errors="coerce").fillna(0)
    df["total_corners"] = df["corners_home"] + df["corners_away"]
    df["season_key"] = df["season"].map(season_key)

    # misma lógica del laboratorio: últimas 3 temporadas por liga
    base = df[df["season_key"] > 0].copy()
    partes = []
    for liga, sub in base.groupby("liga"):
        seasons = sorted(sub["season_key"].dropna().unique().tolist(), reverse=True)
        keep = set(seasons[:3])
        partes.append(sub[sub["season_key"].isin(keep)].copy())
    base = pd.concat(partes, ignore_index=True) if partes else base.iloc[0:0].copy()

    # resumen por liga
    liga_rows = []
    for liga, sub in base.groupby("liga"):
        muestra = len(sub)
        pct_nonzero = float((sub["total_corners"] > 0).mean())
        pct_home_zero = float((sub["corners_home"] == 0).mean())
        pct_away_zero = float((sub["corners_away"] == 0).mean())
        pct_both_zero = float(((sub["corners_home"] == 0) & (sub["corners_away"] == 0)).mean())
        avg_total = float(sub["total_corners"].mean())
        med_total = float(sub["total_corners"].median())
        p_over85 = float((sub["total_corners"] > 8.5).mean())
        max_total = float(sub["total_corners"].max())
        min_total = float(sub["total_corners"].min())

        flag = []
        if pct_nonzero < 0.80:
            flag.append("cobertura_baja")
        if avg_total < 6.0:
            flag.append("promedio_bajo")
        if p_over85 < 0.30:
            flag.append("over85_raro")
        if pct_both_zero > 0.15:
            flag.append("muchos_0_0")

        liga_rows.append({
            "liga": liga,
            "muestra": muestra,
            "pct_partidos_con_corners": round(pct_nonzero, 4),
            "pct_home_zero": round(pct_home_zero, 4),
            "pct_away_zero": round(pct_away_zero, 4),
            "pct_both_zero": round(pct_both_zero, 4),
            "prom_total_corners": round(avg_total, 3),
            "mediana_total_corners": round(med_total, 3),
            "over_8_5": round(p_over85, 4),
            "min_total": round(min_total, 2),
            "max_total": round(max_total, 2),
            "flags": ",".join(flag) if flag else "ok",
        })

    ligas = pd.DataFrame(liga_rows).sort_values(["flags", "prom_total_corners", "over_8_5"], ascending=[False, True, True])
    ligas.to_csv(OUT_LIGAS, index=False, encoding="utf-8-sig")

    # partidos sospechosos
    sospechosos = base[
        ((base["corners_home"] == 0) & (base["corners_away"] == 0)) |
        (base["total_corners"] <= 1) |
        (base["total_corners"] >= 18)
    ][[
        "match_id", "fecha_iso", "liga", "season", "local", "visitante",
        "corners_home", "corners_away", "total_corners"
    ]].copy()

    sospechosos = sospechosos.sort_values(["liga", "total_corners", "fecha_iso"], ascending=[True, True, True])
    sospechosos.to_csv(OUT_SOS, index=False, encoding="utf-8-sig")

    total = len(base)
    both_zero = int(((base["corners_home"] == 0) & (base["corners_away"] == 0)).sum())
    over85 = float((base["total_corners"] > 8.5).mean())
    prom = float(base["total_corners"].mean())

    txt = []
    txt.append("AUDITORIA CORNERS V1")
    txt.append("=" * 72)
    txt.append(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    txt.append(f"Partidos auditados (últimas 3 temporadas por liga): {total:,}")
    txt.append(f"Promedio global total_corners: {prom:.2f}")
    txt.append(f"Over 8.5 global: {over85:.2%}")
    txt.append(f"Partidos con corners 0-0: {both_zero:,} ({both_zero/max(total,1):.2%})")
    txt.append("")
    txt.append("Ligas con banderas:")
    bad = ligas[ligas["flags"] != "ok"]
    if bad.empty:
        txt.append("- No se detectaron banderas claras.")
    else:
        for _, r in bad.iterrows():
            txt.append(
                f"- {r['liga']} | muestra={int(r['muestra'])} | prom={r['prom_total_corners']:.2f} | "
                f"over8.5={r['over_8_5']:.2%} | both_zero={r['pct_both_zero']:.2%} | flags={r['flags']}"
            )

    txt.append("")
    txt.append(f"Archivo ligas: {OUT_LIGAS}")
    txt.append(f"Archivo sospechosos: {OUT_SOS}")

    Path(OUT_TXT).write_text("\n".join(txt), encoding="utf-8")

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Partidos auditados: {total:,}")
    print(f"Promedio global total_corners: {prom:.2f}")
    print(f"Over 8.5 global: {over85:.2%}")
    print(f"Partidos con 0-0 corners: {both_zero:,}")
    print(f"Reporte: {OUT_TXT}")
    print(f"CSV ligas: {OUT_LIGAS}")
    print(f"CSV sospechosos: {OUT_SOS}")


if __name__ == "__main__":
    main()
