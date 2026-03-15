import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Mock Telegram Bot
class MockMessage:
    def __init__(self, chat_id):
        self.chat = type('Chat', (), {'id': chat_id})()

class MockBot:
    def send_message(self, chat_id, text, parse_mode=None):
        print(f"\n[TELEGRAM A {chat_id}] ({parse_mode}):\n{text}")

import bot
bot.bot = MockBot()

# Forzar busqueda de partidos proximos (Hackear datetime en bot.py)
import datetime
import sportmonks

print("--- OBTENIENDO PARTIDOS HOY ---")
partidos = sportmonks.obtener_partidos_hoy()
print(f"Total partidos hoy: {len(partidos)}")

# Buscar el primer partido que empiece en mas de 10 min para probar
target = None
for p in partidos:
    if not p.get("en_vivo") and p.get("fixture_id"):
        target = p
        break

if target:
    print(f"\nProbando Sniper con: {target['home_name']} vs {target['away_name']} (ID: {target['fixture_id']})")
    from ai_engine import calcular_sniper_partido
    
    # Esto llamara a Alineaciones y a Odds
    res = calcular_sniper_partido(target['fixture_id'], target['home_name'], target['away_name'], target['league_id'])
    
    if res:
        print("\n[RESULTADO SNIPER]")
        print(res)
    else:
        print("\n[RESULTADO SNIPER] Vacio (es normal si no hay alineaciones aun o no hay cuotas de jugadores)")
else:
    print("No hay partidos futuros hoy para probar.")

