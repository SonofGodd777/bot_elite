import sqlite3
from pathlib import Path


DB_PATH = Path(__file__).resolve().parent.parent / "bot_elite.db"


def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    antes = cur.execute(
        "SELECT COUNT(*) FROM backtest_jugadores WHERE lower(equipo) IN ('home','away','?') OR equipo IS NULL OR trim(equipo) = ''"
    ).fetchone()[0]

    cur.execute("""
        UPDATE backtest_jugadores
        SET equipo = CASE
            WHEN lower(equipo) = 'home' THEN home
            WHEN lower(equipo) = 'away' THEN away
            WHEN equipo IS NULL OR trim(equipo) = '' OR equipo = '?' THEN
                CASE
                    WHEN CAST(es_local AS INTEGER) = 1 THEN home
                    ELSE away
                END
            ELSE equipo
        END
        WHERE lower(equipo) IN ('home','away','?') OR equipo IS NULL OR trim(equipo) = ''
    """)
    conn.commit()

    despues = cur.execute(
        "SELECT COUNT(*) FROM backtest_jugadores WHERE lower(equipo) IN ('home','away','?') OR equipo IS NULL OR trim(equipo) = ''"
    ).fetchone()[0]

    total = cur.execute("SELECT COUNT(*) FROM backtest_jugadores").fetchone()[0]
    equipos = cur.execute("SELECT COUNT(DISTINCT equipo) FROM backtest_jugadores").fetchone()[0]

    print(f"DB: {DB_PATH}")
    print(f"Registros revisados: {total}")
    print(f"Pendientes antes: {antes}")
    print(f"Pendientes después: {despues}")
    print(f"Equipos distintos ahora: {equipos}")

    print("\nTop equipos:")
    for equipo, cantidad in cur.execute(
        "SELECT equipo, COUNT(*) c FROM backtest_jugadores GROUP BY equipo ORDER BY c DESC LIMIT 15"
    ):
        print(f"- {equipo}: {cantidad}")

    conn.close()


if __name__ == "__main__":
    main()
