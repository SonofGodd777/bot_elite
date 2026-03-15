"""
LABORATORIO HISTORICO v1.2
- Usa SQLite `partidos_historicos` como fuente principal
- Si la tabla no existe o está vacía, se detiene con mensaje claro
- NO hace fallback automático al CSV
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

OUT_PRED = "predicciones_del_bot_partidos.txt"
OUT_TEND = "tendencias_detectadas.txt"
OUT_JUG = "tendencias_jugadores_disparos.txt"
OUT_BIT = "BITACORA_LABORATORIO_HISTORICO.md"

MIN_MUESTRA = 10
MIN_MUESTRA_CORTA = 8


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


def cargar_desde_sqlite() -> pd.DataFrame:
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"❌ No existe {DB_PATH}. No puedo continuar.")

    conn = sqlite3.connect(DB_PATH)
    try:
        tablas = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            conn,
            params=(TABLE_NAME,),
        )
        if tablas.empty:
            raise SystemExit(
                f"❌ La tabla `{TABLE_NAME}` no existe en {DB_PATH}. No voy a pasar a CSV ni a otra fuente."
            )

        df = pd.read_sql_query(f"SELECT * FROM {TABLE_NAME}", conn)
        if df.empty:
            raise SystemExit(
                f"❌ La tabla `{TABLE_NAME}` existe pero está vacía. No voy a pasar a otra fuente."
            )
        return df
    finally:
        conn.close()


def normalizar_partidos(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df = parse_fecha(df)

    needed = ["match_id", "liga", "season", "local", "visitante"]
    for c in needed:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta la columna obligatoria `{c}` en `{TABLE_NAME}`.")

    stat_cols = [
        "goles_home", "goles_away", "corners_home", "corners_away",
        "amarillas_home", "amarillas_away", "rojas_home", "rojas_away",
        "penales_home", "penales_away", "disparos_home", "disparos_away",
        "al_arco_home", "al_arco_away",
    ]
    for c in stat_cols:
        if c not in df.columns:
            df[c] = 0.0

    base_cols = needed + ["fecha_dt"] + stat_cols
    out = df[base_cols].copy()
    out = out.drop_duplicates(subset=["match_id"], keep="last")
    out = out[out["fecha_dt"].notna()].copy()

    for c in stat_cols:
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)

    out["season_key"] = out["season"].map(season_key)
    out = out[out["season_key"] > 0].copy()
    return out


def filtrar_ultimas_3_temporadas_por_liga(df: pd.DataFrame) -> pd.DataFrame:
    partes = []
    for liga, sub in df.groupby("liga"):
        seasons = sorted(sub["season_key"].dropna().unique().tolist(), reverse=True)
        keep = set(seasons[:3])
        partes.append(sub[sub["season_key"].isin(keep)].copy())

    if not partes:
        return df.iloc[0:0].copy()

    out = pd.concat(partes, ignore_index=True)
    out = out.sort_values(["liga", "fecha_dt", "match_id"]).reset_index(drop=True)
    return out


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


def analizar_tendencias(df: pd.DataFrame):
    bloques = []
    for liga, sub in df.groupby("liga"):
        total = len(sub)
        if total == 0:
            continue

        over25 = ((sub["goles_home"] + sub["goles_away"]) > 2.5).mean()
        under25 = ((sub["goles_home"] + sub["goles_away"]) < 2.5).mean()
        btts_si = ((sub["goles_home"] > 0) & (sub["goles_away"] > 0)).mean()
        corners = ((sub["corners_home"] + sub["corners_away"]) > 8.5).mean()
        tarjetas = ((sub["amarillas_home"] + sub["amarillas_away"]) > 3.5).mean()
        roja = ((sub["rojas_home"] + sub["rojas_away"]) > 0).mean()
        penal = ((sub["penales_home"] + sub["penales_away"]) > 0).mean()

        bloques.append(f"\n### {liga} | muestra={total}\n")

        for nombre, valor in [
            ("Over 2.5 Goles", over25),
            ("Under 2.5 Goles", under25),
            ("BTTS Sí", btts_si),
            ("Corners Over 8.5", corners),
            ("Tarjetas Over 3.5", tarjetas),
        ]:
            cat, _ = clasificar_porcentaje(float(valor), total)
            if cat:
                bloques.append(f"- {nombre}: {float(valor):.2%} | categoría={cat}")

        bloques.append(f"- Arriesgada - Roja: {float(roja):.2%} | categoría=ARRIESGADA")
        bloques.append(f"- Arriesgada - Penal: {float(penal):.2%} | categoría=ARRIESGADA")

    return bloques


def prediccion_simple(df: pd.DataFrame, actual: pd.Series) -> Optional[Dict]:
    hist = df[
        (df["fecha_dt"] < actual["fecha_dt"])
        & (
            (df["local"] == actual["local"])
            | (df["visitante"] == actual["local"])
            | (df["local"] == actual["visitante"])
            | (df["visitante"] == actual["visitante"])
        )
    ].sort_values("fecha_dt").tail(10)

    if len(hist) < 5:
        return None

    avg_goals = (hist["goles_home"] + hist["goles_away"]).mean()
    avg_corners = (hist["corners_home"] + hist["corners_away"]).mean()
    avg_cards = (hist["amarillas_home"] + hist["amarillas_away"]).mean()
    avg_red = (hist["rojas_home"] + hist["rojas_away"]).mean()
    avg_pen = (hist["penales_home"] + hist["penales_away"]).mean()

    if avg_goals >= 3:
        mercado = "Over 2.5 Goles"
        acierto = (actual["goles_home"] + actual["goles_away"]) > 2.5
        prob = min(0.90, 0.55 + (avg_goals - 2.5) * 0.10)
    elif avg_goals <= 2.2:
        mercado = "Under 2.5 Goles"
        acierto = (actual["goles_home"] + actual["goles_away"]) < 2.5
        prob = min(0.90, 0.55 + (2.5 - avg_goals) * 0.10)
    elif avg_corners >= 9:
        mercado = "Corners Over 8.5"
        acierto = (actual["corners_home"] + actual["corners_away"]) > 8.5
        prob = min(0.85, 0.55 + (avg_corners - 8.5) * 0.04)
    elif avg_cards >= 4:
        mercado = "Tarjetas Over 3.5"
        acierto = (actual["amarillas_home"] + actual["amarillas_away"]) > 3.5
        prob = min(0.85, 0.55 + (avg_cards - 3.5) * 0.05)
    elif avg_red >= 0.30:
        mercado = "Roja en el partido"
        acierto = (actual["rojas_home"] + actual["rojas_away"]) > 0
        prob = min(0.75, 0.50 + avg_red * 0.30)
    elif avg_pen >= 0.25:
        mercado = "Penal en el partido"
        acierto = (actual["penales_home"] + actual["penales_away"]) > 0
        prob = min(0.75, 0.50 + avg_pen * 0.40)
    else:
        btts_rate = ((hist["goles_home"] > 0) & (hist["goles_away"] > 0)).mean()
        mercado = "BTTS Sí"
        acierto = (actual["goles_home"] > 0) and (actual["goles_away"] > 0)
        prob = max(0.50, min(0.85, btts_rate))

    return {
        "mercado": mercado,
        "prob": round(float(prob), 3),
        "acierto": bool(acierto),
        "muestra_prev": int(len(hist)),
    }


def cargar_jugadores() -> Optional[pd.DataFrame]:
    candidatos = [
        "stats_jugadores_total.csv",
        os.path.join("data", "stats_jugadores_total.csv"),
        os.path.join("data", "stats_jugadores_nuevo.csv"),
    ]
    for path in candidatos:
        if os.path.exists(path):
            try:
                return pd.read_csv(path)
            except Exception:
                pass
    return None


def escribir_predicciones(df: pd.DataFrame) -> int:
    lines = []
    usados = 0
    for _, row in df.sort_values("fecha_dt").iterrows():
        pred = prediccion_simple(df, row)
        if not pred:
            continue
        usados += 1
        lines.append(
            f"[{row['fecha_dt'].strftime('%Y-%m-%d')}] "
            f"{row['liga']} | {row['season']} | "
            f"{row['local']} vs {row['visitante']} | "
            f"Predicción: {pred['mercado']} | "
            f"Prob/Conf: {pred['prob']:.1%} | "
            f"Resultado real: {int(row['goles_home'])}-{int(row['goles_away'])} | "
            f"Acierto: {'Sí' if pred['acierto'] else 'No'} | "
            f"Muestra previa: {pred['muestra_prev']}"
        )
    Path(OUT_PRED).write_text("\n".join(lines), encoding="utf-8")
    return usados


def escribir_tendencias(df: pd.DataFrame) -> None:
    bloques = analizar_tendencias(df)
    Path(OUT_TEND).write_text("\n".join(bloques), encoding="utf-8")


def escribir_jugadores() -> int:
    jug = cargar_jugadores()
    if jug is None or jug.empty:
        Path(OUT_JUG).write_text("No se encontró un CSV de jugadores utilizable.\n", encoding="utf-8")
        return 0

    cols = {c.lower(): c for c in jug.columns}
    jugador_col = cols.get("jugador") or cols.get("player") or cols.get("name")
    shots_col = cols.get("totalshots") or cols.get("shots")
    sot_col = cols.get("shotsontarget")

    if not jugador_col or not shots_col or not sot_col:
        Path(OUT_JUG).write_text(
            "CSV de jugadores encontrado, pero sin columnas suficientes para disparos.\n",
            encoding="utf-8",
        )
        return 0

    lines = []
    count = 0
    for nombre, sub in jug.groupby(jugador_col):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        shots = pd.to_numeric(sub[shots_col], errors="coerce").fillna(0)
        sot = pd.to_numeric(sub[sot_col], errors="coerce").fillna(0)
        avg_shots = shots.mean()
        avg_sot = sot.mean()

        etiqueta = ""
        if avg_sot >= 1.5:
            etiqueta = "ORO" if muestra >= MIN_MUESTRA else "ORO (muestra corta)"
        elif avg_sot >= 1.0:
            etiqueta = "PLATA" if muestra >= MIN_MUESTRA else "PLATA (muestra corta)"
        elif avg_sot >= 0.6:
            etiqueta = "BRONCE" if muestra >= MIN_MUESTRA else "BRONCE (muestra corta)"
        else:
            continue

        count += 1
        lines.append(
            f"{nombre} | muestra={muestra} | prom_disparos={avg_shots:.2f} | prom_arco={avg_sot:.2f} | {etiqueta}"
        )

    if not lines:
        lines = ["No salieron tendencias de jugadores con la muestra mínima.\n"]

    Path(OUT_JUG).write_text("\n".join(lines), encoding="utf-8")
    return count


def escribir_bitacora(total_bruto: int, total_usado: int, predicciones: int, jugadores: int) -> None:
    txt = f"""# Bitácora Laboratorio Histórico v1.2

## Fuente
- SQLite principal: `{DB_PATH}`
- Tabla obligatoria: `{TABLE_NAME}`
- Regla: si la tabla no existe o está vacía, el script se detiene y no pasa a otra fuente.

## Resumen
- Partidos cargados desde SQLite: {total_bruto:,}
- Partidos usados (últimas 3 temporadas por liga): {total_usado:,}
- Predicciones generadas: {predicciones:,}
- Tendencias jugadores: {jugadores:,}

## Salidas
- `{OUT_PRED}`
- `{OUT_TEND}`
- `{OUT_JUG}`

## Criterios
- Oro: 75%+
- Plata: 65–74%
- Bronce: 55–64%
- Muestra base: {MIN_MUESTRA}
- Muestra corta: {MIN_MUESTRA_CORTA}–{MIN_MUESTRA-1}
- Arriesgadas: rojas y penales
"""
    Path(OUT_BIT).write_text(txt, encoding="utf-8")


def main() -> None:
    df_raw = cargar_desde_sqlite()
    df = normalizar_partidos(df_raw)
    total_bruto = len(df)
    if total_bruto == 0:
        raise SystemExit("❌ La tabla existe, pero no hay partidos normalizados usables.")

    df3 = filtrar_ultimas_3_temporadas_por_liga(df)
    total_usado = len(df3)

    pred = escribir_predicciones(df3)
    escribir_tendencias(df3)
    jug = escribir_jugadores()
    escribir_bitacora(total_bruto, total_usado, pred, jug)

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Partidos cargados: {total_bruto:,}")
    print(f"Partidos usados (últimas 3 temporadas por liga): {total_usado:,}")
    print(f"Predicciones guardadas: {OUT_PRED}")
    print(f"Tendencias guardadas: {OUT_TEND}")
    print(f"Tendencias jugadores: {OUT_JUG}")
    print(f"Bitácora: {OUT_BIT}")


if __name__ == "__main__":
    main()
