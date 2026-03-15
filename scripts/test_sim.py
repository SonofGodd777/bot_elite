import os
import sqlite3
import pandas as pd
from ai_engine import _buscar_jugadores_sofascore, calcular_mercados_con_valor
import traceback

print("=== INICIANDO SIMULACION AUTOCRITICA ===")

# 1. Probar el filtro estricto de equipo
try:
    print("\n[1] Probando filtro estricto de jugadores por equipo (ej. Real Madrid vs Barcelona)...")
    jugadores = _buscar_jugadores_sofascore("Real Madrid", "Barcelona", "La Liga")
    
    print(f"Jugadores encontrados: {len(jugadores)}")
    if len(jugadores) > 0:
        for j in jugadores[:5]:
            print(f" -> {j['jugador']} | Equipo: {j['equipo']} | Tiros/p: {j['avg_disparos']} | Amarillas: {j['avg_amarillas']}")
    else:
        print(" -> No se encontraron jugadores (puede ser normal si la DB es de otras ligas).")
except Exception as e:
    print(f"❌ Error en radar de jugadores: {e}")
    traceback.print_exc()

# 2. Probar calcular_mercados_con_valor (simulando reporte API)
try:
    print("\n[2] Probando cálculo de mercados con Poisson y Valor...")
    reporte_falso = """
PARTIDO: Arsenal vs Chelsea
LIGA: Premier League
HORA: 2024-03-25 15:00
    
=== PROMEDIOS LIGA ===
Arsenal:
- Goles Favor: 2.1
- Goles Contra: 0.8
- Corners Favor: 6.5
- Tarjetas: 1.5

Chelsea:
- Goles Favor: 1.5
- Goles Contra: 1.2
- Corners Favor: 5.0
- Tarjetas: 2.5
    
=== CUOTAS API ===
home: @1.85
draw: @3.60
away: @4.20
over 2.5 @1.75
yes both @1.66
"""
    
    resultado = calcular_mercados_con_valor(reporte_falso, modo="grinding")
    mercados = resultado.get("mercados", [])
    
    print(f"Mercados de Valor (+EV) encontrados: {len(mercados)}")
    for m in mercados:
        print(f" -> [{m['tipo']}] {m['nombre']} | Prob real: {m['prob_poisson']}% | Cuota: {m['cuota']} | Valor: +{m['valor']}%")
        
    print("\n--- Goles Crudos Poisson (Sin filtro) ---")
    goles = resultado.get("goles", {})
    for k, v in goles.items():
        if "xg" not in k:
            print(f" {k}: {v}%")
except Exception as e:
    print(f"❌ Error en cálculo de mercados: {e}")
    traceback.print_exc()

print("\n=== SIMULACION COMPLETADA ===")
