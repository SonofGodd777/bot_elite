import sys
import os
import json

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sportmonks

def test_single_match_odds():
    # Usando el partido de ID 1528319 (Newcastle vs Barcelona) o cualquier otro que vimos en consola
    fid = 1528319
    print(f"Buscando cuotas guardadas (archived) para el partido {fid}...")
    
    odds_data = sportmonks.obtener_odds(fid, en_vivo=False)
    
    # Dump a json
    with open("scripts/odds_debug_dump.json", "w", encoding="utf-8") as f:
        json.dump(odds_data, f, indent=4)
        
    print("Guardado en odds_debug_dump.json. Revisa el archivo para ver que mercados contiene.")

if __name__ == "__main__":
    test_single_match_odds()
