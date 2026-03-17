from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path
from time import perf_counter

import telebot
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup


if __package__ in {None, ""}:
    ROOT_DIR = Path(__file__).resolve().parents[1]
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

from bot_champions.app.match_service import build_match_bundle, find_match, list_matches
from bot_champions.analysis.narrative_engine import judge_bundle
from bot_champions.core.config import BOT_NAME, TELEGRAM_TOKEN_CHAMPIONS
from bot_champions.core.models import MatchLabBundle
from bot_champions.presentation.renderer import render_match_bundle
from bot_champions.utils.trace import trace, trace_elapsed


if not TELEGRAM_TOKEN_CHAMPIONS:
    raise RuntimeError("Falta TELEGRAM_TOKEN_CHAMPIONS en .env")


bot = telebot.TeleBot(TELEGRAM_TOKEN_CHAMPIONS, parse_mode=None)
user_state: dict[int, dict] = {}
bundle_cache: dict[int, dict[int, dict]] = {}


def _uid(message_or_call) -> int:
    return int(message_or_call.from_user.id)


def _menu_markup() -> InlineKeyboardMarkup:
    today_count = len(list_matches("hoy"))
    tomorrow_count = len(list_matches("manana"))
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton(f"Champions hoy ({today_count})", callback_data="ucl_day_hoy"),
        InlineKeyboardButton(f"Champions manana ({tomorrow_count})", callback_data="ucl_day_manana"),
    )
    return markup


def _post_analysis_markup(fixture_id: int, day_key: str) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("Ver raw goles", callback_data=f"ucl_raw_{fixture_id}"),
    )
    markup.add(
        InlineKeyboardButton("Otros partidos", callback_data=f"ucl_day_{day_key}"),
        InlineKeyboardButton("Menu", callback_data="ucl_menu"),
    )
    return markup


def _store_matches(user_id: int, day_key: str, matches: list[dict]) -> None:
    user_state.setdefault(user_id, {})
    user_state[user_id]["day_key"] = day_key
    user_state[user_id]["matches"] = matches


def _shown_uids(user_id: int, fixture_id: int) -> set[str]:
    shown = (((user_state.get(user_id, {}) or {}).get("shown_uids", {}) or {}).get(fixture_id, []))
    return {str(item) for item in shown if str(item).strip()}


def _remember_shown_uids(user_id: int, fixture_id: int, bundle: MatchLabBundle) -> None:
    shown_map = user_state.setdefault(user_id, {}).setdefault("shown_uids", {})
    current = {str(item) for item in shown_map.get(fixture_id, []) if str(item).strip()}
    verdict = bundle.judge_verdict
    if verdict is not None:
        current.update(strategy.candidate_uid for strategy in verdict.strategies if strategy.candidate_uid)
    shown_map[fixture_id] = sorted(current)


def send_menu(chat_id: int) -> None:
    text = textwrap.dedent(
        f"""\
        {BOT_NAME}
        Laboratorio de Champions orientado a semantica y contexto estructurado.

        Esta version no intenta maquillar picks.
        Primero canoniza mercados y muestra de donde sale cada cosa.
        """
    )
    bot.send_message(chat_id, text, reply_markup=_menu_markup())


def show_matches(chat_id: int, user_id: int, day_key: str) -> None:
    matches = list_matches(day_key)
    _store_matches(user_id, day_key, matches)

    if not matches:
        alt = "manana" if day_key == "hoy" else "hoy"
        alt_matches = list_matches(alt)
        markup = InlineKeyboardMarkup(row_width=2)
        if alt_matches:
            markup.add(
                InlineKeyboardButton(
                    f"Ver Champions {alt} ({len(alt_matches)})",
                    callback_data=f"ucl_day_{alt}",
                )
            )
        markup.add(InlineKeyboardButton("Menu", callback_data="ucl_menu"))
        bot.send_message(
            chat_id,
            f"No encontre partidos para {day_key}.",
            reply_markup=markup,
        )
        return

    markup = InlineKeyboardMarkup(row_width=1)
    for match in matches:
        home = match.get("home_name", "?")
        away = match.get("away_name", "?")
        hour = match.get("hora", "--:--")
        markup.add(
            InlineKeyboardButton(
                f"{home} vs {away} | {hour}",
                callback_data=f"ucl_fix_{match['fixture_id']}",
            )
        )
    markup.add(InlineKeyboardButton("Menu", callback_data="ucl_menu"))
    bot.send_message(chat_id, f"Champions {day_key}\nElige el partido:", reply_markup=markup)


def run_analysis(chat_id: int, user_id: int, fixture_id: int, explore: bool = False) -> None:
    total_started = perf_counter()
    state = user_state.get(user_id, {})
    matches = state.get("matches", [])
    day_key = state.get("day_key", "hoy")
    match = find_match(matches, fixture_id)
    if not match:
        bot.send_message(chat_id, "No pude ubicar ese partido dentro del flujo actual.")
        show_matches(chat_id, user_id, day_key)
        return

    if explore and fixture_id in bundle_cache.get(user_id, {}):
        trace(f"Run analysis | mode=explore | fixture_id={fixture_id} | user={user_id}")
        bot.send_message(chat_id, "Re-analizando y buscando otras 5 del mismo tablero...")
        try:
            started = perf_counter()
            bundle = MatchLabBundle.model_validate(bundle_cache[user_id][fixture_id])
            trace_elapsed("Cache restore", started, f"fixture_id={fixture_id}")
        except Exception as exc:
            bot.send_message(chat_id, f"Error reconstruyendo cache: {exc}")
            return
        started = perf_counter()
        bundle.judge_verdict = judge_bundle(
            bundle,
            exposed_uids=_shown_uids(user_id, fixture_id),
            explore_mode=True,
        )
        trace_elapsed("Judge explore", started, f"fixture_id={fixture_id}")
    else:
        trace(f"Run analysis | mode=fresh | fixture_id={fixture_id} | user={user_id}")
        bot.send_message(chat_id, "Construyendo contexto estructurado, parser canonico y ranking del partido...")
        try:
            started = perf_counter()
            bundle = build_match_bundle(fixture_id, seed_match=match)
            trace_elapsed("Build bundle", started, f"fixture_id={fixture_id}")
        except Exception as exc:
            bot.send_message(chat_id, f"Error armando el bundle: {exc}")
            return
        started = perf_counter()
        bundle.judge_verdict = judge_bundle(bundle)
        trace_elapsed("Judge fresh", started, f"fixture_id={fixture_id}")

    bundle_cache.setdefault(user_id, {})
    bundle_cache[user_id][fixture_id] = bundle.model_dump()
    _remember_shown_uids(user_id, fixture_id, bundle)
    shown_count = len(_shown_uids(user_id, fixture_id))
    trace(f"Shown memory | fixture_id={fixture_id} | stored={shown_count}")
    text = render_match_bundle(bundle)
    bot.send_message(chat_id, text[:4000], reply_markup=_post_analysis_markup(fixture_id, day_key))
    trace_elapsed("Run analysis done", total_started, f"fixture_id={fixture_id} | explore={explore}")


@bot.message_handler(commands=["start", "menu"])
def handle_start(message):
    send_menu(message.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "ucl_menu")
def callback_menu(call):
    bot.answer_callback_query(call.id)
    send_menu(call.message.chat.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_day_"))
def callback_day(call):
    bot.answer_callback_query(call.id)
    day_key = call.data.replace("ucl_day_", "", 1)
    show_matches(call.message.chat.id, _uid(call), day_key)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_fix_"))
def callback_fix(call):
    bot.answer_callback_query(call.id)
    fixture_id = int(call.data.replace("ucl_fix_", "", 1))
    run_analysis(call.message.chat.id, _uid(call), fixture_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_re_"))
def callback_re(call):
    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id, "Re-analizar queda desactivado temporalmente mientras cerramos esa parte.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("ucl_raw_"))
def callback_raw(call):
    bot.answer_callback_query(call.id)
    fixture_id = int(call.data.replace("ucl_raw_", "", 1))
    cached = bundle_cache.get(_uid(call), {}).get(fixture_id)
    if not cached:
        bot.send_message(call.message.chat.id, "No tengo raw guardado para ese partido.")
        return

    raw = cached.get("raw_goals_markets", [])
    payload = json.dumps(raw[:6], ensure_ascii=False, indent=2)
    for idx in range(0, len(payload), 3900):
        bot.send_message(call.message.chat.id, payload[idx:idx + 3900])


def main() -> None:
    print(f"[{BOT_NAME}] laboratorio semantico levantando...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)


if __name__ == "__main__":
    main()
