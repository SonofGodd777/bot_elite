"""
🔬 CALIBRACIÓN RETROACTIVA DE TENDENCIAS
Procesa todos los bet_tracking ya verificados y reconstruye backtest_tendencias.
Ejecutar: python scripts/calibrar_tendencias.py

Úsalo SIEMPRE que quieras resetear y recalcular las tendencias desde cero.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database as db
import sqlite3

def main():
    print("=" * 55)
    print("🔬 CALIBRADOR DE TENDENCIAS HISTÓRICAS")
    print("=" * 55)

    # ── Ver cuántas apuestas verificadas hay ──
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    total_verificadas = conn.execute(
        "SELECT COUNT(*) as c FROM bet_tracking WHERE gano >= 0"
    ).fetchone()["c"]
    total_pendientes = conn.execute(
        "SELECT COUNT(*) as c FROM bet_tracking WHERE gano = -1"
    ).fetchone()["c"]
    conn.close()

    print(f"\n📊 Estado actual de bet_tracking:")
    print(f"   ✅ Verificadas: {total_verificadas}")
    print(f"   ⏳ Pendientes:  {total_pendientes}")

    if total_verificadas == 0:
        print("\n⚠️  No hay apuestas verificadas todavía.")
        print("   Usa /verificar en el bot primero para verificar resultados.")
        return

    print(f"\n🔄 Reconstruyendo backtest_tendencias desde {total_verificadas} resultados...")
    procesados = db.recalibrar_desde_historico()

    # ── Ver resultado final ──
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT liga, mercado, total, aciertos, precision_pct, nota
        FROM backtest_tendencias
        ORDER BY liga ASC, precision_pct DESC
    """).fetchall()
    conn.close()

    print(f"\n✅ Procesadas: {procesados} apuestas")
    print(f"📈 Tendencias generadas: {len(rows)}\n")
    print("=" * 55)

    if not rows:
        print("⚠️  No se generaron tendencias. Revisa los datos de bet_tracking.")
        return

    # Agrupar por liga
    ligas = {}
    for r in rows:
        l = r["liga"]
        if l not in ligas:
            ligas[l] = []
        ligas[l].append(r)

    for nombre_liga, mercados in ligas.items():
        print(f"\n🏆 {nombre_liga}")
        print("-" * 45)
        for m in mercados:
            emoji = "🟢" if m["precision_pct"] >= 58 else "🟡" if m["precision_pct"] >= 48 else "🔴"
            barra = "█" * int(m["precision_pct"] / 10) + "░" * (10 - int(m["precision_pct"] / 10))
            print(f"  {emoji} {m['mercado']:<30} {m['precision_pct']:5.1f}% [{barra}] ({m['aciertos']}/{m['total']})")

    print(f"\n{'=' * 55}")
    print("💡 Leyenda: 🟢 ≥58% (Confiable) | 🟡 48-57% (Neutral) | 🔴 <48% (Evitar)")
    print("⚡ Las tendencias ya están activas — el bot las usa en el próximo análisis.")

if __name__ == "__main__":
    main()
