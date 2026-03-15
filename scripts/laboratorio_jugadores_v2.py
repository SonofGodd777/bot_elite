"""
laboratorio_jugadores_v2.py

Usa `jugadores_partido_detalle_v3` como fuente robusta.
Mejoras:
- agrupa por player_id + team_id
- filtros por posición
- filtros por minutos promedio
- filtros por promedio real del mercado
- separa mejor disparos, al arco y amarillas
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import List, Tuple

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "jugadores_partido_detalle_v3"

OUT_DISP = "tendencias_jugadores_disparos.txt"
OUT_ARCO = "tendencias_jugadores_al_arco.txt"
OUT_AMAR = "tendencias_jugadores_amarillas.txt"
OUT_BIT = "BITACORA_LABORATORIO_JUGADORES.md"

MIN_MUESTRA = 10
MIN_MUESTRA_CORTA = 8

POS_ATAQUE = {"F", "M"}
POS_AMARILLAS = {"D", "M", "F"}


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


def cargar() -> pd.DataFrame:
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"❌ No existe {DB_PATH}.")
    conn = sqlite3.connect(DB_PATH)
    try:
        exists = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            conn,
            params=(TABLE_NAME,),
        )
        if exists.empty:
            raise SystemExit(f"❌ No existe la tabla `{TABLE_NAME}`.")
        df = pd.read_sql_query(f"SELECT * FROM {TABLE_NAME}", conn)
        if df.empty:
            raise SystemExit(f"❌ La tabla `{TABLE_NAME}` está vacía.")
        return df
    finally:
        conn.close()


def normalizar(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    needed = ["match_id", "player_id", "team_id", "equipo", "jugador", "position"]
    for c in needed:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta la columna `{c}`.")

    for c in ["disparos", "al_arco", "tiros_fuera", "amarillas", "rojas", "rating", "minutos", "titular"]:
        if c not in df.columns:
            df[c] = 0

    for c in ["player_id", "team_id", "disparos", "al_arco", "tiros_fuera", "amarillas", "rojas", "rating", "minutos", "titular"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    df = df[df["jugador"].astype(str).str.strip() != ""].copy()
    df = df[df["player_id"] > 0].copy()
    df = df[df["team_id"] > 0].copy()
    df = df.drop_duplicates(subset=["match_id", "player_id", "team_id"], keep="last")
    return df


def key_label(sub: pd.DataFrame) -> str:
    row = sub.iloc[0]
    return f"{row['jugador']} | {row['equipo']} | player_id={int(row['player_id'])} | team_id={int(row['team_id'])}"


def generar_bloques_disparos(df: pd.DataFrame) -> List[str]:
    lines: List[str] = []
    df = df[df["position"].isin(POS_ATAQUE)].copy()
    df = df[df["minutos"] >= 20].copy()

    for (_, _), sub in df.groupby(["player_id", "team_id"]):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        prom_disp = float(sub["disparos"].mean())
        prom_arco = float(sub["al_arco"].mean())
        prom_min = float(sub["minutos"].mean())
        prom_rating = float(sub["rating"].mean())

        if prom_disp < 0.8 or prom_min < 35:
            continue

        bloque = [
            f"\n## {key_label(sub)} | muestra={muestra} | prom_disparos={prom_disp:.2f} | prom_arco={prom_arco:.2f} | prom_minutos={prom_min:.1f} | prom_rating={prom_rating:.2f}"
        ]

        tuvo = False
        for nombre, thr in [("1+", 1), ("2+", 2), ("3+", 3)]:
            p = float((sub["disparos"] >= thr).mean())
            cat, _ = clasificar_porcentaje(p, muestra)
            if cat:
                tuvo = True
                bloque.append(f"- Disparos {nombre}: {p:.2%} | categoría={cat}")

        if tuvo:
            lines.extend(bloque)

    if not lines:
        lines = ["No salieron tendencias de disparos con los filtros de calidad.\n"]
    return lines


def generar_bloques_arco(df: pd.DataFrame) -> List[str]:
    lines: List[str] = []
    df = df[df["position"].isin(POS_ATAQUE)].copy()
    df = df[df["minutos"] >= 20].copy()

    for (_, _), sub in df.groupby(["player_id", "team_id"]):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        prom_arco = float(sub["al_arco"].mean())
        prom_disp = float(sub["disparos"].mean())
        prom_min = float(sub["minutos"].mean())

        if prom_arco < 0.35 or prom_disp < 0.8 or prom_min < 35:
            continue

        bloque = [
            f"\n## {key_label(sub)} | muestra={muestra} | prom_al_arco={prom_arco:.2f} | prom_disparos={prom_disp:.2f} | prom_minutos={prom_min:.1f}"
        ]

        tuvo = False
        for nombre, thr in [("1+", 1), ("2+", 2)]:
            p = float((sub["al_arco"] >= thr).mean())
            cat, _ = clasificar_porcentaje(p, muestra)
            if cat:
                tuvo = True
                bloque.append(f"- Al arco {nombre}: {p:.2%} | categoría={cat}")

        if tuvo:
            lines.extend(bloque)

    if not lines:
        lines = ["No salieron tendencias de al arco con los filtros de calidad.\n"]
    return lines


def generar_bloques_amarillas(df: pd.DataFrame) -> List[str]:
    lines: List[str] = []
    df = df[df["position"].isin(POS_AMARILLAS)].copy()
    df = df[df["minutos"] >= 30].copy()

    for (_, _), sub in df.groupby(["player_id", "team_id"]):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        prom_amar = float(sub["amarillas"].mean())
        prom_min = float(sub["minutos"].mean())

        if prom_amar < 0.18 or prom_min < 45:
            continue

        p1 = float((sub["amarillas"] >= 1).mean())
        p2 = float((sub["amarillas"] >= 2).mean())
        cat1, _ = clasificar_porcentaje(p1, muestra)

        if not cat1 and p1 < 0.30:
            continue

        lines.append(
            f"\n## {key_label(sub)} | muestra={muestra} | prom_amarillas={prom_amar:.2f} | prom_minutos={prom_min:.1f}"
        )
        if cat1:
            lines.append(f"- Amarilla Sí: {p1:.2%} | categoría={cat1}")
        lines.append(f"- 2+ Amarillas: {p2:.2%} | categoría=ARRIESGADA")

    if not lines:
        lines = ["No salieron tendencias de amarillas con los filtros de calidad.\n"]
    return lines


def bitacora(total_rows: int, total_jugadores: int) -> str:
    return f"""# Bitácora Laboratorio Jugadores v2

## Fuente
- SQLite: `{DB_PATH}`
- Tabla: `{TABLE_NAME}`

## Resumen
- Filas cargadas: {total_rows:,}
- player_id + team_id únicos: {total_jugadores:,}

## Claves robustas
- player_id
- team_id

## Salidas
- `{OUT_DISP}`
- `{OUT_ARCO}`
- `{OUT_AMAR}`
"""


def main() -> None:
    df_raw = cargar()
    df = normalizar(df_raw)

    total_rows = len(df)
    total_jugadores = df.groupby(["player_id", "team_id"]).ngroups

    bloques_disp = generar_bloques_disparos(df)
    bloques_arco = generar_bloques_arco(df)
    bloques_amar = generar_bloques_amarillas(df)

    Path(OUT_DISP).write_text("\n".join(bloques_disp), encoding="utf-8")
    Path(OUT_ARCO).write_text("\n".join(bloques_arco), encoding="utf-8")
    Path(OUT_AMAR).write_text("\n".join(bloques_amar), encoding="utf-8")
    Path(OUT_BIT).write_text(bitacora(total_rows, total_jugadores), encoding="utf-8")

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Filas cargadas: {total_rows:,}")
    print(f"player_id + team_id únicos: {total_jugadores:,}")
    print(f"Archivo disparos: {OUT_DISP}")
    print(f"Archivo al arco: {OUT_ARCO}")
    print(f"Archivo amarillas: {OUT_AMAR}")
    print(f"Bitácora: {OUT_BIT}")


if __name__ == "__main__":
    main()
