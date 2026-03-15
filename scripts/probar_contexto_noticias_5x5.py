"""
probar_contexto_noticias_5x5.py

Prueba el módulo de noticias/contexto con varios partidos de ligas importantes
para validar si el problema fue el partido o la lógica/fuentes.

Requisitos:
    pip install feedparser

Uso:
    python probar_contexto_noticias_5x5.py
"""

from __future__ import annotations

from pathlib import Path

from contexto_noticias_v1 import analizar_contexto_partido

CASOS = [
    ("Liverpool", "Arsenal", "Premier League"),
    ("Manchester City", "Chelsea", "Premier League"),
    ("Real Madrid", "Barcelona", "LaLiga"),
    ("Atletico Madrid", "Sevilla", "LaLiga"),
    ("Inter", "Juventus", "Serie A"),
    ("Milan", "Napoli", "Serie A"),
    ("Bayern Munich", "Borussia Dortmund", "Bundesliga"),
    ("PSG", "Marseille", "Ligue 1"),
    ("River Plate", "Boca Juniors", "Liga Argentina"),
    ("Flamengo", "Palmeiras", "Brasileirao"),
]

def main():
    lines = []
    print("=" * 80)
    print("PRUEBA CONTEXTO NOTICIAS - 10 CASOS")
    print("=" * 80)

    total_con_alerta = 0
    total_con_items = 0

    for i, (local, visitante, torneo) in enumerate(CASOS, 1):
        data = analizar_contexto_partido(local, visitante, torneo=torneo)

        if data.relevant_items > 0:
            total_con_items += 1
        if data.nivel_alerta != "sin_alerta":
            total_con_alerta += 1

        print(f"\n{i}. {local} vs {visitante} | {torneo}")
        print(f"   nivel_alerta={data.nivel_alerta} | cambio_serio={data.cambio_serio_contexto} | items={data.relevant_items}")

        if data.resumen:
            for r in data.resumen[:3]:
                print(f"   - {r}")

        if data.items:
            top = data.items[0]
            print(f"   top: [{top['source']}] {top['title']}")
        else:
            print("   top: sin coincidencias")

        lines.append("=" * 80)
        lines.append(f"{i}. {local} vs {visitante} | {torneo}")
        lines.append(f"nivel_alerta={data.nivel_alerta}")
        lines.append(f"cambio_serio_contexto={data.cambio_serio_contexto}")
        lines.append(f"items_relevantes={data.relevant_items}")
        lines.append("resumen:")
        for r in data.resumen[:5]:
            lines.append(f"- {r}")
        lines.append("top_noticias:")
        if data.items:
            for item in data.items[:3]:
                lines.append(f"* [{item['source']}] {item['title']}")
                lines.append(f"  score={item['score']} | equipos={item['matched_teams']} | torneo={item['matched_torneo']}")
                lines.append(f"  hard={item['hard_flags']} | amb={item['ambience_flags']}")
                lines.append(f"  {item['link']}")
        else:
            lines.append("* sin coincidencias")
        lines.append("")

    print("\n" + "=" * 80)
    print("RESUMEN GLOBAL")
    print("=" * 80)
    print(f"Casos con items relevantes: {total_con_items}/{len(CASOS)}")
    print(f"Casos con alerta: {total_con_alerta}/{len(CASOS)}")

    if total_con_items == 0:
        print("VEREDICTO: no está encontrando casi nada. Hay que mejorar fuentes/aliases.")
    elif total_con_items < 4:
        print("VEREDICTO: encuentra poco. La idea sirve, pero la v1 está floja.")
    else:
        print("VEREDICTO: la idea sí está viva; toca afinar calidad y señales.")

    Path("resultado_prueba_contexto_noticias_5x5.txt").write_text("\n".join(lines), encoding="utf-8")
    print("Archivo guardado: resultado_prueba_contexto_noticias_5x5.txt")


if __name__ == "__main__":
    main()
