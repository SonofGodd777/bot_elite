"""
laboratorio_tarjetas_partido_v1.py

Analiza tarjetas por partido usando:
- partidos_historicos
- jugadores_partido_detalle_v3

Salidas:
- tendencias_tarjetas_partido.txt
- tarjetas_partido_resumen.csv
- BITACORA_LABORATORIO_TARJETAS_PARTIDO.md

Qué estudia:
- amarillas local
- amarillas visitante
- total amarillas
- roja sí/no
- partido caliente sí/no
- ambos equipos ven amarilla sí/no

Definición inicial de partido caliente:
- total_amarillas >= 5 OR rojas_total >= 1
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import List, Tuple

import pandas as pd

DB_PATH = "bot_elite.db"
PARTIDOS_TABLE = "partidos_historicos"
JUG_TABLE = "jugadores_partido_detalle_v3"

OUT_TXT = "tendencias_tarjetas_partido.txt"
OUT_CSV = "tarjetas_partido_resumen.csv"
OUT_BIT = "BITACORA_LABORATORIO_TARJETAS_PARTIDO.md"

MIN_MUESTRA = 10
MIN_MUESTRA_CORTA = 8


def clasificar_porcentaje(p: float, muestra: int) -> Tuple[str, str]:
    if muestra < MIN_MUESTRA_CORTA:
        return "", "descartado"
    suf = " (muestra corta)" if muestra < MIN_MUESTRA else ""
    if p >= 0.75:
        return "ORO" + suf, ""
    if p >= 0.65:
        return "PLATA" + suf, ""
    if p >= 0.55:
        return "BRONCE" + suf, ""
    return "", "descartado"


def cargar_tablas() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"❌ No existe {DB_PATH}.")

    conn = sqlite3.connect(DB_PATH)
    try:
        names = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN (?, ?)",
            conn,
            params=(PARTIDOS_TABLE, JUG_TABLE),
        )["name"].tolist()

        if PARTIDOS_TABLE not in names:
            raise SystemExit(f"❌ No existe la tabla `{PARTIDOS_TABLE}`.")
        if JUG_TABLE not in names:
            raise SystemExit(f"❌ No existe la tabla `{JUG_TABLE}`.")

        partidos = pd.read_sql_query(
            f"""
            SELECT
                match_id,
                COALESCE(fecha_iso, '') AS fecha_iso,
                COALESCE(liga, '') AS liga,
                COALESCE(season, '') AS season,
                COALESCE(local, '') AS local,
                COALESCE(visitante, '') AS visitante
            FROM {PARTIDOS_TABLE}
            """,
            conn,
        )

        jugadores = pd.read_sql_query(
            f"""
            SELECT
                match_id,
                side,
                player_id,
                team_id,
                equipo,
                amarillas,
                rojas
            FROM {JUG_TABLE}
            """,
            conn,
        )
        return partidos, jugadores
    finally:
        conn.close()


def construir_base(partidos: pd.DataFrame, jugadores: pd.DataFrame) -> pd.DataFrame:
    j = jugadores.copy()
    for c in ["amarillas", "rojas", "player_id", "team_id"]:
        j[c] = pd.to_numeric(j[c], errors="coerce").fillna(0)

    agg = (
        j.groupby(["match_id", "side"], as_index=False)
        .agg(
            amarillas_side=("amarillas", "sum"),
            rojas_side=("rojas", "sum"),
            jugadores_con_amarilla=("amarillas", lambda s: int((s > 0).sum())),
            jugadores_con_roja=("rojas", lambda s: int((s > 0).sum())),
        )
    )

    home = agg[agg["side"] == "home"].copy().drop(columns=["side"])
    away = agg[agg["side"] == "away"].copy().drop(columns=["side"])

    home = home.rename(columns={
        "amarillas_side": "amarillas_local",
        "rojas_side": "rojas_local",
        "jugadores_con_amarilla": "jugadores_amarilla_local",
        "jugadores_con_roja": "jugadores_roja_local",
    })
    away = away.rename(columns={
        "amarillas_side": "amarillas_visitante",
        "rojas_side": "rojas_visitante",
        "jugadores_con_amarilla": "jugadores_amarilla_visitante",
        "jugadores_con_roja": "jugadores_roja_visitante",
    })

    base = partidos.merge(home, on="match_id", how="left").merge(away, on="match_id", how="left")

    fill_cols = [
        "amarillas_local", "rojas_local", "jugadores_amarilla_local", "jugadores_roja_local",
        "amarillas_visitante", "rojas_visitante", "jugadores_amarilla_visitante", "jugadores_roja_visitante",
    ]
    for c in fill_cols:
        base[c] = pd.to_numeric(base[c], errors="coerce").fillna(0)

    base["total_amarillas"] = base["amarillas_local"] + base["amarillas_visitante"]
    base["total_rojas"] = base["rojas_local"] + base["rojas_visitante"]

    base["ambos_equipos_amarilla"] = ((base["amarillas_local"] > 0) & (base["amarillas_visitante"] > 0)).astype(int)
    base["roja_si"] = (base["total_rojas"] > 0).astype(int)
    base["partido_caliente"] = ((base["total_amarillas"] >= 5) | (base["total_rojas"] >= 1)).astype(int)

    base["over_3_5_amarillas"] = (base["total_amarillas"] > 3.5).astype(int)
    base["over_4_5_amarillas"] = (base["total_amarillas"] > 4.5).astype(int)
    base["over_5_5_amarillas"] = (base["total_amarillas"] > 5.5).astype(int)

    base["local_2_mas"] = (base["amarillas_local"] >= 2).astype(int)
    base["visitante_2_mas"] = (base["amarillas_visitante"] >= 2).astype(int)

    return base


def escribir_resumen_csv(base: pd.DataFrame) -> None:
    cols = [
        "match_id", "fecha_iso", "liga", "season", "local", "visitante",
        "amarillas_local", "amarillas_visitante", "total_amarillas",
        "rojas_local", "rojas_visitante", "total_rojas",
        "ambos_equipos_amarilla", "roja_si", "partido_caliente",
    ]
    base[cols].to_csv(OUT_CSV, index=False, encoding="utf-8-sig")


def construir_tendencias(base: pd.DataFrame) -> List[str]:
    lines: List[str] = []

    for liga, sub in base.groupby("liga"):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        lines.append(f"\n### {liga} | muestra={muestra}\n")

        mercados = [
            ("Over 3.5 amarillas", float(sub["over_3_5_amarillas"].mean())),
            ("Over 4.5 amarillas", float(sub["over_4_5_amarillas"].mean())),
            ("Over 5.5 amarillas", float(sub["over_5_5_amarillas"].mean())),
            ("Ambos equipos ven amarilla", float(sub["ambos_equipos_amarilla"].mean())),
            ("Local 2+ amarillas", float(sub["local_2_mas"].mean())),
            ("Visitante 2+ amarillas", float(sub["visitante_2_mas"].mean())),
            ("Partido caliente", float(sub["partido_caliente"].mean())),
        ]

        for nombre, p in mercados:
            cat, _ = clasificar_porcentaje(p, muestra)
            if cat:
                lines.append(f"- {nombre}: {p:.2%} | categoría={cat}")

        roja_p = float(sub["roja_si"].mean())
        lines.append(f"- Arriesgada - Roja sí: {roja_p:.2%} | categoría=ARRIESGADA")

        prom_total = float(sub["total_amarillas"].mean())
        prom_local = float(sub["amarillas_local"].mean())
        prom_visit = float(sub["amarillas_visitante"].mean())
        lines.append(f"- Promedio amarillas total: {prom_total:.2f}")
        lines.append(f"- Promedio amarillas local: {prom_local:.2f}")
        lines.append(f"- Promedio amarillas visitante: {prom_visit:.2f}")

    if not lines:
        lines = ["No salieron tendencias con la muestra mínima.\n"]

    return lines


def escribir_bitacora(base: pd.DataFrame) -> None:
    txt = f"""# Bitácora Laboratorio Tarjetas Partido v1

## Fuente
- SQLite: `{DB_PATH}`
- Tabla partidos: `{PARTIDOS_TABLE}`
- Tabla jugadores: `{JUG_TABLE}`

## Resumen
- Partidos analizados: {len(base):,}
- Partidos con al menos una amarilla: {int((base['total_amarillas'] > 0).sum()):,}
- Partidos con roja: {int((base['total_rojas'] > 0).sum()):,}

## Definición inicial
- Partido caliente = total amarillas >= 5 OR roja >= 1

## Salidas
- `{OUT_TXT}`
- `{OUT_CSV}`
"""
    Path(OUT_BIT).write_text(txt, encoding="utf-8")


def main() -> None:
    partidos, jugadores = cargar_tablas()
    base = construir_base(partidos, jugadores)

    escribir_resumen_csv(base)
    Path(OUT_TXT).write_text("\n".join(construir_tendencias(base)), encoding="utf-8")
    escribir_bitacora(base)

    print(f"Fuente partidos: SQLite: {DB_PATH}::{PARTIDOS_TABLE}")
    print(f"Fuente jugadores: SQLite: {DB_PATH}::{JUG_TABLE}")
    print(f"Partidos analizados: {len(base):,}")
    print(f"Archivo tendencias: {OUT_TXT}")
    print(f"Archivo resumen CSV: {OUT_CSV}")
    print(f"Bitácora: {OUT_BIT}")


if __name__ == "__main__":
    main()
