"""
🔍 TEST — Verificar cuotas Bet365 en API-Football
Corre esto y pega el resultado para confirmar acceso
"""
import requests
import json
import sys
import os

# ── Importar key desde config ──
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from config import APIFOOTBALL_KEY, APIFOOTBALL_BASE
except ImportError:
    print("❌ No se encontró config.py — poniendo key manual:")
    APIFOOTBALL_KEY = "TU_KEY_AQUI"
    APIFOOTBALL_BASE = "https://v3.football.api-sports.io"

headers = {
    "x-apisports-key": APIFOOTBALL_KEY,
    "Accept": "application/json"
}

def get(endpoint, params={}):
    url = f"{APIFOOTBALL_BASE}/{endpoint}"
    r = requests.get(url, headers=headers, params=params, timeout=15)
    return r.json()

# ── 1. Ver bookmakers disponibles ──
print("=" * 60)
print("1️⃣  BOOKMAKERS DISPONIBLES EN TU PLAN:")
print("=" * 60)
data = get("odds/bookmakers")
bookmakers = data.get("response", [])
for bk in bookmakers[:20]:
    print(f"   ID: {bk.get('id'):4} | {bk.get('name')}")

# ── 2. Buscar si Bet365 está disponible ──
print("\n" + "=" * 60)
bet365_ids = [bk for bk in bookmakers if "bet365" in bk.get("name", "").lower()]
if bet365_ids:
    print(f"✅ BET365 DISPONIBLE: ID = {bet365_ids[0].get('id')}")
else:
    print("❌ Bet365 NO aparece en tu lista de bookmakers")
    # Buscar el más parecido
    similares = [bk for bk in bookmakers if any(
        x in bk.get("name", "").lower() for x in ["bet", "365", "william", "bwin", "pinnacle"]
    )]
    if similares:
        print("   Alternativas disponibles:")
        for bk in similares:
            print(f"   ID: {bk.get('id')} | {bk.get('name')}")

# ── 3. Probar con un fixture real — Champions League reciente ──
print("\n" + "=" * 60)
print("2️⃣  PROBANDO ODDS CON FIXTURE REAL (Champions League):")
print("=" * 60)

# Buscar un fixture reciente de Champions
fixtures_data = get("fixtures", {
    "league": 2,        # Champions League
    "season": 2024,
    "last": 5
})
fixtures = fixtures_data.get("response", [])
if not fixtures:
    print("❌ Sin fixtures — probando con fixture_id conocido")
    fixture_id = 1208937  # fallback
else:
    fixture_id = fixtures[0].get("fixture", {}).get("id")
    home = fixtures[0].get("teams", {}).get("home", {}).get("name", "?")
    away = fixtures[0].get("teams", {}).get("away", {}).get("name", "?")
    print(f"   Fixture: {home} vs {away} (ID: {fixture_id})")

# ── 4. Odds SIN filtro de bookmaker ──
print("\n📋 ODDS SIN FILTRO:")
odds_data = get("odds", {"fixture": fixture_id})
odds = odds_data.get("response", [])
if odds:
    for bk_data in odds[:1]:
        for bk in bk_data.get("bookmakers", [])[:5]:
            print(f"   Bookmaker: {bk.get('name')} (ID: {bk.get('id')})")
            for bet in bk.get("bets", [])[:3]:
                market = bet.get("name")
                vals = [f"{v.get('value')}@{v.get('odd')}" for v in bet.get("values", [])[:3]]
                print(f"      {market}: {' | '.join(vals)}")
else:
    print("   ❌ Sin odds disponibles")
    print(f"   Errors: {odds_data.get('errors', {})}")
    print(f"   Results: {odds_data.get('results', 0)}")

# ── 5. Odds CON filtro Bet365 (ID=6) ──
print("\n📋 ODDS FILTRADO POR BET365 (bookmaker=6):")
odds_b365 = get("odds", {"fixture": fixture_id, "bookmaker": 6})
odds_b365_list = odds_b365.get("response", [])
if odds_b365_list:
    print("✅ ¡BET365 DISPONIBLE!")
    for bk_data in odds_b365_list[:1]:
        for bk in bk_data.get("bookmakers", [])[:1]:
            print(f"   Bookmaker: {bk.get('name')}")
            for bet in bk.get("bets", []):
                market = bet.get("name")
                vals = [f"{v.get('value')}@{v.get('odd')}" for v in bet.get("values", [])]
                print(f"   📌 {market}: {' | '.join(vals)}")
else:
    print("❌ Bet365 NO disponible con bookmaker=6")
    print(f"   Quota restante: {odds_b365.get('response', [])}")

# ── 6. Ver cuántas llamadas quedan ──
print("\n" + "=" * 60)
print("3️⃣  ESTADO DE TU PLAN:")
status = get("status")
account = status.get("response", {}).get("account", {})
sub = status.get("response", {}).get("subscription", {})
reqs = status.get("response", {}).get("requests", {})
print(f"   Plan: {sub.get('plan', '?')}")
print(f"   Llamadas hoy: {reqs.get('current', '?')} / {reqs.get('limit_day', '?')}")
print(f"   Llamadas restantes: {reqs.get('limit_day', 0) - reqs.get('current', 0)}")

print("\n" + "=" * 60)
print("✅ TEST COMPLETO — Pega este resultado en el chat")
print("=" * 60)
input("\nPresiona Enter para cerrar...")
