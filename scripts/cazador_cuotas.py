"""
🎯 CAZADOR DE CUOTAS — Betplay vs Pinnacle
Corre local, muestra todo en consola.
Sin Telegram, sin base de datos. Solo caza.
"""

import requests
import time
import json
from datetime import datetime
from collections import defaultdict

# ═══════════════════════════════════════
# CONFIGURACIÓN
# ═══════════════════════════════════════

BRECHA_MINIMA = 0.15          # mínimo para considerar brecha explotable
CAIDA_CASHOUT = 0.10          # cuánto debe caer para avisar cashout
INTERVALO_SCAN = 60           # segundos entre scans completos
INTERVALO_SEGUIMIENTO = 20    # segundos entre checks de cuotas en seguimiento

# ═══════════════════════════════════════
# BETPLAY / KAMBI
# ═══════════════════════════════════════

KAMBI_BASE = "https://us1.offering-api.kambicdn.com/offering/v2018/betplay"
KAMBI_HEADERS = {
    "origin": "https://betplay.com.co",
    "referer": "https://betplay.com.co/",
    "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15",
    "accept": "*/*",
}

# ═══════════════════════════════════════
# PINNACLE
# ═══════════════════════════════════════

PINNACLE_HEADERS = {
    "X-API-Key": "CmX2KcMrXuFmNg6YFbmTxE0y9CIrOi0R",
    "X-Device-UUID": "21be1905-091781a4-95d7d940-0ba711de",
    "Referer": "https://www.pinnacle.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

# ═══════════════════════════════════════
# ESTADO EN MEMORIA
# ═══════════════════════════════════════

historial = defaultdict(list)   # outcome_id → [(ts, odds), ...]
en_seguimiento = {}             # outcome_id → {odds_entrada, home, away, mercado, label}
alertas_vistas = set()          # para no repetir alertas


# ═══════════════════════════════════════
# BETPLAY — FUNCIONES
# ═══════════════════════════════════════

def obtener_eventos_betplay():
    """Trae todos los partidos de fútbol disponibles en Betplay."""
    try:
        url = f"{KAMBI_BASE}/listView/football/all/all/all.json"
        params = {
            "lang": "es_CO",
            "market": "CO",
            "ncid": int(time.time() * 1000),
        }
        r = requests.get(url, headers=KAMBI_HEADERS, params=params, timeout=15)
        if r.status_code != 200:
            print(f"  [Betplay] Error {r.status_code}")
            return []

        data = r.json()
        eventos = []

        for item in data.get("events", []):
            evento = item.get("event", {})
            betoffers = item.get("betOffers", [])
            if not evento or not betoffers:
                continue

            home = evento.get("homeName", "")
            away = evento.get("awayName", "")
            liga = evento.get("group", "")
            event_id = evento.get("id")

            for offer in betoffers:
                tipo = offer.get("betOfferType", {}).get("englishLabel", "")

                # Solo 1X2 por ahora — el más fácil de comparar con Pinnacle
                if tipo != "MATCH_WINNER":
                    continue

                for outcome in offer.get("outcomes", []):
                    odds = outcome.get("odds", 0) / 1000  # Kambi usa milliodds
                    if odds < 1.3:
                        continue

                    label = outcome.get("label", "")
                    eventos.append({
                        "event_id": event_id,
                        "outcome_id": outcome.get("id"),
                        "home": home,
                        "away": away,
                        "liga": liga,
                        "mercado": tipo,
                        "label": label,
                        "odds_betplay": odds,
                    })

        return eventos

    except Exception as e:
        print(f"  [Betplay] Excepción: {e}")
        return []


def obtener_cuotas_directas_betplay(outcome_ids: list) -> dict:
    """Consulta cuotas actualizadas para outcomes específicos."""
    if not outcome_ids:
        return {}
    try:
        params = [("id", oid) for oid in outcome_ids]
        params += [("includeParticipants", "true"), ("lang", "es_CO"), ("market", "CO")]
        r = requests.get(
            f"{KAMBI_BASE}/betoffer/outcome",
            headers=KAMBI_HEADERS,
            params=params,
            timeout=10
        )
        if r.status_code != 200:
            return {}

        resultado = {}
        for o in r.json().get("outcomes", []):
            resultado[o["id"]] = {
                "odds": o.get("odds", 0) / 1000,
                "status": o.get("status", ""),
            }
        return resultado

    except Exception as e:
        print(f"  [Betplay Direct] Error: {e}")
        return {}


# ═══════════════════════════════════════
# PINNACLE — FUNCIONES
# ═══════════════════════════════════════

def obtener_ligas_pinnacle_futbol() -> list:
    """Trae las ligas de fútbol disponibles en Pinnacle."""
    try:
        url = "https://guest.api.arcadia.pinnacle.com/0.1/sports/29/leagues"
        params = {"brandId": 0}
        r = requests.get(url, headers=PINNACLE_HEADERS, params=params, timeout=15)
        if r.status_code != 200:
            return []
        return r.json()
    except Exception as e:
        print(f"  [Pinnacle Ligas] Error: {e}")
        return []


def obtener_matchups_pinnacle(league_id: int) -> list:
    """Trae los partidos de una liga en Pinnacle."""
    try:
        url = f"https://guest.api.arcadia.pinnacle.com/0.1/leagues/{league_id}/matchups"
        params = {"brandId": 0}
        r = requests.get(url, headers=PINNACLE_HEADERS, params=params, timeout=15)
        if r.status_code != 200:
            return []
        return r.json()
    except Exception as e:
        print(f"  [Pinnacle Matchups] Error: {e}")
        return []


def obtener_cuotas_pinnacle(matchup_id: int) -> dict:
    """
    Trae cuotas 1X2 de un partido específico en Pinnacle.
    Retorna: {"home": X, "draw": X, "away": X}
    """
    try:
        url = f"https://guest.api.arcadia.pinnacle.com/0.1/matchups/{matchup_id}/markets/related/straight"
        params = {"brandId": 0}
        r = requests.get(url, headers=PINNACLE_HEADERS, params=params, timeout=10)
        if r.status_code != 200:
            return {}

        data = r.json()
        resultado = {}

        for market in data:
            if market.get("type") != "moneyline":
                continue
            for price in market.get("prices", []):
                designation = price.get("designation", "")
                odds = price.get("price", 0)
                if designation == "home":
                    resultado["home"] = odds
                elif designation == "draw":
                    resultado["draw"] = odds
                elif designation == "away":
                    resultado["away"] = odds

        return resultado

    except Exception as e:
        print(f"  [Pinnacle Cuotas] Error: {e}")
        return {}


def construir_mapa_pinnacle() -> dict:
    """
    Construye un mapa de todos los partidos de Pinnacle con sus cuotas.
    Formato: {"home|away": {"home": X, "draw": X, "away": X, "matchup_id": X}}
    """
    print("  [Pinnacle] Cargando ligas...")
    ligas = obtener_ligas_pinnacle_futbol()

    # Ligas principales — para no hacer miles de llamadas
    # IDs conocidos de Kambi/Pinnacle para ligas top
    ligas_top = [
        l for l in ligas
        if any(nombre in l.get("name", "").lower() for nombre in [
            "champions", "premier", "laliga", "liga", "bundesliga",
            "serie a", "ligue 1", "colombia", "dimayor", "eredivisie",
            "primera", "superliga"
        ])
    ]

    if not ligas_top:
        ligas_top = ligas[:20]  # Si no filtra, toma las primeras 20

    print(f"  [Pinnacle] {len(ligas_top)} ligas a escanear...")

    mapa = {}
    for liga in ligas_top:
        liga_id = liga.get("id")
        matchups = obtener_matchups_pinnacle(liga_id)
        time.sleep(0.3)  # no spamear

        for m in matchups:
            mid = m.get("id")
            home = m.get("home", {}).get("name", "")
            away = m.get("away", {}).get("name", "")
            if not home or not away:
                continue

            cuotas = obtener_cuotas_pinnacle(mid)
            if cuotas:
                key = f"{home}|{away}".lower()
                mapa[key] = {**cuotas, "matchup_id": mid, "home": home, "away": away}
            time.sleep(0.2)

    print(f"  [Pinnacle] {len(mapa)} partidos con cuotas cargados")
    return mapa


def buscar_en_pinnacle(home: str, away: str, mapa: dict) -> dict:
    """Busca cuotas en el mapa de Pinnacle usando fuzzy matching."""
    # Exacto
    key = f"{home}|{away}".lower()
    if key in mapa:
        return mapa[key]

    # Fuzzy — por palabras
    home_w = set(home.lower().split())
    away_w = set(away.lower().split())

    mejor = None
    mejor_score = 0

    for k, data in mapa.items():
        partes = k.split("|")
        if len(partes) != 2:
            continue
        kh, ka = partes
        score = len(home_w & set(kh.split())) + len(away_w & set(ka.split()))
        if score > mejor_score and score >= 2:
            mejor_score = score
            mejor = data

    return mejor or {}


# ═══════════════════════════════════════
# DETECCIÓN Y DISPLAY
# ═══════════════════════════════════════

def registrar_historial(outcome_id, odds):
    historial[outcome_id].append({"ts": time.time(), "odds": odds})
    if len(historial[outcome_id]) > 30:
        historial[outcome_id] = historial[outcome_id][-30:]


def detectar_movimiento(outcome_id) -> dict:
    hist = historial[outcome_id]
    if len(hist) < 2:
        return {"bajando": False, "bajada": 0}
    primera = hist[0]["odds"]
    ultima = hist[-1]["odds"]
    return {
        "bajando": primera > ultima + 0.03,
        "bajada": round(primera - ultima, 3),
        "desde": primera,
        "actual": ultima,
    }


def imprimir_brecha(evento, odds_pinnacle, cuota_pinnacle_tipo, brecha, movimiento):
    hora = datetime.now().strftime("%H:%M:%S")
    sep = "═" * 52
    mov = ""
    if movimiento["bajando"]:
        mov = f"\n  ⚡ YA BAJANDO: {movimiento['desde']:.3f} → {movimiento['actual']:.3f} (-{movimiento['bajada']})"

    print(f"\n{sep}")
    print(f"  🎯  BRECHA DETECTADA — {hora}")
    print(sep)
    print(f"  ⚽  {evento['home']} vs {evento['away']}")
    print(f"  🏆  {evento['liga']}")
    print(f"  📌  Selección: {evento['label']}")
    print(f"  ─────────────────────────────────────────")
    print(f"  🟢  Betplay:  {evento['odds_betplay']:.3f}")
    print(f"  🔵  Pinnacle: {odds_pinnacle:.3f}  ({cuota_pinnacle_tipo})")
    print(f"  📊  Brecha:  +{brecha:.3f}")
    print(f"{mov}")
    print(f"  ─────────────────────────────────────────")
    print(f"  💡  Entra en Betplay. Espera que regule hacia {odds_pinnacle:.2f}")
    print(f"  💡  Al bajar {CAIDA_CASHOUT} puntos → haz cashout")
    print(sep)


def imprimir_cashout(outcome_id, datos):
    hora = datetime.now().strftime("%H:%M:%S")
    hist = historial[outcome_id]
    actual = hist[-1]["odds"] if hist else datos["odds_entrada"]
    caida = datos["odds_entrada"] - actual
    sep = "═" * 52
    print(f"\n{sep}")
    print(f"  ⬇️   CONSIDERA CASHOUT — {hora}")
    print(sep)
    print(f"  ⚽  {datos['home']} vs {datos['away']}")
    print(f"  📌  {datos['label']}")
    print(f"  ─────────────────────────────────────────")
    print(f"  📈  Entraste:  {datos['odds_entrada']:.3f}")
    print(f"  📉  Ahora:     {actual:.3f}")
    print(f"  🔻  Caída:    -{caida:.3f} puntos")
    print(f"  ─────────────────────────────────────────")
    print(f"  💰  Si haces cashout ahora cobras la diferencia")
    print(sep)


# ═══════════════════════════════════════
# SCAN PRINCIPAL
# ═══════════════════════════════════════

def scan_completo(mapa_pinnacle: dict):
    hora = datetime.now().strftime("%H:%M:%S")
    print(f"\n[{hora}] 🔍 Escaneando Betplay...")

    eventos = obtener_eventos_betplay()
    if not eventos:
        print("  Sin eventos de Betplay.")
        return

    brechas = 0
    for ev in eventos:
        oid = ev["outcome_id"]
        odds_bp = ev["odds_betplay"]
        registrar_historial(oid, odds_bp)

        # Buscar en Pinnacle
        pinn = buscar_en_pinnacle(ev["home"], ev["away"], mapa_pinnacle)
        if not pinn:
            continue

        # Mapear label de Betplay a home/draw/away
        label = ev["label"].lower()
        if "1" in label or ev["home"].lower() in label:
            odds_pinn = pinn.get("home", 0)
            tipo = "Local"
        elif "x" in label or "empate" in label or "draw" in label:
            odds_pinn = pinn.get("draw", 0)
            tipo = "Empate"
        elif "2" in label or ev["away"].lower() in label:
            odds_pinn = pinn.get("away", 0)
            tipo = "Visitante"
        else:
            continue

        if not odds_pinn:
            continue

        brecha = odds_bp - odds_pinn
        movimiento = detectar_movimiento(oid)

        if brecha >= BRECHA_MINIMA:
            brechas += 1
            alerta_key = f"{oid}_{odds_bp:.3f}"
            if alerta_key not in alertas_vistas:
                alertas_vistas.add(alerta_key)
                imprimir_brecha(ev, odds_pinn, tipo, brecha, movimiento)

                # Agregar a seguimiento
                en_seguimiento[oid] = {
                    "odds_entrada": odds_bp,
                    "home": ev["home"],
                    "away": ev["away"],
                    "mercado": ev["mercado"],
                    "label": ev["label"],
                    "liga": ev["liga"],
                    "ts": time.time(),
                }

    print(f"  [{hora}] {len(eventos)} outcomes | {brechas} brechas | {len(en_seguimiento)} en seguimiento")


def scan_seguimiento():
    if not en_seguimiento:
        return

    cuotas = obtener_cuotas_directas_betplay(list(en_seguimiento.keys()))

    for oid, datos in list(en_seguimiento.items()):
        if oid not in cuotas:
            continue

        odds_actual = cuotas[oid]["odds"]
        registrar_historial(oid, odds_actual)

        caida = datos["odds_entrada"] - odds_actual

        if caida >= CAIDA_CASHOUT:
            alerta_key = f"cashout_{oid}_{round(odds_actual, 3)}"
            if alerta_key not in alertas_vistas:
                alertas_vistas.add(alerta_key)
                imprimir_cashout(oid, datos)

        # Remover si está cerrado
        if cuotas[oid].get("status") in ("CLOSED", "SUSPENDED"):
            print(f"  [Seguimiento] Removido {datos['home']} vs {datos['away']} — cerrado")
            del en_seguimiento[oid]


# ═══════════════════════════════════════
# MAIN
# ═══════════════════════════════════════

def main():
    print("╔══════════════════════════════════════════════╗")
    print("║     🎯 CAZADOR DE CUOTAS — Betplay vs PIN    ║")
    print("╠══════════════════════════════════════════════╣")
    print(f"║  Brecha mínima:     {BRECHA_MINIMA}                       ║")
    print(f"║  Aviso cashout:     -{CAIDA_CASHOUT}                      ║")
    print(f"║  Intervalo scan:    {INTERVALO_SCAN}s                      ║")
    print("╚══════════════════════════════════════════════╝")
    print("\nPresiona Ctrl+C para detener\n")

    # Cargar Pinnacle una vez al inicio (y cada 30 min)
    print("📡 Cargando cuotas de Pinnacle (puede tomar 1-2 min)...")
    mapa_pinnacle = construir_mapa_pinnacle()

    if not mapa_pinnacle:
        print("\n⚠️  No se pudo cargar Pinnacle.")
        print("   Posibles causas:")
        print("   1. La VPN no está activa — activa la VPN de México")
        print("   2. El X-API-Key expiró — repite el proceso de captura en Pinnacle")
        print("   3. Sin conexión a internet")
        return

    ultimo_scan = 0
    ultimo_scan_pinnacle = time.time()
    ultimo_seguimiento = 0

    while True:
        try:
            ahora = time.time()

            # Recargar Pinnacle cada 30 minutos
            if ahora - ultimo_scan_pinnacle >= 1800:
                print("\n🔄 Actualizando cuotas de Pinnacle...")
                mapa_pinnacle = construir_mapa_pinnacle()
                ultimo_scan_pinnacle = ahora

            # Scan completo cada INTERVALO_SCAN segundos
            if ahora - ultimo_scan >= INTERVALO_SCAN:
                scan_completo(mapa_pinnacle)
                ultimo_scan = ahora

            # Seguimiento cada INTERVALO_SEGUIMIENTO segundos
            if ahora - ultimo_seguimiento >= INTERVALO_SEGUIMIENTO:
                scan_seguimiento()
                ultimo_seguimiento = ahora

            time.sleep(5)

        except KeyboardInterrupt:
            print("\n\n⛔ Cazador detenido. Hasta la próxima.")
            break
        except Exception as e:
            print(f"\n[Error] {e}")
            time.sleep(30)


if __name__ == "__main__":
    main()
