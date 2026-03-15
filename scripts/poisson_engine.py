"""
🧮 MOTOR POISSON — Probabilidades REALES, no inventadas
Calcula: Over/Under goles, BTTS, 1X2, Corners, Tarjetas, Jugadores
"""
import math
from typing import Dict, List, Tuple


def poisson_prob(lam: float, k: int) -> float:
    """Probabilidad de exactamente k eventos con tasa lambda"""
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return (lam ** k) * math.exp(-lam) / math.factorial(k)


def poisson_over(lam: float, linea: float) -> float:
    """P(X > linea). Ej: Over 2.5 goles"""
    k_max = int(linea)  # Para 2.5 → k_max = 2, sumamos P(0)+P(1)+P(2)
    prob_under = sum(poisson_prob(lam, k) for k in range(k_max + 1))
    return 1.0 - prob_under


def poisson_under(lam: float, linea: float) -> float:
    """P(X < linea). Ej: Under 2.5 goles"""
    return 1.0 - poisson_over(lam, linea)


# ═══════════════════════════════════════════
# GOLES — Over/Under + 1X2
# ═══════════════════════════════════════════

def calcular_goles_esperados(
    home_scored_avg: float, home_conceded_avg: float,
    away_scored_avg: float, away_conceded_avg: float,
    league_avg_goals: float = 2.5,
    xg_home_real: float = 0, xg_away_real: float = 0,
    es_elite: bool = False
) -> Tuple[float, float]:
    """
    Calcula goles esperados para cada equipo.
    Si hay xG REAL de SofaScore, lo mezcla con Poisson (70% xG real, 30% Poisson).
    """
    if league_avg_goals <= 0:
        league_avg_goals = 2.5
    avg_per_team = league_avg_goals / 2.0

    # Fuerza atacante y defensiva relativa
    home_attack = home_scored_avg / avg_per_team if avg_per_team > 0 else 1.0
    home_defense = home_conceded_avg / avg_per_team if avg_per_team > 0 else 1.0
    away_attack = away_scored_avg / avg_per_team if avg_per_team > 0 else 1.0
    away_defense = away_conceded_avg / avg_per_team if avg_per_team > 0 else 1.0

    # Goles esperados por Poisson
    home_xg_poisson = home_attack * away_defense * avg_per_team
    away_xg_poisson = away_attack * home_defense * avg_per_team

    # Si tenemos xG REAL de SofaScore, mezclar (más peso al real)
    if xg_home_real > 0 and xg_away_real > 0:
        home_xg = (xg_home_real * 0.7) + (home_xg_poisson * 0.3)
        away_xg = (xg_away_real * 0.7) + (away_xg_poisson * 0.3)
    else:
        home_xg = home_xg_poisson
        away_xg = away_xg_poisson

    # 🚨 INYECCIÓN DE MALICIA: FILTRO ÉLITE
    if es_elite:
        home_xg = (home_xg * 1.15) * 0.90
        away_xg = (away_xg * 0.85) * 0.90

    # Limitar a rangos razonables
    home_xg = max(0.1, min(home_xg, 5.0))
    away_xg = max(0.1, min(away_xg, 5.0))

    return home_xg, away_xg


def probabilidades_goles(home_xg: float, away_xg: float) -> Dict:
    """
    Calcula TODAS las probabilidades de goles con Poisson.
    Retorna dict con todas las probabilidades.
    """
    total_xg = home_xg + away_xg

    # Matriz de probabilidades (max 8 goles por equipo)
    max_goals = 8
    matrix = {}
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            matrix[(i, j)] = poisson_prob(home_xg, i) * poisson_prob(away_xg, j)

    # 1X2
    home_win = sum(matrix[(i, j)] for i in range(max_goals + 1)
                   for j in range(max_goals + 1) if i > j)
    draw = sum(matrix[(i, j)] for i in range(max_goals + 1)
               for j in range(max_goals + 1) if i == j)
    away_win = sum(matrix[(i, j)] for i in range(max_goals + 1)
                   for j in range(max_goals + 1) if i < j)

    # BTTS
    btts_yes = sum(matrix[(i, j)] for i in range(1, max_goals + 1)
                   for j in range(1, max_goals + 1))
    btts_no = 1.0 - btts_yes

    # Over/Under goles
    over_05 = poisson_over(total_xg, 0.5)
    over_15 = poisson_over(total_xg, 1.5)
    over_25 = poisson_over(total_xg, 2.5)
    over_35 = poisson_over(total_xg, 3.5)
    over_45 = poisson_over(total_xg, 4.5)

    # Doble oportunidad
    home_draw = home_win + draw
    away_draw = away_win + draw
    home_away = home_win + away_win

    return {
        # 1X2
        "home_win": round(home_win * 100, 1),
        "draw": round(draw * 100, 1),
        "away_win": round(away_win * 100, 1),

        # Doble oportunidad
        "home_draw": round(home_draw * 100, 1),
        "away_draw": round(away_draw * 100, 1),
        "home_away": round(home_away * 100, 1),

        # BTTS
        "btts_yes": round(btts_yes * 100, 1),
        "btts_no": round(btts_no * 100, 1),

        # Over/Under goles
        "over_05": round(over_05 * 100, 1),
        "over_15": round(over_15 * 100, 1),
        "over_25": round(over_25 * 100, 1),
        "over_35": round(over_35 * 100, 1),
        "over_45": round(over_45 * 100, 1),
        "under_05": round((1 - over_05) * 100, 1),
        "under_15": round((1 - over_15) * 100, 1),
        "under_25": round((1 - over_25) * 100, 1),
        "under_35": round((1 - over_35) * 100, 1),
        "under_45": round((1 - over_45) * 100, 1),

        # xG
        "home_xg": round(home_xg, 2),
        "away_xg": round(away_xg, 2),
        "total_xg": round(total_xg, 2),
    }


# ═══════════════════════════════════════════
# CORNERS — Estadístico (promedios reales)
# ═══════════════════════════════════════════

def probabilidades_corners(
    home_corners_avg: float, away_corners_avg: float,
    home_corners_contra_avg: float = None, away_corners_contra_avg: float = None
) -> Dict:
    """
    Calcula Over/Under corners con Poisson.
    Usa promedio de corners favor + corners que recibe.
    """
    # Total esperado
    if home_corners_contra_avg is not None and away_corners_contra_avg is not None:
        # Método más preciso: atacante genera + defensa concede
        home_expected = (home_corners_avg + away_corners_contra_avg) / 2
        away_expected = (away_corners_avg + home_corners_contra_avg) / 2
    else:
        home_expected = home_corners_avg
        away_expected = away_corners_avg

    total_expected = home_expected + away_expected

    return {
        "total_expected": round(total_expected, 1),
        "over_75": round(poisson_over(total_expected, 7.5) * 100, 1),
        "over_85": round(poisson_over(total_expected, 8.5) * 100, 1),
        "over_95": round(poisson_over(total_expected, 9.5) * 100, 1),
        "over_105": round(poisson_over(total_expected, 10.5) * 100, 1),
        "over_115": round(poisson_over(total_expected, 11.5) * 100, 1),
        "under_85": round(poisson_under(total_expected, 8.5) * 100, 1),
        "under_95": round(poisson_under(total_expected, 9.5) * 100, 1),
        "under_105": round(poisson_under(total_expected, 10.5) * 100, 1),
    }


# ═══════════════════════════════════════════
# TARJETAS — Estadístico (promedios reales)
# ═══════════════════════════════════════════

def probabilidades_tarjetas(
    home_cards_avg: float, away_cards_avg: float,
    es_derby: bool = False,
    home_fouls_avg: float = 0, away_fouls_avg: float = 0,
    es_elite: bool = False
) -> Dict:
    """
    Calcula Over/Under tarjetas.
    En derbis sube +15%.
    Si tenemos faltas, mejora la predicción (más faltas = más tarjetas).
    """
    total_expected = home_cards_avg + away_cards_avg

    # Si tenemos faltas, ajustar (cada 4 faltas ≈ 1 tarjeta extra)
    if home_fouls_avg > 0 and away_fouls_avg > 0:
        tarjetas_por_faltas = (home_fouls_avg + away_fouls_avg) / 4.0
        # Mezclar: 60% promedios de tarjetas, 40% estimado por faltas
        total_expected = (total_expected * 0.6) + (tarjetas_por_faltas * 0.4)

    if es_derby:
        total_expected *= 1.15  # +15% en derbis

    # 🚨 INYECCIÓN DE MALICIA: FILTRO ÉLITE
    if es_elite:
        total_expected *= 1.15

    return {
        "total_expected": round(total_expected, 1),
        "es_derby": es_derby,
        "over_25": round(poisson_over(total_expected, 2.5) * 100, 1),
        "over_35": round(poisson_over(total_expected, 3.5) * 100, 1),
        "over_45": round(poisson_over(total_expected, 4.5) * 100, 1),
        "over_55": round(poisson_over(total_expected, 5.5) * 100, 1),
        "under_35": round(poisson_under(total_expected, 3.5) * 100, 1),
        "under_45": round(poisson_under(total_expected, 4.5) * 100, 1),
    }


# ═══════════════════════════════════════════
# JUGADORES — Disparos/Goles por partido
# ═══════════════════════════════════════════

def probabilidades_jugador(
    promedio_por_partido: float, tipo: str = "disparos"
) -> Dict:
    """
    Calcula Over/Under para stats de jugador.
    tipo: "disparos", "disparos_arco", "goles", "tarjetas"
    """
    lam = promedio_por_partido

    return {
        "promedio": round(lam, 2),
        "tipo": tipo,
        "over_05": round(poisson_over(lam, 0.5) * 100, 1),
        "over_15": round(poisson_over(lam, 1.5) * 100, 1),
        "over_25": round(poisson_over(lam, 2.5) * 100, 1),
        "over_35": round(poisson_over(lam, 3.5) * 100, 1),
    }


# ═══════════════════════════════════════════
# VALOR — Comparar prob Poisson vs cuota casa
# ═══════════════════════════════════════════

def cuota_a_probabilidad(cuota: float) -> float:
    """Convierte cuota decimal a probabilidad implícita"""
    if cuota <= 1.0:
        return 100.0
    return round((1.0 / cuota) * 100, 1)


def calcular_valor(prob_poisson: float, cuota: float) -> float:
    """
    Calcula valor en %.
    prob_poisson: probabilidad Poisson (ej: 68.2)
    cuota: cuota decimal (ej: 1.70)
    Retorna: valor % (ej: +9.2)
    """
    prob_casa = cuota_a_probabilidad(cuota)
    return round(prob_poisson - prob_casa, 1)


def tiene_valor(prob_poisson: float, cuota: float, min_valor: float = 5.0) -> bool:
    """¿Tiene valor mínimo para recomendar?"""
    return calcular_valor(prob_poisson, cuota) >= min_valor


# ═══════════════════════════════════════════
# KELLY — Cuánto apostar
# ═══════════════════════════════════════════

def kelly_stake(prob_poisson: float, cuota: float, bankroll: float,
                kelly_fraction: float = 0.25) -> float:
    """
    Criterio de Kelly fraccionado.
    prob_poisson: probabilidad real (ej: 0.68)
    cuota: cuota decimal (ej: 1.70)
    bankroll: capital total
    kelly_fraction: fracción de Kelly (0.25 = Kelly/4, más conservador)
    Retorna: monto a apostar
    """
    p = prob_poisson / 100.0  # Convertir a decimal
    q = 1.0 - p
    b = cuota - 1.0  # Ganancia neta por unidad apostada

    if b <= 0 or p <= 0:
        return 0

    kelly = (b * p - q) / b

    if kelly <= 0:
        return 0  # No apostar — sin ventaja

    # Kelly fraccionado (más conservador)
    stake = bankroll * kelly * kelly_fraction

    # Límites de seguridad
    stake = max(0, min(stake, bankroll * 0.10))  # Máximo 10% del bankroll

    return round(stake, -3)  # Redondear a miles


# ═══════════════════════════════════════════
# DETECTOR DE DERBY
# ═══════════════════════════════════════════

def es_derby(h2h_partidos: int, misma_liga: bool = True) -> bool:
    """
    Detecta si es derby basado en frecuencia de enfrentamientos.
    Si se enfrentan 3+ veces en últimos 10, probablemente es derby.
    """
    return h2h_partidos >= 3 and misma_liga


# ═══════════════════════════════════════════
# ANÁLISIS COMPLETO — Todo junto
# ═══════════════════════════════════════════

def analisis_completo(
    home_scored_avg: float, home_conceded_avg: float,
    away_scored_avg: float, away_conceded_avg: float,
    home_corners_avg: float, away_corners_avg: float,
    home_corners_contra_avg: float, away_corners_contra_avg: float,
    home_cards_avg: float, away_cards_avg: float,
    league_avg_goals: float = 2.5,
    derby: bool = False,
    jugadores: list = None,
    es_elite: bool = False
) -> Dict:
    """
    Análisis completo de un partido con TODAS las probabilidades.
    jugadores: lista de dicts con {nombre, disparos_avg, disparos_arco_avg, goles_avg}
    """
    # Goles esperados
    home_xg, away_xg = calcular_goles_esperados(
        home_scored_avg, home_conceded_avg,
        away_scored_avg, away_conceded_avg,
        league_avg_goals,
        es_elite=es_elite
    )

    # Ajuste derby: menos goles, más cerrado
    if derby:
        home_xg *= 0.90  # -10% goles en derbis
        away_xg *= 0.90

    resultado = {
        "goles": probabilidades_goles(home_xg, away_xg),
        "corners": probabilidades_corners(
            home_corners_avg, away_corners_avg,
            home_corners_contra_avg, away_corners_contra_avg
        ),
        "tarjetas": probabilidades_tarjetas(
            home_cards_avg, away_cards_avg, derby, 0, 0, es_elite
        ),
        "es_derby": derby,
    }

    # Jugadores
    if jugadores:
        resultado["jugadores"] = {}
        for j in jugadores:
            nombre = j.get("nombre", "?")
            resultado["jugadores"][nombre] = {
                "disparos": probabilidades_jugador(j.get("disparos_avg", 0), "disparos"),
                "disparos_arco": probabilidades_jugador(j.get("disparos_arco_avg", 0), "disparos_arco"),
                "goles": probabilidades_jugador(j.get("goles_avg", 0), "goles"),
            }

    return resultado


# ═══════════════════════════════════════════
# TEST RÁPIDO
# ═══════════════════════════════════════════

if __name__ == "__main__":
    print("═══ TEST POISSON ENGINE ═══\n")

    # Ejemplo: City vs Forest
    home_xg, away_xg = calcular_goles_esperados(
        home_scored_avg=2.5, home_conceded_avg=0.8,
        away_scored_avg=1.2, away_conceded_avg=1.6,
        league_avg_goals=2.7
    )
    print(f"City xG: {home_xg:.2f} | Forest xG: {away_xg:.2f}")

    probs = probabilidades_goles(home_xg, away_xg)
    print(f"\n1X2: City {probs['home_win']}% | Empate {probs['draw']}% | Forest {probs['away_win']}%")
    print(f"Over 2.5: {probs['over_25']}% | Under 2.5: {probs['under_25']}%")
    print(f"BTTS Sí: {probs['btts_yes']}% | BTTS No: {probs['btts_no']}%")

    # Valor
    print(f"\nOver 2.5 @1.70 → Valor: {calcular_valor(probs['over_25'], 1.70):+.1f}%")
    print(f"BTTS Sí @1.50 → Valor: {calcular_valor(probs['btts_yes'], 1.50):+.1f}%")
    print(f"City gana @1.45 → Valor: {calcular_valor(probs['home_win'], 1.45):+.1f}%")

    # Kelly
    print(f"\nKelly Over 2.5 @1.70 (bankroll $500k): ${kelly_stake(probs['over_25'], 1.70, 500000):,.0f}")

    # Jugador
    print(f"\nHaaland 2.1 disparos/p:")
    j = probabilidades_jugador(2.1, "disparos")
    print(f"  +0.5: {j['over_05']}% | +1.5: {j['over_15']}% | +2.5: {j['over_25']}%")

    # Corners
    print(f"\nCorners (City 6.2/p vs Forest 4.1/p):")
    c = probabilidades_corners(6.2, 4.1, 4.8, 5.5)
    print(f"  Over 9.5: {c['over_95']}% | Over 10.5: {c['over_105']}%")