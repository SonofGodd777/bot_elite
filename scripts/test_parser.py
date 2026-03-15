"""Test del parser corregido con datos reales del reporte de Sportmonks"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Simular un reporte real como lo genera sportmonks.py
reporte_simulado = """
PARTIDO: Vasco DA Gama vs Palmeiras
LIGA: 🇧🇷 Brasileirão Serie A
HORA: 17:30 | 🕐 Sin empezar

▬▬▬ STATS TEMPORADA ▬▬▬
📈 STATS TEMPORADA Vasco DA Gama:
  PJ: 28 (Casa 14 | Fuera 14)
  Casa: 3V 4E 7D | Fuera: 1V 4E 9D
  Goles favor: 21 total (0.75/p) | Casa: 12 (0.86/p) | Fuera: 9 (0.64/p)
  Goles contra: 46 total (1.64/p)
  Tarjetas: 72 amarillas (2.6/p) + 4 rojas

📈 STATS TEMPORADA Palmeiras:
  PJ: 28 (Casa 14 | Fuera 14)
  Goles favor: 84 total (3.0/p) | Casa: 48 (3.43/p) | Fuera: 36 (2.57/p)
  Goles contra: 28 total (1.0/p)
  Tarjetas: 48 amarillas (1.7/p) + 2 rojas

▬▬▬ PROMEDIOS CORNERS/TARJETAS ▬▬▬
📐 Vasco DA Gama (últimos 10p):
  Corners: 4.2 favor / 5.8 contra
  Tarjetas: 2.6 por partido
📐 Palmeiras (últimos 10p):
  Corners: 5.5 favor / 4.0 contra
  Tarjetas: 1.7 por partido
"""

from ai_engine import _extraer_promedios_reporte
datos = _extraer_promedios_reporte(reporte_simulado)

print("=== RESULTADO DEL PARSER ===")
print(f"Home: {datos['home_name']}")
print(f"Away: {datos['away_name']}")
print(f"home_goals_avg: {datos['home_goals_avg']} (esperado: 0.75)")
print(f"away_goals_avg: {datos['away_goals_avg']} (esperado: 3.0)")
print(f"home_corners_avg: {datos['home_corners_avg']} (esperado: 4.2)")
print(f"away_corners_avg: {datos['away_corners_avg']} (esperado: 5.5)")
print(f"home_corners_contra_avg: {datos['home_corners_contra_avg']} (esperado: 5.8)")
print(f"away_corners_contra_avg: {datos['away_corners_contra_avg']} (esperado: 4.0)")
print(f"home_cards_avg: {datos['home_cards_avg']} (esperado: 2.6)")
print(f"away_cards_avg: {datos['away_cards_avg']} (esperado: 1.7)")

# Verificar si el parser extrae bien
errores = 0
if abs(datos['home_goals_avg'] - 0.75) > 0.01:
    print(f"\n❌ ERROR home_goals_avg: obtuvo {datos['home_goals_avg']}, esperaba 0.75")
    errores += 1
else:
    print(f"\n✅ home_goals_avg correcto: {datos['home_goals_avg']}")

if abs(datos['away_goals_avg'] - 3.0) > 0.01:
    print(f"❌ ERROR away_goals_avg: obtuvo {datos['away_goals_avg']}, esperaba 3.0")
    errores += 1
else:
    print(f"✅ away_goals_avg correcto: {datos['away_goals_avg']}")

if errores == 0:
    print("\n🎉 PARSER CORREGIDO FUNCIONA - extraerá promedios correctamente!")
    
# Ahora testear las probabilidades que generaría con estos datos
from poisson_engine import calcular_goles_esperados, probabilidades_goles, calcular_valor
home_xg, away_xg = calcular_goles_esperados(
    datos['home_goals_avg'], datos['home_conceded_avg'] if 'home_conceded_avg' in datos else 1.0,
    datos['away_goals_avg'], datos['away_conceded_avg'] if 'away_conceded_avg' in datos else 1.0
)
goles = probabilidades_goles(home_xg, away_xg)
print(f"\n=== PROBABILIDADES POISSON ===")
print(f"xG: Vasco {home_xg:.2f} | Palmeiras {away_xg:.2f}")
print(f"Victoria Palmeiras: {goles['away_win']}%")
print(f"Over 2.5 Goles: {goles['over_25']}%")
print(f"Over 1.5 Goles: {goles['over_15']}%")
# Ver si habría valor vs cuota típica de Palmeiras gana @1.30-1.50
for cuota_test in [1.30, 1.40, 1.50]:
    val = calcular_valor(goles['away_win'], cuota_test)
    print(f"  Palmeiras gana @{cuota_test}: VALOR {val:+.1f}% {'✅' if val >= 5 else '❌'}")
