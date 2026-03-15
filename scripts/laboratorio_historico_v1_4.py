"""
LABORATORIO HISTORICO v1.4
- Igual que v1.3, pero limpia mejor las predicciones:
    * descarta partidos pobres en stats avanzadas para el bloque de predicción
    * mantiene tendencias por liga sobre la base histórica filtrada por temporadas
- Fuente única: SQLite `partidos_historicos`
- NO hace fallback al CSV
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

DB_PATH = "bot_elite.db"
TABLE_NAME = "partidos_historicos"

OUT_PRED = "predicciones_del_bot_partidos.txt"
OUT_TEND = "tendencias_detectadas.txt"
OUT_JUG = "tendencias_jugadores_disparos.txt"
OUT_BIT = "BITACORA_LABORATORIO_HISTORICO.md"

MIN_MUESTRA = 10
MIN_MUESTRA_CORTA = 8
VENTANA_PREVIA = 10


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
        raise SystemExit(f"❌ No existe {DB_PATH}.")
    conn = sqlite3.connect(DB_PATH)
    try:
        tablas = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            conn,
            params=(TABLE_NAME,),
        )
        if tablas.empty:
            raise SystemExit(f"❌ La tabla `{TABLE_NAME}` no existe en {DB_PATH}.")
        df = pd.read_sql_query(f"SELECT * FROM {TABLE_NAME}", conn)
        if df.empty:
            raise SystemExit(f"❌ La tabla `{TABLE_NAME}` está vacía.")
        return df
    finally:
        conn.close()


def normalizar_partidos(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df = parse_fecha(df)

    needed = ["match_id", "liga", "season", "local", "visitante"]
    for c in needed:
        if c not in df.columns:
            raise SystemExit(f"❌ Falta la columna `{c}`.")

    stat_cols = [
        "goles_home", "goles_away",
        "corners_home", "corners_away",
        "amarillas_home", "amarillas_away",
        "rojas_home", "rojas_away",
        "penales_home", "penales_away",
        "disparos_home", "disparos_away",
        "al_arco_home", "al_arco_away",
        "tiros_fuera_home", "tiros_fuera_away",
    ]
    for c in stat_cols:
        if c not in df.columns:
            df[c] = 0.0

    out = df[needed + ["fecha_dt"] + stat_cols].copy()
    out = out.drop_duplicates(subset=["match_id"], keep="last")
    out = out[out["fecha_dt"].notna()].copy()

    for c in stat_cols:
        out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)

    out["season_key"] = out["season"].map(season_key)
    out = out[out["season_key"] > 0].copy()

    out["total_goles"] = out["goles_home"] + out["goles_away"]
    out["total_corners"] = out["corners_home"] + out["corners_away"]
    out["total_amarillas"] = out["amarillas_home"] + out["amarillas_away"]
    out["total_rojas"] = out["rojas_home"] + out["rojas_away"]
    out["total_penales"] = out["penales_home"] + out["penales_away"]
    out["total_disparos"] = out["disparos_home"] + out["disparos_away"]
    out["total_al_arco"] = out["al_arco_home"] + out["al_arco_away"]
    out["total_tiros_fuera"] = out["tiros_fuera_home"] + out["tiros_fuera_away"]

    out["btts_si"] = ((out["goles_home"] > 0) & (out["goles_away"] > 0)).astype(int)
    out["home_win"] = (out["goles_home"] > out["goles_away"]).astype(int)
    out["draw"] = (out["goles_home"] == out["goles_away"]).astype(int)
    out["away_win"] = (out["goles_home"] < out["goles_away"]).astype(int)

    out["stats_avanzadas_ok"] = (
        (out["total_disparos"] > 0)
        | (out["total_al_arco"] > 0)
        | (out["total_tiros_fuera"] > 0)
        | (out["total_penales"] > 0)
    ).astype(int)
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
    return out.sort_values(["liga", "fecha_dt", "match_id"]).reset_index(drop=True)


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


def analizar_tendencias(df: pd.DataFrame) -> List[str]:
    bloques = []
    for liga, sub in df.groupby("liga"):
        total = len(sub)
        if total == 0:
            continue

        mercados = [
            ("1X2 - Local", sub["home_win"].mean()),
            ("1X2 - Empate", sub["draw"].mean()),
            ("1X2 - Visitante", sub["away_win"].mean()),
            ("Over 2.5 Goles", (sub["total_goles"] > 2.5).mean()),
            ("Under 2.5 Goles", (sub["total_goles"] < 2.5).mean()),
            ("BTTS Sí", sub["btts_si"].mean()),
            ("Corners Over 8.5", (sub["total_corners"] > 8.5).mean()),
            ("Tarjetas Over 3.5", (sub["total_amarillas"] > 3.5).mean()),
        ]

        # métricas avanzadas solo donde hay cobertura
        sub_adv = sub[sub["stats_avanzadas_ok"] == 1].copy()
        bloques.append(f"\n### {liga} | muestra_total={total} | muestra_avanzada={len(sub_adv)}\n")

        for nombre, valor in mercados:
            cat, _ = clasificar_porcentaje(float(valor), total)
            if cat:
                bloques.append(f"- {nombre}: {float(valor):.2%} | categoría={cat}")

        if len(sub_adv) >= MIN_MUESTRA_CORTA:
            adv_markets = [
                ("Disparos Over 20.5", (sub_adv["total_disparos"] > 20.5).mean()),
                ("Al arco Over 7.5", (sub_adv["total_al_arco"] > 7.5).mean()),
                ("Tiros fuera Over 8.5", (sub_adv["total_tiros_fuera"] > 8.5).mean()),
            ]
            for nombre, valor in adv_markets:
                cat, _ = clasificar_porcentaje(float(valor), len(sub_adv))
                if cat:
                    bloques.append(f"- {nombre}: {float(valor):.2%} | categoría={cat}")

        roja = (sub["total_rojas"] > 0).mean()
        penal = (sub["total_penales"] > 0).mean()
        bloques.append(f"- Arriesgada - Roja: {float(roja):.2%} | categoría=ARRIESGADA")
        bloques.append(f"- Arriesgada - Penal: {float(penal):.2%} | categoría=ARRIESGADA")

    return bloques


def obtener_historial_contexto(df_pred: pd.DataFrame, actual: pd.Series) -> pd.DataFrame:
    hist = df_pred[
        (df_pred["fecha_dt"] < actual["fecha_dt"])
        & (
            (df_pred["local"] == actual["local"])
            | (df_pred["visitante"] == actual["local"])
            | (df_pred["local"] == actual["visitante"])
            | (df_pred["visitante"] == actual["visitante"])
        )
    ].sort_values("fecha_dt").tail(VENTANA_PREVIA)
    return hist


def prediccion_simple(df_pred: pd.DataFrame, actual: pd.Series) -> Optional[Dict]:
    hist = obtener_historial_contexto(df_pred, actual)
    if len(hist) < 5:
        return None

    avg_goals = hist["total_goles"].mean()
    avg_corners = hist["total_corners"].mean()
    avg_cards = hist["total_amarillas"].mean()
    avg_red = hist["total_rojas"].mean()
    avg_pen = hist["total_penales"].mean()
    avg_shots = hist["total_disparos"].mean()
    avg_sot = hist["total_al_arco"].mean()

    home_rate = hist["home_win"].mean()
    draw_rate = hist["draw"].mean()
    away_rate = hist["away_win"].mean()
    btts_rate = hist["btts_si"].mean()

    candidatos = [
        ("1X2 - Local", home_rate, actual["home_win"] == 1),
        ("1X2 - Empate", draw_rate, actual["draw"] == 1),
        ("1X2 - Visitante", away_rate, actual["away_win"] == 1),
        ("Over 2.5 Goles", min(0.90, 0.50 + max(0, avg_goals - 2.5) * 0.12), actual["total_goles"] > 2.5),
        ("Under 2.5 Goles", min(0.90, 0.50 + max(0, 2.5 - avg_goals) * 0.12), actual["total_goles"] < 2.5),
        ("BTTS Sí", max(0.50, min(0.85, btts_rate)), actual["btts_si"] == 1),
        ("Corners Over 8.5", min(0.85, 0.50 + max(0, avg_corners - 8.5) * 0.05), actual["total_corners"] > 8.5),
        ("Tarjetas Over 3.5", min(0.85, 0.50 + max(0, avg_cards - 3.5) * 0.06), actual["total_amarillas"] > 3.5),
        ("Disparos Over 20.5", min(0.85, 0.50 + max(0, avg_shots - 20.5) * 0.03), actual["total_disparos"] > 20.5),
        ("Al arco Over 7.5", min(0.85, 0.50 + max(0, avg_sot - 7.5) * 0.05), actual["total_al_arco"] > 7.5),
        ("Roja en el partido", min(0.75, 0.50 + avg_red * 0.30), actual["total_rojas"] > 0),
        ("Penal en el partido", min(0.75, 0.50 + avg_pen * 0.50), actual["total_penales"] > 0),
    ]

    mejor = max(candidatos, key=lambda x: x[1])
    mercado, prob, acierto = mejor
    return {
        "mercado": mercado,
        "prob": round(float(prob), 3),
        "acierto": bool(acierto),
        "muestra_prev": int(len(hist)),
    }


def cargar_jugadores() -> Optional[pd.DataFrame]:
    for path in [
        "stats_jugadores_total.csv",
        os.path.join("data", "stats_jugadores_total.csv"),
        os.path.join("data", "stats_jugadores_nuevo.csv"),
    ]:
        if os.path.exists(path):
            try:
                return pd.read_csv(path)
            except Exception:
                pass
    return None


def escribir_predicciones(df_pred: pd.DataFrame) -> int:
    lines = []
    usados = 0
    for _, row in df_pred.sort_values("fecha_dt").iterrows():
        pred = prediccion_simple(df_pred, row)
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
            f"Disparos: {int(row['disparos_home'])}-{int(row['disparos_away'])} | "
            f"Al arco: {int(row['al_arco_home'])}-{int(row['al_arco_away'])} | "
            f"Tiros fuera: {int(row['tiros_fuera_home'])}-{int(row['tiros_fuera_away'])} | "
            f"Penales: {int(row['penales_home'])}-{int(row['penales_away'])} | "
            f"Acierto: {'Sí' if pred['acierto'] else 'No'} | "
            f"Muestra previa: {pred['muestra_prev']}"
        )
    Path(OUT_PRED).write_text("\n".join(lines), encoding="utf-8")
    return usados


def escribir_tendencias(df_tend: pd.DataFrame) -> None:
    Path(OUT_TEND).write_text("\n".join(analizar_tendencias(df_tend)), encoding="utf-8")


def escribir_jugadores() -> int:
    jug = cargar_jugadores()
    if jug is None or jug.empty:
        Path(OUT_JUG).write_text("No se encontró un CSV de jugadores utilizable.\n", encoding="utf-8")
        return 0

    cols = {c.lower(): c for c in jug.columns}
    jugador_col = cols.get("jugador") or cols.get("player") or cols.get("name")
    shots_col = cols.get("totalshots") or cols.get("shots")
    sot_col = cols.get("shotsontarget") or cols.get("ontargetscoringattempt")
    yellow_col = cols.get("yellowcards") or cols.get("yellow") or cols.get("amarillas")

    if not jugador_col or not shots_col or not sot_col:
        Path(OUT_JUG).write_text("CSV de jugadores encontrado, pero sin columnas suficientes para disparos.\n", encoding="utf-8")
        return 0

    lines = []
    count = 0
    for nombre, sub in jug.groupby(jugador_col):
        muestra = len(sub)
        if muestra < MIN_MUESTRA_CORTA:
            continue

        shots = pd.to_numeric(sub[shots_col], errors="coerce").fillna(0)
        sot = pd.to_numeric(sub[sot_col], errors="coerce").fillna(0)
        yellow = pd.to_numeric(sub[yellow_col], errors="coerce").fillna(0) if yellow_col else pd.Series([0] * muestra)

        avg_shots = shots.mean()
        avg_sot = sot.mean()
        avg_yellow = yellow.mean()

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
            f"{nombre} | muestra={muestra} | prom_disparos={avg_shots:.2f} | "
            f"prom_arco={avg_sot:.2f} | prom_amarillas={avg_yellow:.2f} | {etiqueta}"
        )

    if not lines:
        lines = ["No salieron tendencias de jugadores con la muestra mínima.\n"]

    Path(OUT_JUG).write_text("\n".join(lines), encoding="utf-8")
    return count


def escribir_bitacora(total_bruto: int, total_tend: int, total_pred_base: int, predicciones: int, jugadores: int) -> None:
    txt = f"""# Bitácora Laboratorio Histórico v1.4

## Fuente
- SQLite principal: `{DB_PATH}`
- Tabla obligatoria: `{TABLE_NAME}`

## Resumen
- Partidos cargados desde SQLite: {total_bruto:,}
- Partidos usados en tendencias (últimas 3 temporadas por liga): {total_tend:,}
- Partidos con cobertura útil para predicción: {total_pred_base:,}
- Predicciones generadas: {predicciones:,}
- Tendencias jugadores: {jugadores:,}

## Cambio principal v1.4
- Las predicciones ya NO usan partidos pobres con stats avanzadas en 0-0.
- Se exige cobertura útil en:
  - disparos
  - al arco
  - tiros fuera
  - o penales

## Salidas
- `{OUT_PRED}`
- `{OUT_TEND}`
- `{OUT_JUG}`
"""
    Path(OUT_BIT).write_text(txt, encoding="utf-8")


def main() -> None:
    df_raw = cargar_desde_sqlite()
    df = normalizar_partidos(df_raw)
    total_bruto = len(df)
    if total_bruto == 0:
        raise SystemExit("❌ No hay partidos normalizados usables.")

    df3 = filtrar_ultimas_3_temporadas_por_liga(df)
    total_tend = len(df3)

    # base limpia para predicción
    df_pred = df3[df3["stats_avanzadas_ok"] == 1].copy()
    total_pred_base = len(df_pred)

    pred = escribir_predicciones(df_pred)
    escribir_tendencias(df3)
    jug = escribir_jugadores()
    escribir_bitacora(total_bruto, total_tend, total_pred_base, pred, jug)

    print(f"Fuente: SQLite: {DB_PATH}::{TABLE_NAME}")
    print(f"Partidos cargados: {total_bruto:,}")
    print(f"Partidos usados en tendencias: {total_tend:,}")
    print(f"Partidos con cobertura útil para predicción: {total_pred_base:,}")
    print(f"Predicciones guardadas: {OUT_PRED}")
    print(f"Tendencias guardadas: {OUT_TEND}")
    print(f"Tendencias jugadores: {OUT_JUG}")
    print(f"Bitácora: {OUT_BIT}")


if __name__ == "__main__":
    main()
