"""
laboratorio_jugadores_v1.py

Usa la tabla SQLite `jugadores_partido_detalle` para generar tendencias por jugador.

Salidas:
- tendencias_jugadores_disparos.txt
- tendencias_jugadores_al_arco.txt
- tendencias_jugadores_amarillas.txt
- BITACORA_LABORATORIO_JUGADORES.md
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import List, Tuple

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "jugadores_partido_detalle"

OUT_DISP = "tendencias_jugadores_disparos.txt"
OUT_ARCO = "tendencias_jugadores_al_arco.txt"
OUT_AMAR = "tendencias_jugadores_amarillas.txt"
OUT_BIT = "BITACORA_LABORATORIO_JUGADORES.md"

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
    needed = ["match_id", "liga", "season", "equipo", "jugador"]
    for c in needed:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta la columna `{c}`.")

    for c in ["disparos", "al_arco", "tiros_fuera", "amarillas", "rojas", "rating", "minutos", "titular"]:
        if c not in df.columns:
            df[c] = 0

    for c in ["disparos", "al_arco", "tiros_fuera", "amarillas", "rojas", "rating", "minutos", "titular"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    df = df[df["jugador"].astype(str).str.strip() != ""].copy()
    df = df.drop_duplicates(subset=["match_id", "equipo", "jugador"], keep="last")
    return df


def generar_bloques(df: pd.DataFrame, metrica_col: str, etiqueta: str, umbrales: List[Tuple[str, float]]) -> List[str]:
    lines: List[str] = []
    for (jugador, equipo), sub in df.groupby(["jugador", "equipo"]):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        prom = float(sub[metrica_col].mean())
        prom_min = float(sub["minutos"].mean())
        prom_rating = float(sub["rating"].mean())

        tuvo_alguna = False
        bloque = [
            f"\n## {jugador} | {equipo} | muestra={muestra} | "
            f"prom_{metrica_col}={prom:.2f} | prom_minutos={prom_min:.1f} | prom_rating={prom_rating:.2f}"
        ]

        for nombre, threshold in umbrales:
            p = float((sub[metrica_col] >= threshold).mean())
            cat, _ = clasificar_porcentaje(p, muestra)
            if cat:
                tuvo_alguna = True
                bloque.append(f"- {etiqueta} {nombre}: {p:.2%} | categoría={cat}")

        bloque.append(f"- Promedio {etiqueta.lower()}: {prom:.2f}")

        if tuvo_alguna or prom > 0:
            lines.extend(bloque)

    if not lines:
        lines = ["No salieron tendencias con la muestra mínima.\n"]
    return lines


def generar_amarillas(df: pd.DataFrame) -> List[str]:
    lines: List[str] = []
    for (jugador, equipo), sub in df.groupby(["jugador", "equipo"]):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        prom = float(sub["amarillas"].mean())
        p1 = float((sub["amarillas"] >= 1).mean())
        p2 = float((sub["amarillas"] >= 2).mean())

        cat1, _ = clasificar_porcentaje(p1, muestra)
        if not cat1 and prom < 0.35:
            continue

        lines.append(
            f"\n## {jugador} | {equipo} | muestra={muestra} | "
            f"prom_amarillas={prom:.2f} | prom_minutos={float(sub['minutos'].mean()):.1f}"
        )
        if cat1:
            lines.append(f"- Amarilla Sí: {p1:.2%} | categoría={cat1}")
        lines.append(f"- 2+ Amarillas: {p2:.2%} | categoría=ARRIESGADA")
        lines.append(f"- Promedio amarillas: {prom:.2f}")

    if not lines:
        lines = ["No salieron tendencias de amarillas con la muestra mínima.\n"]
    return lines


def bitacora(total_rows: int, total_jugadores: int) -> str:
    return f"""# Bitácora Laboratorio Jugadores v1

## Fuente
- SQLite: `{DB_PATH}`
- Tabla: `{TABLE_NAME}`

## Resumen
- Filas cargadas: {total_rows:,}
- Jugador-equipo únicos: {total_jugadores:,}

## Salidas
- `{OUT_DISP}`
- `{OUT_ARCO}`
- `{OUT_AMAR}`

## Criterios
- Oro: 75%+
- Plata: 65–74%
- Bronce: 55–64%
- Muestra base: {MIN_MUESTRA}
- Muestra corta: {MIN_MUESTRA_CORTA}–{MIN_MUESTRA-1}

## Mercados por jugador
- Disparos
- Al arco
- Amarillas
"""


def main() -> None:
    df_raw = cargar()
    df = normalizar(df_raw)

    total_rows = len(df)
    total_jugadores = df.groupby(["jugador", "equipo"]).ngroups

    df_props = df[df["minutos"] >= 10].copy()

    bloques_disp = generar_bloques(df_props, "disparos", "Disparos", [("1+", 1), ("2+", 2), ("3+", 3)])
    bloques_arco = generar_bloques(df_props, "al_arco", "Al arco", [("1+", 1), ("2+", 2)])
    bloques_amar = generar_amarillas(df_props)

    Path(OUT_DISP).write_text("\n".join(bloques_disp), encoding="utf-8")
    Path(OUT_ARCO).write_text("\n".join(bloques_arco), encoding="utf-8")
    Path(OUT_AMAR).write_text("\n".join(bloques_amar), encoding="utf-8")
    Path(OUT_BIT).write_text(bitacora(total_rows, total_jugadores), encoding="utf-8")

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Filas cargadas: {total_rows:,}")
    print(f"Jugador-equipo únicos: {total_jugadores:,}")
    print(f"Archivo disparos: {OUT_DISP}")
    print(f"Archivo al arco: {OUT_ARCO}")
    print(f"Archivo amarillas: {OUT_AMAR}")
    print(f"Bitácora: {OUT_BIT}")


if __name__ == "__main__":
    main()
