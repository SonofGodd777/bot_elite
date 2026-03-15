import sqlite3

conn = sqlite3.connect("bot_elite.db")
conn.row_factory = sqlite3.Row

print("=== COLUMNAS backtest_jugadores ===")
cols = conn.execute("PRAGMA table_info(backtest_jugadores)").fetchall()
for c in cols:
    print(" -", c[1])

print("\n=== EQUIPOS HOME (primeros 20) ===")
rows = conn.execute(
    "SELECT DISTINCT home FROM backtest_jugadores WHERE home != 'N/A' LIMIT 20"
).fetchall()
for r in rows:
    print(" -", r[0])

print("\n=== MUESTRA JUGADORES ===")
rows = conn.execute("""
    SELECT jugador, home, away, equipo, disparos_total, tarjetas_amarillas
    FROM backtest_jugadores
    WHERE home != 'N/A'
    LIMIT 10
""").fetchall()
for r in rows:
    print(f"  {r['jugador']} | {r['home']} vs {r['away']} | disp={r['disparos_total']} | amarillas={r['tarjetas_amarillas']}")

print("\n=== TOTAL REGISTROS ===")
total = conn.execute("SELECT COUNT(*) FROM backtest_jugadores").fetchone()[0]
print(f"  {total} registros")

conn.close()
input("\nPresiona Enter para cerrar...")