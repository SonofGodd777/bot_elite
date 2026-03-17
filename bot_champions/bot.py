from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import telebot
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

if __package__ in {None, ""}:
    ROOT_DIR = Path(__file__).resolve().parents[1]
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    from bot_champions.services import (  # type: ignore
        buscar_partido,
        generar_analisis_champions,
        obtener_partidos_champions,
    )
    from bot_champions.settings import (  # type: ignore
        BOT_NAME,
        DEFAULT_MODE,
        TELEGRAM_TOKEN_CHAMPIONS,
    )
else:
    from bot_champions.services import (
        buscar_partido,
        generar_analisis_champions,
        obtener_partidos_champions,
    )
    from bot_champions.settings import BOT_NAME, DEFAULT_MODE, TELEGRAM_TOKEN_CHAMPIONS


if not TELEGRAM_TOKEN_CHAMPIONS:
    raise RuntimeError(
        "Falta TELEGRAM_TOKEN_CHAMPIONS en .env "
        "(o TELEGRAM_TOKEN como fallback temporal)."
    )


bot = telebot.TeleBot(TELEGRAM_TOKEN_CHAMPIONS, parse_mode=None)
user_state = {}
analysis_cache = {}


def _uid(message_or_call) -> int:
    return int(message_or_call.from_user.id)


def _menu_markup() -> InlineKeyboardMarkup:
    n_hoy = len(obtener_partidos_champions("hoy"))
    n_manana = len(obtener_partidos_champions("manana"))
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton(f"🏆 Champions hoy ({n_hoy})", callback_data="ucl_day_hoy"),
        InlineKeyboardButton(f"🌙 Champions mañana ({n_manana})", callback_data="ucl_day_manana"),
    )
    return markup


def _post_analysis_markup(fixture_id: int, dia: str) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🔄 Re-analizar", callback_data=f"ucl_fix_{fixture_id}"),
        InlineKeyboardButton("📄 Ver reporte", callback_data=f"ucl_rep_{fixture_id}"),
    )
    markup.add(
        InlineKeyboardButton("⚽ Otros partidos", callback_data=f"ucl_day_{dia}"),
        InlineKeyboardButton("🏠 Menú", callback_data="ucl_menu"),
    )
    return markup


def enviar_menu(chat_id: int):
    texto = textwrap.dedent(
        f"""\
        🧪 {BOT_NAME}
        Extensión paralela para depurar solo Champions League.

        Enfoque v1:
        - solo Champions
        - solo prepartido
        - un flujo más limpio para detectar errores rápido

        Elige qué jornada quieres revisar:
        """
    )
    bot.send_message(chat_id, texto, reply_markup=_menu_markup())


def _guardar_partidos(uid: int, dia: str, partidos: list[dict]):
    if uid not in user_state:
        user_state[uid] = {}
    user_state[uid]["dia"] = dia
    user_state[uid]["partidos"] = partidos


def mostrar_partidos(chat_id: int, uid: int, dia: str):
    bot.send_message(chat_id, "📅 Cargando partidos de Champions...")
    partidos = obtener_partidos_champions(dia)
    _guardar_partidos(uid, dia, partidos)

    if not partidos:
        if dia == "hoy":
            partidos_manana = obtener_partidos_champions("manana")
            if partidos_manana:
                _guardar_partidos(uid, "manana", partidos_manana)
                markup = InlineKeyboardMarkup(row_width=2)
                markup.add(
                    InlineKeyboardButton(
                        f"🌙 Ver Champions mañana ({len(partidos_manana)})",
                        callback_data="ucl_day_manana",
                    ),
                    InlineKeyboardButton("🏠 Menú", callback_data="ucl_menu"),
                )
                bot.send_message(
                    chat_id,
                    "ℹ️ Hoy no hay partidos de Champions.\n"
                    f"Pero mañana sí hay {len(partidos_manana)} juego(s) cargados.",
                    reply_markup=markup,
                )
                return
        bot.send_message(
            chat_id,
            f"❌ No encontré partidos de Champions para {'mañana' if dia == 'manana' else 'hoy'}.",
            reply_markup=_menu_markup(),
        )
        return

    markup = InlineKeyboardMarkup(row_width=1)
    for partido in partidos:
        home = partido.get("home_name", "?")
        away = partido.get("away_name", "?")
        hora = partido.get("hora", "--:--")
        live_badge = " ⚡" if partido.get("en_vivo") else ""
        markup.add(
            InlineKeyboardButton(
                f"{home} vs {away} | {hora}{live_badge}",
                callback_data=f"ucl_fix_{partido['fixture_id']}",
            )
        )
    markup.add(InlineKeyboardButton("🏠 Menú", callback_data="ucl_menu"))

    titulo = "🌙 Champions mañana" if dia == "manana" else "🏆 Champions hoy"
    bot.send_message(chat_id, f"{titulo}\nElige el partido:", reply_markup=markup)


def ejecutar_analisis(chat_id: int, uid: int, fixture_id: int):
    datos = user_state.get(uid, {})
    partidos = datos.get("partidos", [])
    dia = datos.get("dia", "hoy")
    partido = buscar_partido(partidos, fixture_id)

    if not partido:
        bot.send_message(chat_id, "❌ No pude ubicar ese partido dentro del flujo cargado.")
        mostrar_partidos(chat_id, uid, dia)
        return

    if partido.get("en_vivo"):
        bot.send_message(
            chat_id,
            "⏸️ Esta primera versión está pensada para prepartido.\n"
            "Si ese juego ya está en vivo, mejor lo dejamos fuera del laboratorio por ahora."
        )
        mostrar_partidos(chat_id, uid, dia)
        return

    bot.send_message(chat_id, "📐 Calculando análisis prepartido de Champions...")
    resultado = generar_analisis_champions(partido, modo=DEFAULT_MODE)
    texto = resultado["texto"]
    reporte = resultado["reporte"]

    if uid not in analysis_cache:
        analysis_cache[uid] = {}
    analysis_cache[uid][fixture_id] = {
        "texto": texto,
        "reporte": reporte,
        "dia": dia,
    }

    bot.send_message(
        chat_id,
        texto[:4000],
        reply_markup=_post_analysis_markup(fixture_id, dia),
    )


@bot.message_handler(commands=["start", "menu"])
def handle_start(message):
    enviar_menu(message.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "ucl_menu")
def callback_menu(call):
    bot.answer_callback_query(call.id)
    enviar_menu(call.message.chat.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_day_"))
def callback_day(call):
    bot.answer_callback_query(call.id)
    dia = call.data.replace("ucl_day_", "", 1)
    mostrar_partidos(call.message.chat.id, _uid(call), dia)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_fix_"))
def callback_fix(call):
    bot.answer_callback_query(call.id)
    fixture_id = int(call.data.replace("ucl_fix_", "", 1))
    ejecutar_analisis(call.message.chat.id, _uid(call), fixture_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_rep_"))
def callback_rep(call):
    bot.answer_callback_query(call.id)
    fixture_id = int(call.data.replace("ucl_rep_", "", 1))
    uid = _uid(call)
    cached = analysis_cache.get(uid, {}).get(fixture_id)
    if not cached or not cached.get("reporte"):
        bot.send_message(call.message.chat.id, "❌ No tengo reporte guardado para ese análisis.")
        return

    reporte = cached["reporte"]
    for i in range(0, min(len(reporte), 12000), 3900):
        bot.send_message(call.message.chat.id, reporte[i:i + 3900])


def main():
    print(f"[{BOT_NAME}] levantando bot paralelo...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)


if __name__ == "__main__":
    main()
