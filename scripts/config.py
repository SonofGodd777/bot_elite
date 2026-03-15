"""
⚙️ CONFIGURACIÓN CENTRAL — BOT ANALISTA ÉLITE v4.0
Poisson calcula. Claude presenta. Kelly distribuye.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# ─── Telegram ───
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
GROUP_CHAT_ID = os.getenv("GROUP_CHAT_ID", "")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "")

# ─── Claude API (Anthropic) — SOLO para presentar, NUNCA calcula ───
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = "claude-sonnet-4-5"            # ✅ Verificado — funciona con tu key
CLAUDE_MODEL_LITE = "claude-haiku-4-5"        # Modelo ligero (más rápido y barato)

# ─── API-Football ───
APIFOOTBALL_KEY = os.getenv("APIFOOTBALL_KEY", "")
APIFOOTBALL_BASE = "https://v3.football.api-sports.io"

# ─── Cache en disco ───
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache_sm")

# ═══════════════════════════════════════════════════════
# LIGAS — 26 ligas con IDs de API-Football + season
# ═══════════════════════════════════════════════════════

LIGAS_TOP = {
    # ═══ COLOMBIA ═══
    239:  {"nombre": "Liga BetPlay",          "pais": "🇨🇴", "tier": 1, "season": 2026},
    240:  {"nombre": "Copa Colombia",         "pais": "🇨🇴", "tier": 2, "season": 2026},

    # ═══ SUDAMÉRICA ═══
    128:  {"nombre": "Liga Profesional",      "pais": "🇦🇷", "tier": 1, "season": 2026},
    131:  {"nombre": "Copa de la Liga",       "pais": "🇦🇷", "tier": 2, "season": 2026},
    71:   {"nombre": "Brasileirão Serie A",   "pais": "🇧🇷", "tier": 1, "season": 2026},
    73:   {"nombre": "Copa do Brasil",        "pais": "🇧🇷", "tier": 2, "season": 2026},
    624:  {"nombre": "Carioca",               "pais": "🇧🇷", "tier": 2, "season": 2026},
    475:  {"nombre": "Paulista A1",           "pais": "🇧🇷", "tier": 2, "season": 2026},

    # ═══ MÉXICO / USA ═══
    262:  {"nombre": "Liga MX",               "pais": "🇲🇽", "tier": 1, "season": 2025},
    253:  {"nombre": "MLS",                   "pais": "🇺🇸", "tier": 1, "season": 2026},

    # ═══ CONMEBOL ═══
    13:   {"nombre": "Copa Libertadores",     "pais": "🏆",  "tier": 1, "season": 2026},
    11:   {"nombre": "Copa Sudamericana",     "pais": "🏆",  "tier": 1, "season": 2026},

    # ═══ EUROPA — COPAS INTERNACIONALES ═══
    2:    {"nombre": "Champions League",      "pais": "🇪🇺", "tier": 1, "season": 2025},
    3:    {"nombre": "Europa League",         "pais": "🇪🇺", "tier": 1, "season": 2025},
    848:  {"nombre": "Conference League",     "pais": "🇪🇺", "tier": 1, "season": 2025},

    # ═══ INGLATERRA ═══
    39:   {"nombre": "Premier League",        "pais": "🏴", "tier": 1, "season": 2025},
    45:   {"nombre": "FA Cup",                "pais": "🏴", "tier": 2, "season": 2025},
    48:   {"nombre": "League Cup",            "pais": "🏴", "tier": 2, "season": 2025},

    # ═══ ESPAÑA ═══
    140:  {"nombre": "La Liga",               "pais": "🇪🇸", "tier": 1, "season": 2025},
    143:  {"nombre": "Copa del Rey",          "pais": "🇪🇸", "tier": 2, "season": 2025},

    # ═══ ITALIA ═══
    135:  {"nombre": "Serie A",               "pais": "🇮🇹", "tier": 1, "season": 2025},
    137:  {"nombre": "Coppa Italia",          "pais": "🇮🇹", "tier": 2, "season": 2025},

    # ═══ ALEMANIA ═══
    78:   {"nombre": "Bundesliga",            "pais": "🇩🇪", "tier": 1, "season": 2025},
    81:   {"nombre": "DFB Pokal",             "pais": "🇩🇪", "tier": 2, "season": 2025},

    # ═══ FRANCIA ═══
    61:   {"nombre": "Ligue 1",               "pais": "🇫🇷", "tier": 1, "season": 2025},
    66:   {"nombre": "Coupe de France",       "pais": "🇫🇷", "tier": 2, "season": 2025},
}

# Alias para compatibilidad
TODAS_LIGAS = LIGAS_TOP
LIGA_IDS = set(TODAS_LIGAS.keys())

# Mapeo COPA → LIGA principal (para stats de jugadores más confiables)
COPA_A_LIGA = {
    240: 239,   # Copa Colombia → Liga BetPlay
    131: 128,   # Copa de la Liga ARG → Liga Profesional
    73:  71,    # Copa do Brasil → Brasileirão
    624: 71,    # Carioca → Brasileirão
    475: 71,    # Paulista A1 → Brasileirão
    45:  39,    # FA Cup → Premier League
    48:  39,    # League Cup → Premier League
    143: 140,   # Copa del Rey → La Liga
    137: 135,   # Coppa Italia → Serie A
    81:  78,    # DFB Pokal → Bundesliga
    66:  61,    # Coupe de France → Ligue 1
}
