"""
📊 cargar_historial.py — Cargar apuestas manuales al tracking
Uso: python cargar_historial.py
"""
import database as db
from datetime import date

APUESTAS_MANUALES = [
    # Formato: (fixture_id, home, away, liga, fecha, mercado, seleccion, cuota, prob_bot, tipo, gano)
    # gano: True = ganó, False = perdió
    # Historial del usuario (8 marzo 2026)
    (None, "Colombia Sub20", "Equipo", "Liga BetPlay", "2026-03-08",
     "Cucho +0.5 disparos", "jugador_disparos", 1.74, 60.0, "jugador_disparos", True),
    (None, "Milan", "Inter", "Serie A", "2026-03-08",
     "BTTS Sí", "btts", 1.48, 55.0, "btts", False),
    (None, "Fluminense", "Flamengo", "Carioca", "2026-03-08",
     "Over 2.5 Goles", "over_under_goles", 2.75, 45.0, "over_under_goles", False),
    (None, "Colombia Sub20", "Equipo", "Liga BetPlay", "2026-03-08",
     "Cucho +2.5 disparos", "jugador_disparos", 2.30, 40.0, "jugador_disparos", False),
    (None, "Fluminense", "Flamengo", "Carioca", "2026-03-08",
     "Triple combinada @8.50", "combinada", 8.50, 12.0, "combinada", False),
]


def cargar():
    print("📊 Cargando historial manual...")
    for ap in APUESTAS_MANUALES:
        (fixture_id, home, away, liga, fecha, mercado, seleccion,
         cuota, prob_bot, tipo, gano) = ap
        fid = fixture_id or 0
        try:
            db.save_bet_tracking(
                fid, home, away, liga, fecha,
                mercado, seleccion, cuota, prob_bot, tipo,
                es_vivo=False, usuario="manual"
            )
            if gano is not None:
                conn = db._conn()
                bet_id = conn.execute(
                    "SELECT id FROM bet_tracking ORDER BY id DESC LIMIT 1"
                ).fetchone()["id"]
                conn.close()
                db.update_bet_result(bet_id, "manual", gano)
            print(f"  ✅ {home} vs {away} — {mercado} @{cuota}")
        except Exception as e:
            print(f"  ❌ Error: {e}")
    print("✅ Historial cargado")


if __name__ == "__main__":
    cargar()
