import sqlite3, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot_elite.db")
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
out = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "db_result.txt"), "w", encoding="utf-8")

def p(s): print(s); out.write(s+"\n")

tables = [t["name"] for t in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
p("TABLAS: " + str(tables))

try:
    rows = conn.execute("SELECT * FROM backtest_tendencias").fetchall()
    p(f"\nBACKTEST_TENDENCIAS ({len(rows)} filas):")
    for r in rows:
        p(f"  > Liga='{r['liga']}' | Merc='{r['mercado']}' | Total={r['total']} | Aciertos={r['aciertos']} | Prec={r['precision_pct']} | Nota='{r['nota']}'")
except Exception as e:
    p("ERROR backtest_tendencias: " + str(e))

try:
    c = conn.execute("SELECT COUNT(*) as c FROM bet_tracking WHERE gano >= 0").fetchone()["c"]
    p2 = conn.execute("SELECT COUNT(*) as c FROM bet_tracking WHERE gano = -1").fetchone()["c"]
    p(f"\nBET_TRACKING: {c} verificadas, {p2} pendientes")
    rows2 = conn.execute("SELECT liga, mercado, gano FROM bet_tracking WHERE gano >= 0 LIMIT 20").fetchall()
    for r in rows2:
        p(f"  liga='{r['liga']}' | merc='{r['mercado']}' | gano={r['gano']}")
except Exception as ex:
    p("ERROR bet_tracking: " + str(ex))

conn.close()
out.close()
