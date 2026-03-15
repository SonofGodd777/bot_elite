import sys
import os
import json

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sportmonks
from ai_engine import normalizar_nombre

def test_matching():
    fid = 1528319
    alineaciones = sportmonks.obtener_alineaciones(fid)
    titulares = []
    if alineaciones:
        for t in alineaciones:
            if "startXI" in t and isinstance(t["startXI"], list):
                for p in t["startXI"]:
                    if isinstance(p, dict) and "player" in p and isinstance(p["player"], dict):
                        titulares.append(p["player"])
    
    with open('scripts/odds_debug_dump.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
        
    mercados_jugadores = []
    for p in data.get('odds', []):
        for b in p.get('bookmakers', []):
            if b['name'] == 'Bet365':
                for m in b.get('bets', []):
                    m_name = str(m.get("name", "")).lower()
                    if "player" in m_name and "shot" in m_name:
                        for val in m.get("values", []):
                            mercados_jugadores.append(val)
                            
    matches = 0
    print(f"Total titulares: {len(titulares)}")
    print(f"Total props Bet365: {len(mercados_jugadores)}")
    
    for jugador in titulares:
        j_name_norm = normalizar_nombre(jugador.get("name", ""))
        for prop in mercados_jugadores:
            prop_name_norm = normalizar_nombre(str(prop.get("value", "")))
            if j_name_norm in prop_name_norm or any(n in prop_name_norm for n in j_name_norm.split() if len(n)>3):
                if "0.5" in prop_name_norm and "under" not in prop_name_norm:
                    print(f"MATCH: {jugador.get('name')} --> {prop.get('value')}")
                    matches += 1
                    
    print(f"Total Matches: {matches}")
    print("\nEjemplos de nombres de jugadores (Titulares):")
    for j in titulares[:5]:
        print(f" - {j.get('name')} -> norm: '{normalizar_nombre(j.get('name', ''))}'")
        
    print("\nEjemplos de props Bet365:")
    for prop in mercados_jugadores[:5]:
        print(f" - {prop.get('value')} -> norm: '{normalizar_nombre(str(prop.get('value', '')))}'")

if __name__ == "__main__":
    test_matching()
