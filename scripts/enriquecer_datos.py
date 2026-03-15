"""
🔧 ENRIQUECEDOR DE DATOS — Bot Élite
Agrega columnas faltantes a stats_partidos.csv y stats_jugadores_nuevo.csv:
  - stats_partidos.csv: forma_home (últimos 5), forma_away, resultado_siguiente
  - stats_jugadores_nuevo.csv: home, away, season, goalAssist (si falta)

Cómo usar (desde la carpeta scripts/):
  python enriquecer_datos.py

El script crea copias de respaldo antes de modificar.
"""
import pandas as pd
import os
import shutil
from datetime import datetime

# Rutas relativas a la carpeta data/ (un nivel arriba de scripts/)
BASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
PARTIDOS_CSV = os.path.join(BASE_DIR, "stats_partidos.csv")
JUGADORES_CSV = os.path.join(BASE_DIR, "stats_jugadores_nuevo.csv")
TOTAL_CSV = os.path.join(BASE_DIR, "stats_jugadores_total.csv")


def backup(path):
    """Crea copia de seguridad antes de modificar."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = path.replace(".csv", f"_backup_{ts}.csv")
    shutil.copy2(path, bak)
    print(f"  📂 Backup: {bak}")
    return bak


def calcular_forma(df_partidos):
    """
    Calcula la forma de cada equipo basada en los últimos 5 partidos anteriores
    a la fecha de cada fila. Devuelve dos columnas: forma_home, forma_away.

    Forma: string de resultados: G=ganó, E=empató, P=perdió (más reciente a la izquierda)
    Ejemplo: "GGEPE"
    """
    df = df_partidos.copy()
    df["fecha"] = pd.to_numeric(df["fecha"], errors="coerce")
    df = df.sort_values("fecha")

    # Construir historial de cada equipo
    resultados_equipo = {}  # equipo → [(fecha, resultado_como_local_o_visitante)]

    for _, row in df.iterrows():
        gh = int(row["goles_home"]) if pd.notna(row["goles_home"]) else None
        ga = int(row["goles_away"]) if pd.notna(row["goles_away"]) else None
        if gh is None or ga is None:
            continue
        fecha = row["fecha"]
        home = str(row["local"])
        away = str(row["visitante"])

        if gh > ga:
            res_home, res_away = "G", "P"
        elif gh < ga:
            res_home, res_away = "P", "G"
        else:
            res_home, res_away = "E", "E"

        resultados_equipo.setdefault(home, []).append((fecha, res_home))
        resultados_equipo.setdefault(away, []).append((fecha, res_away))

    # Para cada fila calcular forma ANTES de esa fecha
    forma_home_list = []
    forma_away_list = []

    for _, row in df.iterrows():
        fecha = row["fecha"]
        home = str(row["local"])
        away = str(row["visitante"])

        def get_forma(equipo, antes_de):
            hist = [(f, r) for f, r in resultados_equipo.get(equipo, []) if f < antes_de]
            hist.sort(key=lambda x: x[0], reverse=True)
            ultimos = [r for _, r in hist[:5]]
            return "".join(ultimos) if ultimos else "?"

        forma_home_list.append(get_forma(home, fecha))
        forma_away_list.append(get_forma(away, fecha))

    df["forma_home"] = forma_home_list
    df["forma_away"] = forma_away_list
    return df


def agregar_resultado_siguiente(df):
    """
    Agrega 'resultado_siguiente_home' y 'resultado_siguiente_away':
    el resultado del PRÓXIMO partido de cada equipo después de este.
    Útil para backtest: ver si la forma predijo el siguiente resultado.
    """
    df = df.copy()
    df["fecha"] = pd.to_numeric(df["fecha"], errors="coerce")
    df = df.sort_values("fecha")

    # Construir historial completo de cada equipo
    partidos_equipo = {}
    for _, row in df.iterrows():
        gh = int(row["goles_home"]) if pd.notna(row["goles_home"]) else None
        ga = int(row["goles_away"]) if pd.notna(row["goles_away"]) else None
        if gh is None or ga is None:
            continue
        fecha = row["fecha"]
        home = str(row["local"])
        away = str(row["visitante"])
        if gh > ga:
            rh, ra = "G", "P"
        elif gh < ga:
            rh, ra = "P", "G"
        else:
            rh, ra = "E", "E"
        partidos_equipo.setdefault(home, []).append((fecha, rh))
        partidos_equipo.setdefault(away, []).append((fecha, ra))

    result_sig_home = []
    result_sig_away = []

    for _, row in df.iterrows():
        fecha = row["fecha"]
        home = str(row["local"])
        away = str(row["visitante"])

        def siguiente_resultado(equipo, despues_de):
            hist = [(f, r) for f, r in partidos_equipo.get(equipo, []) if f > despues_de]
            hist.sort(key=lambda x: x[0])
            return hist[0][1] if hist else None

        result_sig_home.append(siguiente_resultado(home, fecha))
        result_sig_away.append(siguiente_resultado(away, fecha))

    df["resultado_siguiente_home"] = result_sig_home
    df["resultado_siguiente_away"] = result_sig_away
    return df


def enriquecer_partidos():
    """Enriquece stats_partidos.csv con forma y resultado siguiente."""
    print(f"\n📊 Enriqueciendo {PARTIDOS_CSV}...")
    df = pd.read_csv(PARTIDOS_CSV, low_memory=False)
    print(f"   {len(df)} partidos cargados")
    print(f"   Columnas actuales: {list(df.columns)}")

    backup(PARTIDOS_CSV)

    # Calcular forma
    print("   ⏳ Calculando forma de equipos...")
    df = calcular_forma(df)
    print("   ✅ forma_home y forma_away agregadas")

    # Calcular resultado siguiente
    print("   ⏳ Calculando resultado siguiente para backtest...")
    df = agregar_resultado_siguiente(df)
    print("   ✅ resultado_siguiente_home y resultado_siguiente_away agregadas")

    df.to_csv(PARTIDOS_CSV, index=False)
    print(f"   💾 Guardado: {PARTIDOS_CSV}")
    print(f"   Columnas finales: {list(df.columns)}")


def enriquecer_jugadores_nuevo():
    """
    Enriquece stats_jugadores_nuevo.csv:
    - Agrega columnas home y away desde stats_jugadores_total.csv si coinciden por match_id
    - Completa goalAssist si hay NaN
    """
    print(f"\n👤 Enriqueciendo {JUGADORES_CSV}...")
    df_nuevo = pd.read_csv(JUGADORES_CSV, low_memory=False, on_bad_lines='skip')
    print(f"   {len(df_nuevo)} registros en nuevo")
    print(f"   Columnas actuales: {list(df_nuevo.columns)}")

    backup(JUGADORES_CSV)

    cols_faltan = []
    if "home" not in df_nuevo.columns:
        cols_faltan.append("home")
    if "away" not in df_nuevo.columns:
        cols_faltan.append("away")

    if cols_faltan and os.path.exists(TOTAL_CSV):
        print(f"   🔗 Intentando obtener [{', '.join(cols_faltan)}] desde {TOTAL_CSV}...")
        df_total = pd.read_csv(TOTAL_CSV, nrows=50000, low_memory=False, on_bad_lines='skip')

        # Si total tiene home+away, crear mapa match_id → {home, away}
        if "home" in df_total.columns and "away" in df_total.columns:
            mapa = df_total.drop_duplicates("match_id").set_index("match_id")[["home", "away"]].to_dict("index")
            print(f"   mapa creado con {len(mapa)} match_ids únicos")

            if "home" not in df_nuevo.columns:
                df_nuevo["home"] = df_nuevo["match_id"].map(
                    lambda mid: mapa.get(mid, {}).get("home", "N/A"))
            if "away" not in df_nuevo.columns:
                df_nuevo["away"] = df_nuevo["match_id"].map(
                    lambda mid: mapa.get(mid, {}).get("away", "N/A"))

            encontrados = (df_nuevo["home"] != "N/A").sum()
            print(f"   ✅ {encontrados}/{len(df_nuevo)} registros con home/away asignados")
        else:
            print("   ⚠️  total.csv tampoco tiene home/away. Dejando N/A.")
            for col in cols_faltan:
                df_nuevo[col] = "N/A"
    elif cols_faltan:
        print(f"   ⚠️  No existe {TOTAL_CSV}. Columnas {cols_faltan} → N/A")
        for col in cols_faltan:
            df_nuevo[col] = "N/A"

    # goalAssist: rellenar NaN con 0
    if "goalAssist" in df_nuevo.columns:
        antes = df_nuevo["goalAssist"].isna().sum()
        df_nuevo["goalAssist"] = pd.to_numeric(df_nuevo["goalAssist"], errors="coerce").fillna(0)
        print(f"   ✅ goalAssist: {antes} NaN → 0")
    else:
        df_nuevo["goalAssist"] = 0
        print("   ✅ goalAssist: columna creada con 0")

    # season: si no existe, extraer del total
    if "season" not in df_nuevo.columns:
        if os.path.exists(TOTAL_CSV):
            df_total2 = pd.read_csv(TOTAL_CSV, usecols=["match_id", "season"],
                                    nrows=50000, low_memory=False, on_bad_lines='skip')
            mapa_season = df_total2.drop_duplicates("match_id").set_index("match_id")["season"].to_dict()
            df_nuevo["season"] = df_nuevo["match_id"].map(mapa_season).fillna("desconocida")
            print(f"   ✅ season: columna agregada")
        else:
            df_nuevo["season"] = "desconocida"
            print("   ✅ season: columna creada con 'desconocida'")

    df_nuevo.to_csv(JUGADORES_CSV, index=False)
    print(f"   💾 Guardado: {JUGADORES_CSV}")
    print(f"   Columnas finales: {list(df_nuevo.columns)}")


def resumen_final():
    """Muestra resumen de la calidad de datos."""
    print("\n" + "═"*50)
    print("📋 RESUMEN DE CALIDAD DE DATOS")
    print("═"*50)

    if os.path.exists(PARTIDOS_CSV):
        df = pd.read_csv(PARTIDOS_CSV, low_memory=False)
        print(f"\n📊 {PARTIDOS_CSV}: {len(df)} partidos")
        for col in ["xg_home", "xg_away", "forma_home", "resultado_siguiente_home"]:
            if col in df.columns:
                validos = df[col].notna().sum()
                pct = round(validos / len(df) * 100)
                status = "✅" if pct > 70 else "⚠️"
                print(f"  {status} {col}: {validos}/{len(df)} ({pct}%)")

    if os.path.exists(JUGADORES_CSV):
        df = pd.read_csv(JUGADORES_CSV, low_memory=False, on_bad_lines='skip')
        print(f"\n👤 {JUGADORES_CSV}: {len(df)} registros")
        for col in ["home", "away", "season", "goalAssist", "minutesPlayed"]:
            if col in df.columns:
                if col in ["home", "away"]:
                    validos = (df[col] != "N/A").sum()
                else:
                    validos = df[col].notna().sum()
                pct = round(validos / len(df) * 100)
                status = "✅" if pct > 70 else "⚠️"
                print(f"  {status} {col}: {validos}/{len(df)} ({pct}%)")


if __name__ == "__main__":
    print("🔧 ENRIQUECEDOR DE DATOS — Bot Élite")
    print("="*50)
    print("⚠️  Se crearán backups automáticos antes de modificar.")
    print()

    enriquecer_partidos()
    enriquecer_jugadores_nuevo()
    resumen_final()

    print("\n✅ LISTO. Reinicia el bot para usar los datos nuevos.")
    input("\nPresiona Enter para cerrar...")
