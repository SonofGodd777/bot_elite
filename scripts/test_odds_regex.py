import json
from sportmonks import obtener_partidos_hoy, obtener_odds, odds_a_texto
from ai_engine import _extraer_cuotas_reporte

def test_odds():
    partidos = obtener_partidos_hoy()
    if not partidos:
        return
        
    for p in partidos[:3]:
        fid = p.get("fixture_id")
        odds_raw = obtener_odds(fid)
        texto = odds_a_texto(odds_raw)
        cuotas = _extraer_cuotas_reporte(texto)
        with open("odds_test_dump.json", "w", encoding="utf-8") as f:
            json.dump(cuotas, f, indent=4)
        break

if __name__ == "__main__":
    test_odds()
