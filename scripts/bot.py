"""
🦾 BOT ANALISTA ÉLITE v4.0
Poisson calcula. Claude presenta. Kelly distribuye.
Grinding por defecto. Sin inventos.
"""
import os
import json
import time
import re
import subprocess
import sys
import threading
import unicodedata
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from datetime import datetime, date
from pathlib import Path

import sportmonks
from ai_engine import (
    analizar_partido, plan_del_dia, scanner_poisson,
    armar_combinada_poisson, armar_combinada_mismo_partido, calcular_mercados_con_valor
)
import tracking
from config import TELEGRAM_TOKEN, TODAS_LIGAS
import database as db_module

bot = telebot.TeleBot(TELEGRAM_TOKEN, parse_mode=None)

# ─── Estado en memoria ───
user_data = {}       # uid → datos temporales del flujo
analisis_cache = {}  # uid → {fixture_id: {analisis, reporte_raw}}
proteccion_diaria = {}  # uid → {fecha, apostado, perdidas_seguidas, apuestas_hoy}

# ─── Protección ───
MAX_POR_APUESTA_PCT = 0.10
MAX_DIARIO_PCT = 0.20
MAX_PERDIDAS_SEGUIDAS = 2


# ═══════════════════════════════════════════
# PROTECCIÓN DE BANKROLL
# ═══════════════════════════════════════════

def verificar_proteccion(uid) -> tuple:
    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)
    if bankroll <= 0:
        return True, ""

    hoy = str(date.today())
    prot = proteccion_diaria.get(uid, {})

    if prot.get("fecha") != hoy:
        proteccion_diaria[uid] = {"fecha": hoy, "apostado": 0,
                                   "perdidas_seguidas": 0, "apuestas_hoy": 0}
        return True, ""

    max_dia = bankroll * MAX_DIARIO_PCT
    if prot.get("apostado", 0) >= max_dia:
        return False, (f"⛔ LÍMITE DIARIO\n"
                       f"Ya arriesgaste ${fm(int(prot['apostado']))} de ${fm(int(max_dia))} hoy.\n"
                       f"💡 Cuidar la plata es ganar. Mañana hay más partidos.")

    if prot.get("perdidas_seguidas", 0) >= MAX_PERDIDAS_SEGUIDAS:
        return False, (f"⛔ STOP-LOSS\n"
                       f"Perdiste {MAX_PERDIDAS_SEGUIDAS} seguidas hoy.\n"
                       f"El bot se bloquea para proteger tu bankroll.\n"
                       f"💡 Los profesionales paran después de 2 pérdidas.")

    return True, ""


def registrar_apuesta(uid, monto):
    hoy = str(date.today())
    if uid not in proteccion_diaria or proteccion_diaria[uid].get("fecha") != hoy:
        proteccion_diaria[uid] = {"fecha": hoy, "apostado": 0,
                                   "perdidas_seguidas": 0, "apuestas_hoy": 0}
    proteccion_diaria[uid]["apostado"] += monto
    proteccion_diaria[uid]["apuestas_hoy"] += 1


# ═══════════════════════════════════════════
# UTILIDADES
# ═══════════════════════════════════════════

ROOT_DIR = Path(os.path.dirname(os.path.abspath(__file__))).parent
DB_FILE = ROOT_DIR / "user_db.json"
LIVE_JSON_PATH = ROOT_DIR / "salidas" / "live" / "live_motor_universo_v1.json"
LIVE_REFRESH_MAX_AGE_MIN = 360
LIVE_PIPELINE_SCRIPTS = [
    ROOT_DIR / "live" / "ingesta" / "construir_universo_calendario_v1.py",
    ROOT_DIR / "live_ingesta_betplay_profunda_v1.py",
    ROOT_DIR / "live" / "ingesta" / "normalizador_mercados_live_v3.py",
    ROOT_DIR / "live" / "ingesta" / "parche_lineas_live_v3.py",
    ROOT_DIR / "live" / "motores" / "motor_contraste_historico_v1.py",
    ROOT_DIR / "live" / "motores" / "motor_props_jugador_live_v3.py",
    ROOT_DIR / "live" / "motores" / "generar_contexto_live_v1.py",
    ROOT_DIR / "live" / "motores" / "motor_contexto_partido_v1.py",
    ROOT_DIR / "live" / "motores" / "filtro_cuota_v1.py",
    ROOT_DIR / "live" / "motores" / "motor_live_v3.py",
    ROOT_DIR / "live" / "motores" / "unificar_universo_live_v1.py",
]
live_pipeline_lock = threading.Lock()


def _norm_text(s):
    return str(s or "").strip().lower()


def _canon_text(s):
    text = _norm_text(s)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = [
        w for w in text.split()
        if w not in {"fc", "cf", "sc", "ac", "afc", "rj", "sa", "cd"}
    ]
    return " ".join(words)


def _same_team(a, b):
    a_norm = _canon_text(a)
    b_norm = _canon_text(b)
    if not a_norm or not b_norm:
        return False
    if a_norm == b_norm:
        return True

    a_words = set(a_norm.split())
    b_words = set(b_norm.split())
    return a_words.issubset(b_words) or b_words.issubset(a_words)


def cargar_salida_live():
    if not LIVE_JSON_PATH.exists():
        return []
    with open(LIVE_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def live_json_reciente():
    if not LIVE_JSON_PATH.exists():
        return False
    edad_seg = time.time() - LIVE_JSON_PATH.stat().st_mtime
    return edad_seg < LIVE_REFRESH_MAX_AGE_MIN * 60




def refrescar_pipeline_live(force=False):
    if not force and LIVE_JSON_PATH.exists():
        return True, "live_reciente"

    with live_pipeline_lock:
        if not force and LIVE_JSON_PATH.exists():
            return True, "live_reciente"

        faltantes = [str(p) for p in LIVE_PIPELINE_SCRIPTS if not p.exists()]
        if faltantes:
            return False, f"Faltan scripts del pipeline live: {', '.join(faltantes)}"

        for script_path in LIVE_PIPELINE_SCRIPTS:
            try:
                res = subprocess.run(
                    [sys.executable, str(script_path)],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=1800,
                )
            except Exception as e:
                return False, f"Error ejecutando {script_path.name}: {e}"

            if res.returncode != 0:
                detalle = (res.stderr or res.stdout or "").strip()
                detalle = detalle[-800:] if detalle else "Sin detalle"
                return False, f"Falló {script_path.name}: {detalle}"

        if not LIVE_JSON_PATH.exists():
            return False, "El pipeline terminó pero no generó live_motor_final_v3.json"

        return True, "pipeline_refrescado"


def buscar_partido_live(uid, fixture_id):
    datos = user_data.get(uid, {})
    partidos = datos.get("analizar_partidos", datos.get("partidos", []))
    elegido = None

    for p in partidos:
        if p.get("fixture_id") == fixture_id or p.get("ss_event_id") == fixture_id:
            elegido = p
            break

    if not elegido:
        return None

    home = _norm_text(elegido.get("home_name"))
    away = _norm_text(elegido.get("away_name"))
    liga = _norm_text(elegido.get("liga_nombre"))

    salida = cargar_salida_live()
    for item in salida:
        if item.get("fixture_id") == fixture_id:
            return item

    for item in salida:
        if (
            _same_team(item.get("local"), home) and
            _same_team(item.get("visitante"), away) and
            _norm_text(item.get("liga")) == liga
        ):
            return item

    for item in salida:
        if (
            _same_team(item.get("local"), home) and
            _same_team(item.get("visitante"), away)
        ):
            return item

    return None


def buscar_partido_calendario(uid, fixture_id):
    datos = user_data.get(uid, {})
    partidos = datos.get("analizar_partidos", datos.get("partidos", []))
    for p in partidos:
        if p.get("fixture_id") == fixture_id or p.get("ss_event_id") == fixture_id:
            return p
    return None


def _valor_linea_live(p):
    line = p.get("line")
    if line is None:
        return ""
    try:
        value = float(line)
        if abs(value - round(value)) < 1e-9:
            return str(int(round(value)))
        return str(value)
    except Exception:
        return str(line)


def _nombre_pick_live(p, local="", visitante=""):
    internal = str(p.get("internal_market") or "")
    participant = str(p.get("participant") or "").strip()
    outcome = str(p.get("outcome_label") or "").strip()
    market_label = str(p.get("market_label") or "").strip()
    linea = _valor_linea_live(p)

    if internal == "btts":
        return f"Ambos equipos anotan: {outcome}" if outcome else "Ambos equipos anotan"

    if internal == "goles_over_under":
        if outcome and linea:
            return f"{outcome} {linea} goles"
        if outcome:
            return f"{market_label}: {outcome}" if market_label else f"Goles: {outcome}"
        return market_label or "Total de goles"

    if internal == "match_winner":
        if outcome == "1":
            return f"Gana {local}" if local else "Gana local"
        if outcome == "2":
            return f"Gana {visitante}" if visitante else "Gana visitante"
        if outcome.upper() == "X":
            return "Empate"
        if participant:
            return f"Gana {participant}"
        return market_label or "Resultado final"

    if internal == "corners_over_under":
        base = "corners"
        if "1.Ş parte" in market_label or "1.ª parte" in market_label or "1a parte" in market_label:
            base = "corners en 1.ª parte"
        if outcome and linea:
            return f"{outcome} {linea} {base}"
        if outcome:
            return f"{market_label}: {outcome}" if market_label else f"Corners: {outcome}"
        return market_label or "Total de corners"

    if internal == "corners_mas":
        return f"Más corners: {participant}" if participant else (market_label or "Más corners")

    if internal == "mas_tarjetas":
        return f"Más tarjetas: {participant}" if participant else (market_label or "Más tarjetas")

    if internal == "tarjetas_over_under":
        if outcome and linea:
            return f"{outcome} {linea} tarjetas"
        if outcome:
            return f"{market_label}: {outcome}" if market_label else f"Tarjetas: {outcome}"
        return market_label or "Total de tarjetas"

    if internal == "jugador_disparos_over_under":
        if participant and outcome and linea:
            return f"{participant} {outcome.lower()} de {linea} disparos"
        if participant:
            return f"Disparos de {participant}"
        return "Disparos de jugador"

    if internal == "jugador_al_arco_over_under":
        if participant and outcome and linea:
            return f"{participant} {outcome.lower()} de {linea} remates al arco"
        if participant:
            return f"Remates al arco de {participant}"
        return "Remates al arco de jugador"

    if internal == "jugador_tarjeta_si":
        return f"Tarjeta para {participant}" if participant else "Tarjeta de jugador"

    return market_label or internal or "-"


def _humanizar_razon_live(razon):
    if not razon:
        return "Salida basada en cruce live vs base."

    cambios = {
        "histórico baja": "respaldo histórico bajo",
        "histórico media": "respaldo histórico medio",
        "histórico arriesgada": "respaldo histórico arriesgado",
        "jugador muy_respaldado": "jugador muy respaldado",
        "jugador bien_respaldado": "jugador bien respaldado",
        "jugador sin_match": "jugador sin match en base",
        "cuota buena": "cuota buena",
        "cuota normal": "cuota normal",
        "cuota agresiva": "cuota agresiva",
        "cuota castigada": "cuota castigada",
        "contexto favorable": "contexto favorable",
        "contexto en contra": "contexto en contra",
    }

    texto = str(razon)
    for viejo, nuevo in cambios.items():
        texto = texto.replace(viejo, nuevo)
    return texto


def _fmt_pick_live(p):
    mercado = _nombre_pick_live(p, p.get("local", ""), p.get("visitante", ""))
    odds = p.get("odds", "-")
    score = p.get("score_final", "-")
    razon = _humanizar_razon_live(p.get("explicacion_corta", ""))
    return f"• {mercado} | @{odds} | score {score}\n  {razon}"


def formatear_salida_live_telegram(partido_live):
    liga = partido_live.get("liga", "")
    local = partido_live.get("local", "")
    visitante = partido_live.get("visitante", "")
    fecha = partido_live.get("fecha", "")
    hora = partido_live.get("hora", "")
    coverage = partido_live.get("coverage_status", "con_mercados_live")

    def _permitir_pick_live(pick):
        return str(pick.get("internal_market", "")) != "jugador_disparos_over_under"

    fuertes = [p for p in partido_live.get("fuertes", []) if _permitir_pick_live(p)]
    logicas = [p for p in partido_live.get("logicas", []) if _permitir_pick_live(p)]
    agresivas = [p for p in partido_live.get("agresivas", []) if _permitir_pick_live(p)]

    texto = f"🦾 BOT LIVE ÉLITE\n"
    texto += f"🏆 {liga}\n"
    texto += f"⚽ {local} vs {visitante}\n"
    if fecha or hora:
        texto += f"📅 {fecha} {hora}\n"
    texto += "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"

    if coverage != "con_mercados_live":
        texto += "\n📡 ESTADO DEL MOTOR\n"
        texto += "El partido sí existe dentro del universo del calendario del motor nuevo.\n"
        texto += "Pero en esta corrida no entró con mercados BetPlay suficientes para producir picks live.\n"
        texto += "\n⚠️ Sin cobertura BetPlay usable por ahora."
        return texto[:4000]

    if logicas:
        texto += "\n📌 LÓGICAS\n"
        for p in logicas[:3]:
            texto += _fmt_pick_live(p) + "\n"

    if fuertes:
        texto += "\n🔥 FUERTES\n"
        for p in fuertes[:3]:
            texto += _fmt_pick_live(p) + "\n"

    if agresivas:
        texto += "\n🎯 AGRESIVAS\n"
        for p in agresivas[:2]:
            texto += _fmt_pick_live(p) + "\n"

    texto += "\n⚠️ Revisar cuota y mercado antes de entrar."
    return texto[:4000]

db = {}


def get_uid(obj):
    if hasattr(obj, "from_user"):
        return obj.from_user.id
    if hasattr(obj, "message"):
        return obj.message.from_user.id if obj.message.from_user else 0
    return 0


def get_chat_id(obj):
    if hasattr(obj, "chat"):
        return obj.chat.id
    if hasattr(obj, "message"):
        return obj.message.chat.id
    return 0


def fm(n):
    return f"{int(n):,}".replace(",", ".")


def guardar_db():
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


def cargar_db():
    global db
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            db = json.load(f)


def get_perfil(uid):
    return db.get(str(uid), {})


def set_perfil(uid, datos):
    db[str(uid)] = datos
    guardar_db()


def tiene_perfil(uid):
    return str(uid) in db and db[str(uid)].get("bankroll", 0) > 0


def _resolver_fixture_id(uid, fixture_id: int) -> int:
    """
    Resuelve AF fixture ID si el partido viene de SofaScore.
    Si ya es AF ID, devuelve el mismo.
    """
    datos = user_data.get(uid, {})

    # Revisar mapa de resoluciones cacheadas
    fid_map = datos.get("fixture_id_map", {})
    if fixture_id in fid_map:
        return fid_map[fixture_id]

    # Buscar el partido en user_data
    partidos = datos.get("partidos", [])
    partido = None
    for p in partidos:
        if p.get("fixture_id") == fixture_id or p.get("ss_event_id") == fixture_id:
            partido = p
            break

    if not partido:
        return fixture_id  # No hay info extra, devolver tal cual

    if not partido.get("needs_af_id"):
        return fixture_id  # Ya es AF ID

    # Necesita resolución → llamar AF
    home = partido.get("home_name", "")
    away = partido.get("away_name", "")
    liga_id = partido.get("league_id", 0)
    starting_at = partido.get("starting_at", "")
    fecha = starting_at[:10] if len(starting_at) >= 10 else str(date.today())

    af_id = sportmonks.buscar_fixture_af(home, away, liga_id, fecha)
    if af_id and af_id != fixture_id:
        # Cachear resolución
        if "fixture_id_map" not in user_data[uid]:
            user_data[uid]["fixture_id_map"] = {}
        user_data[uid]["fixture_id_map"][fixture_id] = af_id
        # Actualizar en la lista de partidos
        partido["fixture_id"] = af_id
        partido["needs_af_id"] = False
        return af_id

    return fixture_id  # No se pudo resolver


# ═══════════════════════════════════════════
# MENÚ PRINCIPAL
# ═══════════════════════════════════════════

def menu_principal(chat_id, uid):
    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)

    titulo = "🦾 BOT ANALISTA ÉLITE v4.0\n"
    titulo += "📐 Motor Poisson — Matemática real\n"
    if bankroll > 0:
        titulo += f"💰 Bankroll: ${fm(bankroll)}\n"
        hoy = str(date.today())
        prot = proteccion_diaria.get(uid, {})
        if prot.get("fecha") == hoy and prot.get("apostado", 0) > 0:
            max_dia = bankroll * MAX_DIARIO_PCT
            titulo += (f"📊 Hoy: ${fm(int(prot['apostado']))} / ${fm(int(max_dia))} "
                       f"| {prot.get('apuestas_hoy', 0)} apuestas\n")
    else:
        titulo += "⚙️ Configura tu bankroll para empezar\n"

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📋 Plan del Día", callback_data="menu_plan"),
        InlineKeyboardButton("🔍 Analizar partido", callback_data="menu_analizar"),
    )
    markup.add(
        InlineKeyboardButton("🔗 Combinada", callback_data="menu_combinada"),
        InlineKeyboardButton("🎯 Francotirador (+EV)", callback_data="menu_francotirador"),
    )
    markup.add(
        InlineKeyboardButton("📊 Mi estado", callback_data="menu_estado"),
        InlineKeyboardButton("⚙️ Configurar", callback_data="menu_config"),
    )
    markup.add(
        InlineKeyboardButton("🗑️ Borrar Bankroll", callback_data="menu_borrar_bankroll"),
    )

    bot.send_message(chat_id, titulo, reply_markup=markup)


# ═══════════════════════════════════════════
# COMANDOS
# ═══════════════════════════════════════════

@bot.message_handler(commands=["start", "menu"])
def cmd_start(message):
    uid = get_uid(message)
    chat_id = message.chat.id
    menu_principal(chat_id, uid)


@bot.message_handler(commands=["ciencia"])
def cmd_ciencia(message):
    """Muestra calibración científica del bot"""
    chat_id = message.chat.id
    try:
        # FIX: usar tracking.formato_calibracion() que devuelve string
        texto = tracking.formato_calibracion()
        # Telegram max 4096 chars
        if len(texto) > 4000:
            texto = texto[:4000] + "\n..."
        bot.send_message(chat_id, texto)
    except Exception as e:
        bot.send_message(chat_id, f"📊 Sin datos suficientes aún.\nError: {e}")


@bot.message_handler(commands=["verificar"])
def cmd_verificar(message):
    """Verifica resultados pendientes"""
    chat_id = message.chat.id
    bot.send_message(chat_id, "🔍 Verificando resultados pendientes...")
    try:
        resultado = tracking.verificar_resultados_pendientes()
        v = resultado.get("verificados", 0)
        g = resultado.get("ganadas", 0)
        p = resultado.get("perdidas", 0)
        texto = f"✅ Verificación completada\n"
        texto += f"📊 Verificadas: {v} apuestas\n"
        texto += f"✅ Ganadas: {g}\n"
        texto += f"❌ Perdidas: {p}"
        bot.send_message(chat_id, texto)
    except Exception as e:
        bot.send_message(chat_id, f"❌ Error verificando: {e}")


@bot.message_handler(commands=["historial"])
def cmd_historial(message):
    """Muestra las últimas 20 apuestas"""
    chat_id = message.chat.id
    try:
        hist = db_module.get_historial(20)
        if not hist:
            bot.send_message(chat_id, "📊 Sin historial aún. Haz análisis con el bot.")
            return

        texto = "📊 ÚLTIMAS APUESTAS\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
        for h in hist[:15]:  # Max 15 para no superar límite Telegram
            gano = h.get("gano", -1)
            if gano == 1:
                icono = "✅"
            elif gano == 0:
                icono = "❌"
            else:
                icono = "⏳"

            home = h.get("home", "?")
            away = h.get("away", "?")
            mercado = h.get("mercado", "?")[:30]
            cuota = h.get("cuota", 0)
            prob = h.get("prob_bot", 0)
            fecha = h.get("fecha_registro", "")[:10]

            texto += f"{icono} {home[:8]} vs {away[:8]}\n"
            texto += f"   📌 {mercado} @{cuota} | {prob}% Poisson\n"
            texto += f"   📅 {fecha}\n"

        if len(texto) > 4000:
            texto = texto[:4000] + "\n..."
        bot.send_message(chat_id, texto)
    except Exception as e:
        bot.send_message(chat_id, f"📊 Sin historial aún. Error: {e}")


# ═══════════════════════════════════════════
# CALLBACKS MENÚ
# ═══════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("menu_"))
def callback_menu(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    accion = call.data.replace("menu_", "")

    if accion == "analizar":
        iniciar_analizar(chat_id, uid)
    elif accion == "plan":
        iniciar_plan_dia(chat_id, uid)
    elif accion == "francotirador":
        bot.send_message(chat_id, "🦈 Iniciando **Escáner Francotirador**...\nBuscando partidos próximos (15-45 min), confirmando titulares y olfateando cuotas ocultas de jugadores (+EV) en la API. Esto tomará unos segundos.", parse_mode="Markdown")
        import threading
        threading.Thread(target=ejecutar_scanner_francotirador, args=(chat_id, uid)).start()
    elif accion == "combinada":
        iniciar_combinada(chat_id, uid)
    elif accion == "estado":
        mostrar_estado(chat_id, uid)
    elif accion == "config":
        iniciar_config(chat_id, uid)
    elif accion == "borrar_bankroll":
        confirmar_borrar_bankroll(chat_id, uid)
    elif accion == "volver":
        menu_principal(chat_id, uid)


def _mostrar_perfiles_analisis(chat_id, uid):
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("🛡️ Conservador", callback_data="analisis_modo_conservador"),
        InlineKeyboardButton("⚖️ Balanceado", callback_data="analisis_modo_balanceado"),
        InlineKeyboardButton("🔥 Agresivo", callback_data="analisis_modo_agresivo"),
        InlineKeyboardButton("🔙 Menú", callback_data="menu_volver"),
    )
    bot.send_message(
        chat_id,
        "🔍 ANALIZAR PARTIDO\n\n"
        "🛡️ Conservador: filtro más estricto, menos ruido\n"
        "⚖️ Balanceado: punto medio\n"
        "🔥 Agresivo: deja pasar más valor y más varianza",
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("analisis_modo_"))
def callback_analisis_modo(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    modo = call.data.replace("analisis_modo_", "")
    iniciar_analizar(chat_id, uid, modo=modo)


def ejecutar_scanner_francotirador(chat_id, uid):
    import datetime
    from ai_engine import calcular_sniper_partido
    
    # 1. Obtener todos los partidos de hoy
    partidos = sportmonks.obtener_partidos_hoy()
    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos hoy para escanear.")
        return
        
    ahora = datetime.datetime.now()
    partidos_proximos = []
    
    # 2. Filtrar partidos que empiezan entre 15 y 45 minutos desde AHORA
    for p in partidos:
        if p.get("en_vivo"): continue # Si ya empezó, lo ignoramos
        hora_str = p.get("hora", "")
        try:
            h, m = map(int, hora_str.split(":"))
            hora_partido = ahora.replace(hour=h, minute=m, second=0)
            
            if hora_partido < ahora and (ahora - hora_partido).total_seconds() > 3600:
                hora_partido += datetime.timedelta(days=1)
                
            minutos_faltantes = (hora_partido - ahora).total_seconds() / 60.0
            
            # Margen Francotirador: 15 a 45 minutos antes del saque
            if 15 <= minutos_faltantes <= 45:
                partidos_proximos.append(p)
        except:
            pass
            
    if not partidos_proximos:
        bot.send_message(chat_id, "🎯 **Escáner limpio.**\nNo hay partidos interesantes empezando en los próximos 15-45 minutos. Intenta más al rato.", parse_mode="Markdown")
        return
        
    bot.send_message(chat_id, f"🔍 Evaluando {len(partidos_proximos)} partido(s) en zona de Francotirador...")
    
    encontrados = 0
    for p in partidos_proximos:
        fid = p.get("fixture_id")
        home = p.get("home_name")
        away = p.get("away_name")
        
        # 3. Invocar al Motor de Francotirador para cazar a los jugadores
        resultado_sniper = calcular_sniper_partido(fid, home, away, p.get("league_id"))
        
        if resultado_sniper:
            bot.send_message(chat_id, resultado_sniper, parse_mode="Markdown")
            encontrados += 1
            
    if encontrados == 0:
         bot.send_message(chat_id, "🎯 **Escáner finalizado.**\nSe revisaron API de casas de apuestas y titulares, pero no hubo cuota desfasada (+EV). Ahorramos el dinero.", parse_mode="Markdown")


# ═══════════════════════════════════════════
# BORRAR BANKROLL
# ═══════════════════════════════════════════

def confirmar_borrar_bankroll(chat_id, uid):
    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)
    if bankroll <= 0:
        bot.send_message(chat_id, "⚠️ No tienes bankroll configurado.")
        menu_principal(chat_id, uid)
        return
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("✅ Sí, borrar", callback_data="bankroll_borrar_si"),
        InlineKeyboardButton("❌ Cancelar", callback_data="menu_volver"),
    )
    bot.send_message(
        chat_id,
        f"🗑️ BORRAR BANKROLL\n\nBankroll actual: ${fm(bankroll)}\n\n"
        "¿Seguro que quieres borrarlo para empezar de cero?",
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda c: c.data == "bankroll_borrar_si")
def callback_borrar_bankroll_confirmar(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    perfil = get_perfil(uid)
    perfil["bankroll"] = 0
    set_perfil(uid, perfil)
    # Limpiar protección diaria también
    if uid in proteccion_diaria:
        del proteccion_diaria[uid]
    bot.send_message(chat_id, "✅ Bankroll borrado. Configura uno nuevo cuando quieras.")
    menu_principal(chat_id, uid)


# ═══════════════════════════════════════════
# CONFIGURAR
# ═══════════════════════════════════════════

def iniciar_config(chat_id, uid):
    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)
    texto = "⚙️ CONFIGURAR\n"
    if bankroll > 0:
        texto += f"Bankroll actual: ${fm(bankroll)}\n"
    texto += "\n💰 ¿Cuál es tu bankroll total?\nEscribe el monto (ej: 500000)"
    msg = bot.send_message(chat_id, texto)
    bot.register_next_step_handler(msg, step_config_bankroll, uid)


def step_config_bankroll(message, uid):
    chat_id = message.chat.id
    try:
        texto = message.text.strip().replace(".", "").replace(",", "").replace("$", "")
        bankroll = int(texto)
        if bankroll < 10000:
            bot.send_message(chat_id, "❌ Mínimo $10,000")
            menu_principal(chat_id, uid)
            return
        perfil = get_perfil(uid)
        perfil["bankroll"] = bankroll
        set_perfil(uid, perfil)
        bot.send_message(chat_id, f"✅ Bankroll: ${fm(bankroll)}\n\nKelly calculará cuánto apostar.")
        menu_principal(chat_id, uid)
    except Exception:
        bot.send_message(chat_id, "❌ Monto no válido. Intenta de nuevo.")
        menu_principal(chat_id, uid)


# ═══════════════════════════════════════════
# MI ESTADO
# ═══════════════════════════════════════════

def mostrar_estado(chat_id, uid):
    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)
    texto = "📊 MI ESTADO\n▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    texto += f"💰 Bankroll: ${fm(bankroll)}\n" if bankroll > 0 else "💰 Sin bankroll configurado\n"
    texto += "📐 Motor: Poisson v4.0\n"
    texto += "🎯 Modo: Grinding (default)\n"
    texto += "📈 Filtro: Valor mínimo +5%\n"

    try:
        stats = db_module.db_stats()
        backtest_total = stats.get("backtest_results", 0)
        jugadores_total = stats.get("backtest_jugadores", 0)
        if backtest_total > 0:
            texto += f"\n🧪 Backtest: {backtest_total} partidos evaluados\n"
        if jugadores_total > 0:
            texto += f"👤 Jugadores BD: {jugadores_total} registros\n"
    except Exception:
        texto += "\n🧪 Backtest: Sin datos\n"

    # Resumen tracking
    try:
        resumen = db_module.get_tracking_resumen()
        if resumen["total"] > 0:
            texto += f"\n📊 Apuestas trackeadas: {resumen['total']}\n"
            texto += f"⏳ Pendientes: {resumen['pendientes']}\n"
            if resumen["verificados"] > 0:
                pct = round(resumen["ganadas"] / resumen["verificados"] * 100, 1)
                texto += f"✅ Acierto: {pct}% ({resumen['ganadas']}/{resumen['verificados']})\n"
    except Exception:
        pass

    texto += "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n"
    texto += "Usa /ciencia para ver calibración\n"
    texto += "Usa /historial para ver últimas apuestas\n"
    texto += "Usa /verificar para actualizar resultados"

    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"))
    bot.send_message(chat_id, texto, reply_markup=markup)


# ═══════════════════════════════════════════
# ANALIZAR PARTIDO
# ═══════════════════════════════════════════

def _iniciar_analizar_legacy(chat_id, uid, modo="grinding"):
    user_data[uid] = user_data.get(uid, {})
    user_data[uid]["modo_analisis"] = "grinding"
    perfiles = {
        "grinding": ("🛡️", "CONSERVADOR"),
        "conservador": ("🛡️", "CONSERVADOR"),
        "balanceado": ("⚖️", "BALANCEADO"),
        "bonos": ("🔥", "AGRESIVO"),
        "agresivo": ("🔥", "AGRESIVO"),
    }
    icon, nombre_perfil = perfiles.get(modo, ("🛡️", str(modo).upper()))
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📅 Hoy", callback_data="dia_hoy"),
        InlineKeyboardButton("📅 Mañana", callback_data="dia_manana"),
    )
    markup.add(InlineKeyboardButton("🔙 Menú", callback_data="menu_volver"))
    bot.send_message(
        chat_id,
        "🔍 ANALIZAR PARTIDO\n"
        "Este analisis te mostrara adentro: 🛡️ Conservador | ⚖️ Balanceado | 🔥 Agresivo\n\n"
        "📅 ¿Qué día quieres revisar?",
        reply_markup=markup,
    )


def iniciar_analizar(chat_id, uid, modo="grinding"):
    user_data[uid] = user_data.get(uid, {})
    user_data[uid]["modo_analisis"] = "grinding"
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📅 Hoy", callback_data="dia_hoy"),
        InlineKeyboardButton("📅 Mañana", callback_data="dia_manana"),
    )
    markup.add(InlineKeyboardButton("🔙 Menú", callback_data="menu_volver"))
    bot.send_message(
        chat_id,
        "🔍 ANALIZAR PARTIDO\n\n"
        "📅 ¿Qué día quieres revisar?",
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("dia_"))
def callback_dia(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)

    dia = "hoy" if call.data == "dia_hoy" else "manana"
    bot.send_message(chat_id, "📅 Cargando partidos...")

    if dia == "hoy":
        partidos = sportmonks.obtener_partidos_hoy()
    else:
        partidos = sportmonks.obtener_partidos_manana()

    if not partidos:
        bot.send_message(chat_id, f"❌ No hay partidos {'hoy' if dia == 'hoy' else 'mañana'}")
        menu_principal(chat_id, uid)
        return

    ligas = {}
    for p in partidos:
        lid = p["league_id"]
        if lid not in ligas:
            ligas[lid] = {"nombre": p["liga_nombre"], "pais": p["liga_pais"], "partidos": []}
        ligas[lid]["partidos"].append(p)

    user_data[uid] = user_data.get(uid, {})
    user_data[uid].update({
        "analizar_partidos": partidos,
        "analizar_ligas": ligas,
        "analizar_dia": dia,
    })

    _mostrar_ligas(chat_id, uid)


def _mostrar_ligas(chat_id, uid):
    datos = user_data.get(uid, {})
    ligas = datos.get("analizar_ligas", {})
    markup = InlineKeyboardMarkup(row_width=1)
    
    lista_ligas = []
    for lid, info in ligas.items():
        tier = TODAS_LIGAS.get(lid, {}).get("tier", 2)
        lista_ligas.append((lid, info, tier))
    lista_ligas.sort(key=lambda x: (x[2], x[1]["nombre"]))
        
    for lid, info, tier in lista_ligas:
        n = len(info["partidos"])
        vivos = sum(1 for p in info["partidos"] if p.get("en_vivo"))
        emoji_vivo = f" 🔴 {vivos}" if vivos > 0 else ""
        estrella = "⭐ " if tier == 1 else ""
        markup.add(InlineKeyboardButton(
            f"{estrella}{info['pais']} {info['nombre']} ({n}){emoji_vivo}",
            callback_data=f"aliga_{lid}"))
    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"))
    bot.send_message(chat_id, "🏆 Elige la liga:", reply_markup=markup)


def _resolver_partidos_liga_analizar(uid, lid):
    datos = user_data.get(uid, {})
    ligas = datos.get("analizar_ligas", {}) or {}

    # 1. Intento directo con clave int
    liga_info = ligas.get(lid)
    if liga_info and liga_info.get("partidos"):
        return liga_info, liga_info.get("partidos", [])

    # 2. Intento tolerando claves serializadas como string
    liga_info = ligas.get(str(lid))
    if liga_info and liga_info.get("partidos"):
        return liga_info, liga_info.get("partidos", [])

    # 3. Reconstrucción desde analizar_partidos si el mapa de ligas se perdió o quedó inconsistente
    partidos = datos.get("analizar_partidos", []) or []
    partidos_liga = []
    liga_nombre = ""
    liga_pais = ""
    for p in partidos:
        p_lid = p.get("league_id")
        if str(p_lid) == str(lid):
            partidos_liga.append(p)
            liga_nombre = p.get("liga_nombre", liga_nombre)
            liga_pais = p.get("liga_pais", liga_pais)

    if partidos_liga:
        liga_info = {"nombre": liga_nombre, "pais": liga_pais, "partidos": partidos_liga}
        user_data.setdefault(uid, {}).setdefault("analizar_ligas", {})
        user_data[uid]["analizar_ligas"][lid] = liga_info
        return liga_info, partidos_liga

    # 4. Último fallback: volver a cargar por día y reconstruir
    dia = datos.get("analizar_dia", "hoy")
    partidos = sportmonks.obtener_partidos_hoy() if dia == "hoy" else sportmonks.obtener_partidos_manana()
    if partidos:
        ligas_rec = {}
        for p in partidos:
            p_lid = p.get("league_id")
            if p_lid not in ligas_rec:
                ligas_rec[p_lid] = {
                    "nombre": p.get("liga_nombre", ""),
                    "pais": p.get("liga_pais", ""),
                    "partidos": [],
                }
            ligas_rec[p_lid]["partidos"].append(p)
        user_data.setdefault(uid, {}).update({
            "analizar_partidos": partidos,
            "analizar_ligas": ligas_rec,
        })
        liga_info = ligas_rec.get(lid) or ligas_rec.get(str(lid))
        if liga_info and liga_info.get("partidos"):
            return liga_info, liga_info.get("partidos", [])

    return {}, []


@bot.callback_query_handler(func=lambda c: c.data.startswith("aliga_"))
def callback_analizar_liga(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    lid = int(call.data.replace("aliga_", ""))
    liga_info, partidos = _resolver_partidos_liga_analizar(uid, lid)
    print(f"[BOT][ANALIZAR] uid={uid} lid={lid} partidos_liga={len(partidos)}")

    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos en esta liga")
        return

    markup = InlineKeyboardMarkup(row_width=1)
    for p in partidos:
        fid = p["fixture_id"]
        home = p["home_name"]
        away = p["away_name"]
        hora = p.get("hora", "")
        en_vivo = p.get("en_vivo", False)
        score = p.get("score", "")

        if en_vivo and score:
            texto = f"⚡ {home} {score} {away}"
        else:
            texto = f"⚽ {home} vs {away} | {hora}"

        markup.add(InlineKeyboardButton(texto, callback_data=f"afix_{fid}"))

    markup.add(InlineKeyboardButton("🏆 Otras ligas", callback_data="aligas_volver"))
    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"))
    bot.send_message(chat_id, f"🏆 {liga_info.get('nombre', '')}\nElige el partido:", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data == "aligas_volver")
def callback_ligas_volver(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    _mostrar_ligas(chat_id, uid)


@bot.callback_query_handler(func=lambda c: c.data.startswith("afix_"))
def callback_analizar_fixture(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    fixture_id = int(call.data.replace("afix_", ""))
    ejecutar_analisis(chat_id, uid, fixture_id)



def ejecutar_analisis(chat_id, uid, fixture_id):
    """Decide entre análisis prepartido o análisis en vivo."""
    puede, msg_prot = verificar_proteccion(uid)
    if not puede:
        bot.send_message(chat_id, msg_prot)
        menu_principal(chat_id, uid)
        return

    partido = buscar_partido_calendario(uid, fixture_id)
    if not partido:
        print(f"[BOT][ANALISIS] fixture={fixture_id} uid={uid} -> no encontrado en calendario")
        bot.send_message(chat_id, "❌ No pude ubicar ese partido en el calendario cargado.")
        menu_principal(chat_id, uid)
        return

    print(
        f"[BOT][ANALISIS] fixture={fixture_id} uid={uid} "
        f"partido='{partido.get('home_name', '?')} vs {partido.get('away_name', '?')}' "
        f"liga='{partido.get('liga_nombre', '?')}' en_vivo={partido.get('en_vivo', False)}"
    )

    if partido.get("en_vivo"):
        print(f"[BOT][ANALISIS] fixture={fixture_id} -> ruta LIVE")
        ejecutar_analisis_live(chat_id, uid, fixture_id)
        return

    print(f"[BOT][ANALISIS] fixture={fixture_id} -> ruta PREMATCH")
    ejecutar_analisis_prematch(chat_id, uid, fixture_id, partido)


def ejecutar_analisis_live(chat_id, uid, fixture_id):
    """Ejecuta análisis EN VIVO con el motor live nuevo."""
    print(f"[BOT][LIVE] fixture={fixture_id} -> inicio")
    if LIVE_JSON_PATH.exists():
        print(f"[BOT][LIVE] fixture={fixture_id} -> usando {LIVE_JSON_PATH.name}")
        bot.send_message(chat_id, "🦾 Leyendo salida LIVE nueva...")
    else:
        print(f"[BOT][LIVE] fixture={fixture_id} -> no existe JSON live, refrescando pipeline")
        bot.send_message(chat_id, "🔄 Refrescando pipeline LIVE antes de analizar...")

    ok_live, estado_live = refrescar_pipeline_live()
    if not ok_live:
        print(f"[BOT][LIVE] fixture={fixture_id} -> fallo pipeline: {estado_live}")
        bot.send_message(
            chat_id,
            "❌ No pude refrescar el pipeline live antes del análisis.\n"
            f"{estado_live}"
        )
        menu_principal(chat_id, uid)
        return

    partido_live = buscar_partido_live(uid, fixture_id)

    if not partido_live:
        print(f"[BOT][LIVE] fixture={fixture_id} -> sin salida en motor live")
        bot.send_message(
            chat_id,
            "❌ Ese partido no apareció en la salida del motor live.\n"
            "Revisa cobertura de mercados o vuelve a intentar más tarde."
        )
        menu_principal(chat_id, uid)
        return

    print(
        f"[BOT][LIVE] fixture={fixture_id} -> cobertura={partido_live.get('coverage_status', 'n/a')} "
        f"home='{partido_live.get('home_name', '?')}' away='{partido_live.get('away_name', '?')}'"
    )
    texto = formatear_salida_live_telegram(partido_live)
    bot.send_message(chat_id, texto)

    if uid not in analisis_cache:
        analisis_cache[uid] = {}

    analisis_cache[uid][fixture_id] = {
        "ultimo_analisis": texto,
        "reporte_raw": json.dumps(partido_live, ensure_ascii=False, indent=2)
    }

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🔄 Re-leer LIVE", callback_data=f"reana_{fixture_id}"),
        InlineKeyboardButton("📊 Ver JSON", callback_data=f"deta_{fixture_id}"),
    )
    markup.add(
        InlineKeyboardButton("⚽ Otro partido", callback_data="aligas_volver"),
        InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"),
    )
    bot.send_message(chat_id, "¿Qué quieres hacer?", reply_markup=markup)


def ejecutar_analisis_prematch(chat_id, uid, fixture_id, partido):
    """Ejecuta análisis PREPARTIDO con Poisson + contexto viejo."""
    modo = user_data.get(uid, {}).get("modo_analisis", "grinding")
    home = partido.get("home_name", "")
    away = partido.get("away_name", "")

    print(
        f"[BOT][PREMATCH] fixture={fixture_id} uid={uid} "
        f"partido='{home} vs {away}' modo={modo} -> inicio"
    )
    bot.send_message(chat_id, "📐 Calculando análisis prepartido...")

    af_fid = _resolver_fixture_id(uid, fixture_id)
    if af_fid == 0:
        print(f"[BOT][PREMATCH] fixture={fixture_id} -> no se resolvió fixture oficial")
        bot.send_message(chat_id, "❌ No pude resolver el ID oficial del partido.")
        menu_principal(chat_id, uid)
        return

    print(f"[BOT][PREMATCH] fixture={fixture_id} -> fixture oficial AF={af_fid}")
    reporte = sportmonks.generar_reporte_completo(af_fid)
    if reporte.startswith("❌"):
        print(f"[BOT][PREMATCH] fixture={fixture_id} -> error reporte: {reporte}")
        bot.send_message(chat_id, reporte)
        menu_principal(chat_id, uid)
        return

    print(f"[BOT][PREMATCH] fixture={fixture_id} -> reporte ok ({len(reporte)} chars)")
    texto = analizar_partido(reporte, modo=modo)
    print(f"[BOT][PREMATCH] fixture={fixture_id} -> analisis ok ({len(texto)} chars)")
    bot.send_message(chat_id, texto[:4000])

    if uid not in analisis_cache:
        analisis_cache[uid] = {}

    analisis_cache[uid][fixture_id] = {
        "ultimo_analisis": texto,
        "reporte_raw": reporte,
    }

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🔄 Re-analizar", callback_data=f"reana_{fixture_id}"),
        InlineKeyboardButton("📊 Ver detalle", callback_data=f"deta_{fixture_id}"),
    )
    markup.add(
        InlineKeyboardButton("⚽ Otro partido", callback_data="aligas_volver"),
        InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"),
    )
    bot.send_message(chat_id, "¿Qué quieres hacer?", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("reana_"))
def callback_reanalizar(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    fid = int(call.data.replace("reana_", ""))
    ejecutar_analisis(chat_id, uid, fid)


@bot.callback_query_handler(func=lambda c: c.data.startswith("deta_"))
def callback_detalles(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    fid = int(call.data.replace("deta_", ""))

    cache = analisis_cache.get(uid, {}).get(fid, {})
    reporte = cache.get("reporte_raw", "")
    if not reporte:
        bot.send_message(chat_id, "❌ Sin datos de detalle")
        return

    texto = reporte[:4000]
    bot.send_message(chat_id, texto)


# ═══════════════════════════════════════════
# PLAN DEL DÍA (CORREGIDO — SELECCIÓN IN-PLACE)
# ═══════════════════════════════════════════

def iniciar_plan_dia(chat_id, uid):
    user_data[uid] = user_data.get(uid, {})
    user_data[uid]["modo_analisis"] = "grinding"
    user_data[uid]["plan_seleccionados"] = {}

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📅 Hoy", callback_data="plan_dia_hoy"),
        InlineKeyboardButton("📅 Mañana", callback_data="plan_dia_manana"),
    )
    markup.add(InlineKeyboardButton("🔙 Menú", callback_data="menu_volver"))
    bot.send_message(chat_id, "📋 PLAN DEL DÍA\n📅 ¿Qué día?", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("plan_dia_"))
def callback_plan_dia(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)

    dia = "hoy" if call.data == "plan_dia_hoy" else "manana"
    bot.send_message(chat_id, "📅 Cargando partidos...")

    partidos = sportmonks.obtener_partidos_hoy() if dia == "hoy" else sportmonks.obtener_partidos_manana()

    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos")
        menu_principal(chat_id, uid)
        return

    ligas = {}
    for p in partidos:
        lid = p["league_id"]
        if lid not in ligas:
            ligas[lid] = {"nombre": p["liga_nombre"], "pais": p["liga_pais"], "partidos": []}
        ligas[lid]["partidos"].append(p)

    user_data[uid].update({"partidos": partidos, "ligas": ligas, "dia": dia})
    _mostrar_ligas_plan(chat_id, uid)


def _mostrar_ligas_plan(chat_id, uid, message_id=None):
    datos = user_data.get(uid, {})
    ligas = datos.get("ligas", {})
    seleccionados = datos.get("plan_seleccionados", {})
    
    markup = InlineKeyboardMarkup(row_width=1)
    lista_ligas = []
    for lid, info in ligas.items():
        tier = TODAS_LIGAS.get(lid, {}).get("tier", 2)
        lista_ligas.append((lid, info, tier))
    lista_ligas.sort(key=lambda x: (x[2], x[1]["nombre"]))

    for lid, info, tier in lista_ligas:
        n = len(info["partidos"])
        estrella = "⭐ " if tier == 1 else ""
        markup.add(InlineKeyboardButton(
            f"{estrella}{info['pais']} {info['nombre']} ({n})",
            callback_data=f"pliga_{lid}"))

    n_sel = len(seleccionados)
    if n_sel > 0:
        markup.add(InlineKeyboardButton(
            f"✅ LISTO — Armar plan con {n_sel} partidos",
            callback_data="plan_listo"))

    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"))

    texto = "📋 PLAN DEL DÍA\nSelecciona los partidos:\n"
    for fid, info in seleccionados.items():
        texto += f"✅ {info['home']} vs {info['away']}\n"

    # 🛠️ VIVESA: Editamos el mensaje actual para que no "brinque"
    if message_id:
        try:
            bot.edit_message_text(texto, chat_id, message_id, reply_markup=markup)
        except:
            pass 
    else:
        bot.send_message(chat_id, texto, reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("pliga_"))
def callback_plan_liga(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    lid = int(call.data.replace("pliga_", ""))

    ligas = user_data.get(uid, {}).get("ligas", {})
    liga_info = ligas.get(lid, {})
    partidos = liga_info.get("partidos", [])
    seleccionados = user_data.get(uid, {}).get("plan_seleccionados", {})

    markup = InlineKeyboardMarkup(row_width=1)
    for p in partidos:
        fid = str(p["fixture_id"])
        sel = "✅" if fid in seleccionados else "⬜"
        en_vivo = p.get("en_vivo", False)
        score = p.get("score", "")
        if en_vivo and score:
            match_txt = f"⚡ {p['home_name']} {score} {p['away_name']}"
        else:
            match_txt = f"⚽ {p['home_name']} vs {p['away_name']} | {p.get('hora','')}"
            
        markup.add(InlineKeyboardButton(
            f"{sel} {match_txt}",
            callback_data=f"ptog_{fid}_{lid}"))

    # 🚨 VIVESA TÉCNICA: Si ya hay partidos elegidos, el botón LISTO aparece AQUÍ mismo
    n_sel = len(seleccionados)
    if n_sel > 0:
        markup.add(InlineKeyboardButton(
            f"✅ LISTO — Armar plan con {n_sel} partidos",
            callback_data="plan_listo"))

    markup.add(InlineKeyboardButton("🏆 Otras ligas", callback_data="pligas_volver"))
    
    texto = f"🏆 {liga_info.get('nombre', '')}\n⬜ Toca para seleccionar / ✅ Toca para quitar"
    bot.edit_message_text(texto, chat_id, call.message.message_id, reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ptog_"))
def callback_plan_toggle(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    
    parts = call.data.split("_")
    fid = parts[1]
    lid = int(parts[2]) 

    seleccionados = user_data.get(uid, {}).get("plan_seleccionados", {})

    if fid in seleccionados:
        del seleccionados[fid]
        bot.answer_callback_query(call.id, "Removido")
    else:
        if len(seleccionados) >= 6:
            bot.answer_callback_query(call.id, "Máximo 6 partidos")
            return
        
        partidos = user_data.get(uid, {}).get("partidos", [])
        partido = next((p for p in partidos if str(p.get("fixture_id")) == fid), None)
        if partido:
            seleccionados[fid] = {
                "home": partido.get("home_name"), 
                "away": partido.get("away_name"), 
                "fixture_id": int(fid)
            }
            bot.answer_callback_query(call.id, "Seleccionado")

    user_data[uid]["plan_seleccionados"] = seleccionados

    # Refrescar la liga actual SIN mutar el objeto call
    _mostrar_partidos_plan_liga(chat_id, uid, lid, call.message.message_id)



def _mostrar_partidos_plan_liga(chat_id, uid, lid, message_id):
    """Muestra los partidos de una liga en el plan del día, editando el mensaje."""
    ligas = user_data.get(uid, {}).get("ligas", {})
    liga_info = ligas.get(lid, {})
    partidos_liga = liga_info.get("partidos", [])
    seleccionados = user_data.get(uid, {}).get("plan_seleccionados", {})

    markup = InlineKeyboardMarkup(row_width=1)
    for p in partidos_liga:
        fid = str(p["fixture_id"])
        sel = "✅" if fid in seleccionados else "⬜"
        en_vivo = p.get("en_vivo", False)
        score = p.get("score", "")
        if en_vivo and score:
            match_txt = f"⚡ {p['home_name']} {score} {p['away_name']}"
        else:
            match_txt = f"⚽ {p['home_name']} vs {p['away_name']} | {p.get('hora', '')}"
            
        markup.add(InlineKeyboardButton(
            f"{sel} {match_txt}",
            callback_data=f"ptog_{fid}_{lid}"))

    n_sel = len(seleccionados)
    if n_sel > 0:
        markup.add(InlineKeyboardButton(
            f"✅ LISTO — Armar plan con {n_sel} partidos",
            callback_data="plan_listo"))

    markup.add(InlineKeyboardButton("🏆 Otras ligas", callback_data="pligas_volver"))
    texto = f"🏆 {liga_info.get('nombre', '')} — {liga_info.get('pais', '')}\n⬜ Toca para añadir / ✅ Toca para quitar"
    try:
        bot.edit_message_text(texto, chat_id, message_id, reply_markup=markup)
    except Exception as e:
        print(f"[BOT] _mostrar_partidos_plan_liga error: {e}")
        bot.send_message(chat_id, texto, reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data == "pligas_volver")
def callback_plan_ligas_volver(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    _mostrar_ligas_plan(chat_id, uid, message_id=call.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data == "plan_listo")
def callback_plan_listo(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)

    seleccionados = user_data.get(uid, {}).get("plan_seleccionados", {})
    if not seleccionados:
        bot.send_message(chat_id, "❌ No hay partidos seleccionados")
        return

    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)

    if bankroll <= 0:
        # Pedir presupuesto manual si no tiene bankroll configurado
        msg = bot.send_message(
            chat_id,
            f"📋 PLAN DEL DÍA — {len(seleccionados)} partidos seleccionados\n\n"
            "💰 ¿Cuánto tienes para apostar hoy?\n"
            "Escribe el monto (ej: 100000)"
        )
        bot.register_next_step_handler(msg, _step_plan_presupuesto, uid)
        return

    _ejecutar_plan_con_presupuesto(chat_id, uid, bankroll)


def _step_plan_presupuesto(message, uid):
    chat_id = message.chat.id
    try:
        texto = message.text.strip().replace(".", "").replace(",", "").replace("$", "")
        presupuesto = int(texto)
        if presupuesto < 5000:
            bot.send_message(chat_id, "❌ Mínimo $5.000")
            menu_principal(chat_id, uid)
            return
        _ejecutar_plan_con_presupuesto(chat_id, uid, presupuesto)
    except Exception:
        bot.send_message(chat_id, "❌ Monto no válido")
        menu_principal(chat_id, uid)


def _ejecutar_plan_con_presupuesto(chat_id, uid, presupuesto):
    seleccionados = user_data.get(uid, {}).get("plan_seleccionados", {})
    modo = user_data.get(uid, {}).get("modo_analisis", "grinding")

    bot.send_message(
        chat_id,
        f"📐 Calculando plan con Poisson...\n"
        f"💰 Presupuesto: ${fm(int(presupuesto))}\n"
        f"⚽ Partidos: {len(seleccionados)}"
    )

    reportes = []
    for fid_str, info in seleccionados.items():
        fid = int(fid_str)
        af_fid = _resolver_fixture_id(uid, fid)
        if af_fid == 0:
            continue
        reporte = sportmonks.generar_reporte_completo(af_fid)
        if not reporte.startswith("❌"):
            reportes.append({
                "home": info["home"], "away": info["away"],
                "liga": "", "reporte": reporte
            })

    if not reportes:
        bot.send_message(chat_id, "❌ No se pudieron cargar los partidos")
        menu_principal(chat_id, uid)
        return

    resultado = plan_del_dia(reportes, presupuesto, modo=modo)

    if len(resultado) > 4000:
        partes = [resultado[i:i+4000] for i in range(0, len(resultado), 4000)]
        for parte in partes:
            bot.send_message(chat_id, parte)
    else:
        bot.send_message(chat_id, resultado)

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📋 Nuevo Plan", callback_data="menu_plan"),
        InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"),
    )
    bot.send_message(chat_id, "¿Qué hacemos ahora?", reply_markup=markup)


# ═══════════════════════════════════════════
# SCANNER — Con selección de liga
# ═══════════════════════════════════════════

def iniciar_scanner(chat_id, uid):
    user_data[uid] = user_data.get(uid, {})
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📅 Hoy", callback_data="scan_dia_hoy"),
        InlineKeyboardButton("📅 Mañana", callback_data="scan_dia_manana"),
    )
    markup.add(InlineKeyboardButton("🔙 Menú", callback_data="menu_volver"))
    bot.send_message(chat_id, "🎯 SCANNER POISSON\n📅 ¿Qué día escanear?", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("scan_dia_"))
def callback_scan_dia(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)

    dia = "hoy" if call.data == "scan_dia_hoy" else "manana"
    bot.send_message(chat_id, "📅 Cargando partidos...")

    partidos = sportmonks.obtener_partidos_hoy() if dia == "hoy" else sportmonks.obtener_partidos_manana()

    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos")
        menu_principal(chat_id, uid)
        return

    # Agrupar por liga
    ligas = {}
    for p in partidos:
        lid = p["league_id"]
        if lid not in ligas:
            ligas[lid] = {"nombre": p["liga_nombre"], "pais": p["liga_pais"], "partidos": []}
        ligas[lid]["partidos"].append(p)

    user_data[uid].update({"partidos": partidos, "ligas_scan": ligas, "dia_scan": dia})

    # Mostrar ligas para elegir
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(InlineKeyboardButton(
        f"🔍 Todas las ligas ({len(partidos)} partidos)",
        callback_data="scan_liga_todas"))
    lista_ligas = []
    for lid, info in ligas.items():
        tier = TODAS_LIGAS.get(lid, {}).get("tier", 2)
        lista_ligas.append((lid, info, tier))
    lista_ligas.sort(key=lambda x: (x[2], x[1]["nombre"]))
        
    for lid, info, tier in lista_ligas:
        n = len(info["partidos"])
        estrella = "⭐ " if tier == 1 else ""
        markup.add(InlineKeyboardButton(
            f"{estrella}{info['pais']} {info['nombre']} ({n})",
            callback_data=f"scan_liga_{lid}"))
    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"))

    bot.send_message(chat_id, "🏆 ¿Qué liga quieres escanear?", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("scan_liga_"))
def callback_scan_liga(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)

    eleccion = call.data.replace("scan_liga_", "")
    ligas = user_data.get(uid, {}).get("ligas_scan", {})
    todos_partidos = user_data.get(uid, {}).get("partidos", [])

    if eleccion == "todas":
        partidos_scan = todos_partidos[:12]
        nombre_scan = "Todas las ligas"
    else:
        lid = int(eleccion)
        partidos_scan = ligas.get(lid, {}).get("partidos", [])[:12]
        nombre_scan = ligas.get(lid, {}).get("nombre", "Liga")

    if not partidos_scan:
        bot.send_message(chat_id, "❌ No hay partidos en esta liga")
        menu_principal(chat_id, uid)
        return

    bot.send_message(chat_id,
        f"📐 Escaneando {len(partidos_scan)} partidos — {nombre_scan}\n"
        f"⚠️ Esto puede tardar 2-3 minutos...")

    reportes = []
    for p in partidos_scan:
        fid = p["fixture_id"]
        af_fid = _resolver_fixture_id(uid, fid)
        if af_fid == 0:
            continue
        reporte = sportmonks.generar_reporte_completo(af_fid)
        if not reporte.startswith("❌"):
            reportes.append({
                "home": p["home_name"], "away": p["away_name"],
                "liga": p.get("liga_nombre", ""), "reporte": reporte
            })

    if not reportes:
        bot.send_message(chat_id, "❌ No se pudieron cargar partidos")
        menu_principal(chat_id, uid)
        return

    resultado = scanner_poisson(reportes, modo="grinding")

    if len(resultado) > 4000:
        for parte in [resultado[i:i+4000] for i in range(0, len(resultado), 4000)]:
            bot.send_message(chat_id, parte)
    else:
        bot.send_message(chat_id, resultado)

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🔍 Otra liga", callback_data=f"scan_dia_{'hoy' if user_data.get(uid,{}).get('dia_scan')=='hoy' else 'manana'}"),
        InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"),
    )
    bot.send_message(chat_id, "¿Qué hacemos?", reply_markup=markup)

# ═══════════════════════════════════════════
# COMBINADA — Flujo simple y robusto
# ═══════════════════════════════════════════

def iniciar_combinada(chat_id, uid):
    """Menú de tipo de combinada — igual que la versión v3.0 que funcionaba bien."""
    user_data[uid] = user_data.get(uid, {})
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("🌍 Varios partidos — 1 pick por partido",
                             callback_data="combi_tipo_clasica"),
        InlineKeyboardButton("🎯 Mismo partido — Varias apuestas de 1 solo juego",
                             callback_data="combi_tipo_sgp"),
        InlineKeyboardButton("🔀 Mixta — Varios partidos + varias de uno",
                             callback_data="combi_tipo_mixta"),
        InlineKeyboardButton("🛡️ Sistema — Apuestas 3, ganas con 2 aciertos",
                             callback_data="combi_tipo_sistema"),
        InlineKeyboardButton("🔙 Atrás", callback_data="menu_volver"),
    )
    bot.send_message(chat_id,
        "🔗 ARMAR COMBINADA\n\n"
        "🌍 Varios partidos: 1 pick de cada partido (la clásica)\n"
        "🎯 Mismo partido: Combina mercados de 1 solo juego\n"
        "🔀 Mixta: Mezcla de ambas\n"
        "🛡️ Sistema: 3 picks — ganas si aciertas 2 de 3",
        reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("combi_tipo_"))
def callback_combi_tipo(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    tipo = call.data.replace("combi_tipo_", "")
    user_data[uid] = user_data.get(uid, {})
    user_data[uid]["combi_tipo"] = tipo

    if tipo == "sgp":
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("Hoy", callback_data="sgpv2_dia_hoy"),
            InlineKeyboardButton("Mañana", callback_data="sgpv2_dia_manana"),
        )
        markup.add(InlineKeyboardButton("Atras", callback_data="menu_combinada"))
        bot.send_message(
            chat_id,
            "MISMO PARTIDO\n\n"
            "Elige el dia para ver primero las ligas disponibles y luego el partido.",
            reply_markup=markup,
        )
        return
    elif tipo == "sistema":
        # Sistema siempre 3 patas, no pide número
        user_data[uid]["combi_patas"] = 3
        bot.send_message(chat_id, "🛡️ SISTEMA 2 de 3\n\n🧠 Buscando las 3 mejores apuestas del día...")
        _ejecutar_combinada(chat_id, uid, 3, "sistema")
        return
    else:
        # Clásica o Mixta: pedir cantidad de patas
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("2 patas", callback_data="combi_patas_2"),
            InlineKeyboardButton("3 patas", callback_data="combi_patas_3"),
        )
        markup.add(
            InlineKeyboardButton("4 patas", callback_data="combi_patas_4"),
            InlineKeyboardButton("5 patas", callback_data="combi_patas_5"),
        )
        markup.add(InlineKeyboardButton("🔙 Atrás", callback_data="menu_combinada"))
        label = "VARIOS PARTIDOS" if tipo == "clasica" else "MIXTA"
        bot.send_message(chat_id, f"🔗 {label}\n\n¿Cuántas patas?", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("combi_patas_"))
def callback_combi_patas(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    patas = int(call.data.replace("combi_patas_", ""))
    user_data[uid] = user_data.get(uid, {})
    user_data[uid]["combi_patas"] = patas
    tipo = user_data[uid].get("combi_tipo", "clasica")
    bot.send_message(chat_id, f"🧠 Armando combinada de {patas} patas... (puede tardar 30-60 seg)")
    _ejecutar_combinada(chat_id, uid, patas, tipo)


# ─── Same Game Parlay: elegir partido ───

@bot.callback_query_handler(func=lambda c: c.data.startswith("sgp_dia_"))
def callback_sgp_dia(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    dia = call.data.replace("sgp_dia_", "")

    partidos = sportmonks.obtener_partidos_hoy() if dia == "hoy" else sportmonks.obtener_partidos_manana()
    partidos = [p for p in partidos if p.get("state_id", 0) != 5]

    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos disponibles.")
        menu_principal(chat_id, uid)
        return

    markup = InlineKeyboardMarkup(row_width=1)
    for i, p in enumerate(partidos[:15]):
        texto_btn = f"{p['liga_pais']} {p['home_name']} vs {p['away_name']} | {p.get('hora','?')}"
        markup.add(InlineKeyboardButton(texto_btn, callback_data=f"sgp_elegir_{i}"))
    markup.add(InlineKeyboardButton("🔙 Atrás", callback_data="menu_combinada"))

    user_data[uid]["sgp_partidos"] = partidos[:15]
    bot.send_message(chat_id, "⚽ Elige el partido:", reply_markup=markup)


@bot.callback_query_handler(func=lambda c: c.data.startswith("sgp_elegir_"))
def callback_sgp_elegir(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    idx = int(call.data.replace("sgp_elegir_", ""))

    partidos = user_data.get(uid, {}).get("sgp_partidos", [])
    if idx >= len(partidos):
        bot.send_message(chat_id, "❌ Partido no encontrado")
        return

    partido = partidos[idx]
    bot.send_message(chat_id,
        f"🧠 Armando Same Game Parlay de {partido['home_name']} vs {partido['away_name']}...")

    reporte = sportmonks.generar_reporte_completo(partido["fixture_id"])
    if reporte.startswith("❌"):
        bot.send_message(chat_id, reporte)
        menu_principal(chat_id, uid)
        return

    perfil = get_perfil(uid)
    reto_dict = _construir_reto_dict(perfil) if tiene_perfil(uid) else None
    resultado = armar_combinada_mismo_partido(
        reporte=reporte,
        home=partido["home_name"],
        away=partido["away_name"],
        liga=f"{partido.get('liga_pais','')} {partido.get('liga_nombre','')}",
        hora=partido.get("hora", "?"),
        bankroll=perfil.get("bankroll", 0),
        reto=reto_dict,
    )

    _enviar_resultado_combinada(chat_id, resultado)


def _ejecutar_combinada(chat_id, uid, patas, tipo):
    """Obtiene todos los partidos del día, los analiza y arma la combinada."""
    partidos = sportmonks.obtener_partidos_hoy()
    partidos = [p for p in partidos if p.get("state_id", 0) != 5]

    if not partidos:
        bot.send_message(chat_id, "❌ No hay partidos hoy.")
        menu_principal(chat_id, uid)
        return

    reportes = []
    total = min(len(partidos), 12)
    for i, p in enumerate(partidos[:12]):
        reporte = sportmonks.generar_reporte_completo(p["fixture_id"])
        if not reporte.startswith("❌"):
            reportes.append({
                "fixture_id": p["fixture_id"],
                "home": p["home_name"], "away": p["away_name"],
                "liga": f"{p.get('liga_pais','')} {p.get('liga_nombre','')}",
                "hora": p.get("hora", "?"), "reporte": reporte,
            })

    if len(reportes) < 2:
        bot.send_message(chat_id, f"❌ Solo hay {len(reportes)} partidos disponibles.")
        menu_principal(chat_id, uid)
        return

    perfil = get_perfil(uid)
    bankroll = perfil.get("bankroll", 0)
    resultado = armar_combinada_poisson(reportes, modo=tipo, bankroll=bankroll)
    _enviar_resultado_combinada(chat_id, resultado)


def _enviar_resultado_combinada(chat_id, resultado):
    """Envía el resultado de la combinada con botones de acción."""
    if len(resultado) > 4000:
        for parte in [resultado[i:i+4000] for i in range(0, len(resultado), 4000)]:
            bot.send_message(chat_id, parte)
    else:
        bot.send_message(chat_id, resultado)

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🔄 Otra combinación", callback_data="menu_combinada"),
        InlineKeyboardButton("🏠 Menú", callback_data="menu_volver"),
    )
    bot.send_message(chat_id, "👆 ¿Qué quieres hacer?", reply_markup=markup)


def _construir_reto_dict(perfil):
    """Construye dict del reto/bankroll para pasarle a ai_engine."""
    return {
        "modo": perfil.get("modo"),
        "capital_original": perfil.get("capital_original", 0),
        "acumulado": perfil.get("acumulado", 0),
        "meta": perfil.get("meta", 0),
        "paso": perfil.get("paso", 1),
        "pasos_estimados": perfil.get("pasos_estimados", 7),
        "estrategia": perfil.get("estrategia", "moderado"),
        "plata_segura": perfil.get("plata_segura", 0),
        "checkpoints": perfil.get("checkpoints", []),
        "bankroll": perfil.get("bankroll", 0),
        "dias": perfil.get("dias", 30),
        "dia_actual": perfil.get("dia_actual", 1),
        "ganadas": perfil.get("ganadas", 0),
        "perdidas": perfil.get("perdidas", 0),
        "progreso": perfil.get("progreso", 0),
    }

# ═══════════════════════════════════════════
# MONITOR — Verifica resultados automáticamente
# ═══════════════════════════════════════════

def monitor_apuestas():
    """Thread que verifica resultados cada 5 min"""
    while True:
        try:
            time.sleep(300)
            tracking.verificar_resultados_pendientes()
        except Exception as e:
            print(f"[Monitor] Error: {e}")


# ═══════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("sgpv2_dia_"))
def callback_sgpv2_dia(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    dia = call.data.replace("sgpv2_dia_", "")

    partidos = sportmonks.obtener_partidos_hoy() if dia == "hoy" else sportmonks.obtener_partidos_manana()
    partidos = [p for p in partidos if p.get("state_id", 0) != 5]

    if not partidos:
        bot.send_message(chat_id, "No hay partidos disponibles.")
        menu_principal(chat_id, uid)
        return

    ligas = {}
    for p in partidos:
        lid = p["league_id"]
        if lid not in ligas:
            ligas[lid] = {"nombre": p["liga_nombre"], "pais": p["liga_pais"], "partidos": []}
        ligas[lid]["partidos"].append(p)

    user_data.setdefault(uid, {})
    user_data[uid]["sgpv2_ligas"] = ligas
    _mostrar_ligas_sgpv2(chat_id, uid)


def _mostrar_ligas_sgpv2(chat_id, uid):
    ligas = user_data.get(uid, {}).get("sgpv2_ligas", {})
    markup = InlineKeyboardMarkup(row_width=1)
    lista_ligas = []
    for lid, info in ligas.items():
        tier = TODAS_LIGAS.get(lid, {}).get("tier", 2)
        lista_ligas.append((lid, info, tier))
    lista_ligas.sort(key=lambda x: (x[2], x[1]["nombre"]))

    for lid, info, tier in lista_ligas:
        estrella = "* " if tier == 1 else ""
        markup.add(InlineKeyboardButton(
            f"{estrella}{info['pais']} {info['nombre']} ({len(info['partidos'])})",
            callback_data=f"sgpv2_liga_{lid}",
        ))

    markup.add(InlineKeyboardButton("Atras", callback_data="menu_combinada"))
    bot.send_message(
        chat_id,
        "MISMO PARTIDO\n\n"
        "Elige la liga:",
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("sgpv2_liga_"))
def callback_sgpv2_liga(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    lid = int(call.data.replace("sgpv2_liga_", ""))

    ligas = user_data.get(uid, {}).get("sgpv2_ligas", {})
    liga_info = ligas.get(lid, {})
    partidos = liga_info.get("partidos", [])
    if not partidos:
        bot.send_message(chat_id, "No hay partidos en esta liga.")
        return

    markup = InlineKeyboardMarkup(row_width=1)
    for i, p in enumerate(partidos[:20]):
        texto_btn = f"{p['home_name']} vs {p['away_name']} | {p.get('hora', '?')}"
        markup.add(InlineKeyboardButton(texto_btn, callback_data=f"sgpv2_elegir_{lid}_{i}"))
    markup.add(InlineKeyboardButton("Otras ligas", callback_data="sgpv2_ligas_volver"))
    bot.send_message(
        chat_id,
        f"{liga_info.get('nombre', '')}\n\nElige el partido:",
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda c: c.data == "sgpv2_ligas_volver")
def callback_sgpv2_ligas_volver(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    _mostrar_ligas_sgpv2(chat_id, uid)


@bot.callback_query_handler(func=lambda c: c.data.startswith("sgpv2_elegir_"))
def callback_sgpv2_elegir(call):
    uid = get_uid(call)
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    partes = call.data.split("_")
    if len(partes) != 4:
        bot.send_message(chat_id, "Partido no encontrado")
        return

    lid = int(partes[2])
    idx = int(partes[3])
    ligas = user_data.get(uid, {}).get("sgpv2_ligas", {})
    partidos = ligas.get(lid, {}).get("partidos", [])
    if idx >= len(partidos):
        bot.send_message(chat_id, "Partido no encontrado")
        return

    partido = partidos[idx]
    bot.send_message(
        chat_id,
        f"Armando SGP de {partido['home_name']} vs {partido['away_name']}..."
    )

    reporte = sportmonks.generar_reporte_completo(partido["fixture_id"])
    if reporte.startswith("❌") or reporte.startswith("âŒ"):
        bot.send_message(chat_id, reporte)
        menu_principal(chat_id, uid)
        return

    perfil = get_perfil(uid)
    reto_dict = _construir_reto_dict(perfil) if tiene_perfil(uid) else None
    resultado = armar_combinada_mismo_partido(
        reporte=reporte,
        home=partido["home_name"],
        away=partido["away_name"],
        liga=f"{partido.get('liga_pais', '')} {partido.get('liga_nombre', '')}",
        hora=partido.get("hora", "?"),
        bankroll=perfil.get("bankroll", 0),
        reto=reto_dict,
    )
    _enviar_resultado_combinada(chat_id, resultado)


if __name__ == "__main__":
    cargar_db()
    print("🦾 BOT ANALISTA ÉLITE v4.0")
    print("📐 Motor Poisson activo")
    print("📅 Calendario: SofaScore (gratis) + AF fallback")
    print("💰 Grinding por defecto")
    print("🚀 Iniciando bot...\n")

    # Thread de monitoreo
    t = threading.Thread(target=monitor_apuestas, daemon=True)
    t.start()

    # Polling
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=30)
        except Exception as e:
            print(f"Error polling: {e}")
            time.sleep(10)
