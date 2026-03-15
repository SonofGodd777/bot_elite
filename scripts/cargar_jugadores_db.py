"""
🔫 CARGADOR DE JUGADORES A DB
Lee el CSV más completo de jugadores y lo mete correctamente en backtest_jugadores.
"""
import sqlite3
import pandas as pd
import os
from datetime import datetime

DB_PATH = "bot_elite.db"
CSV_FILES = [
    os.path.join("data", "stats_jugadores_total.csv"),
    os.path.join("data", "stats_jugadores_nuevo.csv"),
    "stats_jugadores_total.csv",
    "stats_jugadores_nuevo.csv",
    "stats_jugadores.csv",
]

def main():
    csv_path = None
    for f in CSV_FILES:
        if os.path.isfile(f):
            csv_path = f
            print(f"✅ CSV encontrado: {f}")
            break

    if not csv_path:
        print("❌ No se encontró ningún CSV de jugadores.")
        input("Presiona Enter para cerrar...")
        return

    print(f"📖 Leyendo {csv_path}...")
    try:
        df = pd.read_csv(csv_path, low_memory=False, on_bad_lines='skip')
    except TypeError:
        df = pd.read_csv(csv_path, low_memory=False, error_bad_lines=False)
    print(f"   {len(df)} filas | Columnas: {list(df.columns)}")

    mapeo = {
        "local":          "home",
        "visitante":      "away",
        "totalShots":     "disparos_total",
        "shotsOnTarget":  "disparos_arco",
        "yellowCard":     "tarjetas_amarillas",
        "minutesPlayed":  "minutos",
        "rating":         "rating",
        "match_id":       "match_id",
        "liga":           "liga",
        "equipo":         "equipo",
        "es_local":       "es_local",
        "jugador":        "jugador",
        "posicion":       "posicion",
    }

    rename_real = {k: v for k, v in mapeo.items() if k in df.columns}
    df = df.rename(columns=rename_real)
    print(f"   Columnas mapeadas: {list(rename_real.keys())}")

    for col, default in [
        ("home", "N/A"), ("away", "N/A"), ("equipo", "?"),
        ("jugador", "?"), ("liga", "?"), ("posicion", "?"),
        ("disparos_total", 0), ("disparos_arco", 0),
        ("tarjetas_amarillas", 0), ("minutos", 0),
        ("rating", 0), ("match_id", 0), ("es_local", 0),
    ]:
        if col not in df.columns:
            df[col] = default

    df["disparos_total"]     = pd.to_numeric(df["disparos_total"],     errors="coerce").fillna(0)
    df["disparos_arco"]      = pd.to_numeric(df["disparos_arco"],      errors="coerce").fillna(0)
    df["tarjetas_amarillas"] = pd.to_numeric(df["tarjetas_amarillas"], errors="coerce").fillna(0)
    df["minutos"]            = pd.to_numeric(df["minutos"],            errors="coerce").fillna(0)
    df["rating"]             = pd.to_numeric(df["rating"],             errors="coerce").fillna(0)
    df["home"]               = df["home"].fillna("N/A").astype(str).str.strip()
    df["away"]               = df["away"].fillna("N/A").astype(str).str.strip()
    df["jugador"]            = df["jugador"].fillna("?").astype(str).str.strip()
    df["equipo"]             = df["equipo"].fillna("?").astype(str).str.strip()
    df["es_local"]           = pd.to_numeric(df["es_local"], errors="coerce").fillna(0).astype(int)

    # El CSV histórico viene muchas veces con equipo="home"/"away".
    # Aquí lo convertimos al nombre real del club para no romper el radar.
    eq_lower = df["equipo"].str.lower()
    df.loc[eq_lower == "home", "equipo"] = df.loc[eq_lower == "home", "home"]
    df.loc[eq_lower == "away", "equipo"] = df.loc[eq_lower == "away", "away"]
    df.loc[df["equipo"].isin(["?", "", "nan", "None"]), "equipo"] = df.apply(
        lambda r: r["home"] if int(r["es_local"]) == 1 else r["away"], axis=1
    )

    antes = len(df)
    df = df[df["jugador"] != "?"]
    df = df[df["minutos"] > 0]
    print(f"   Filtrados {antes - len(df)} registros → quedan {len(df)}")

    df["fecha_carga"] = datetime.now().strftime("%Y-%m-%d")

    print(f"\n💾 Conectando a {DB_PATH}...")
    conn = sqlite3.connect(DB_PATH)

    malos = conn.execute(
        "SELECT COUNT(*) FROM backtest_jugadores WHERE home = 'N/A'"
    ).fetchone()[0]
    if malos > 0:
        print(f"🗑️  Eliminando {malos} registros viejos con home=N/A...")
        conn.execute("DELETE FROM backtest_jugadores WHERE home = 'N/A'")
        conn.commit()

    cols_db = ["match_id", "liga", "home", "away", "equipo", "es_local",
               "jugador", "posicion", "minutos", "disparos_total",
               "disparos_arco", "tarjetas_amarillas", "rating", "fecha_carga"]

    df[cols_db].to_sql("backtest_jugadores", conn, if_exists="append",
                       index=False, method="multi", chunksize=500)
    conn.commit()

    total      = conn.execute("SELECT COUNT(*) FROM backtest_jugadores").fetchone()[0]
    jug_unicos = conn.execute("SELECT COUNT(DISTINCT jugador) FROM backtest_jugadores").fetchone()[0]
    equipos    = conn.execute("SELECT COUNT(DISTINCT home) FROM backtest_jugadores WHERE home != 'N/A'").fetchone()[0]

    print(f"\n✅ CARGA COMPLETADA")
    print(f"   Total registros: {total}")
    print(f"   Jugadores únicos: {jug_unicos}")
    print(f"   Equipos únicos: {equipos}")

    print(f"\n🔫 Top 10 Pistoleros y Carniceros:")
    rows = conn.execute("""
        SELECT jugador, equipo,
               AVG(disparos_total) as avg_disp,
               AVG(tarjetas_amarillas) as avg_amarillas,
               COUNT(*) as partidos
        FROM backtest_jugadores
        WHERE disparos_total > 0
        GROUP BY jugador
        HAVING partidos >= 2
        ORDER BY avg_disp DESC
        LIMIT 10
    """).fetchall()
    for r in rows:
        carnicero = " 🟨 CARNICERO" if r[3] > 0.30 else ""
        print(f"   🔫 {r[0]} ({r[1]}) — {r[2]:.1f} disp/p | {r[3]:.2f} amarillas{carnicero} ({r[4]} partidos)")

    conn.close()
    print(f"\n🚀 Radar listo. Reinicia el bot.")
    input("\nPresiona Enter para cerrar...")

if __name__ == "__main__":
    main()
