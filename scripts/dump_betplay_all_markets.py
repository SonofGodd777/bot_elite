from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from typing import Any

from ai_engine import (
    BETPLAY_EVENT_ENDPOINTS,
    _betplay_extract_line,
    _betplay_find_best_event,
    _betplay_find_betoffers_root,
    _betplay_get_json,
)


ROW_FIELDS = [
    "source_layer",
    "event_id",
    "offer_id",
    "criterion_id",
    "outcome_id",
    "offer_label",
    "offer_name",
    "criterion_label",
    "outcome_label",
    "participant",
    "odds_decimal",
    "line_guess",
    "cashout_available",
    "suspended",
]


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    return " ".join(text.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


def _decimal_odds(outcome: dict[str, Any]) -> str:
    odds_raw = outcome.get("odds")
    if odds_raw is None:
        return ""
    try:
        odds = float(odds_raw) / 1000.0
    except Exception:
        return ""
    return f"{odds:.2f}"


def _line_guess(offer: dict[str, Any], outcome: dict[str, Any]) -> str:
    line = _betplay_extract_line(offer, outcome)
    if line is None:
        return ""
    return str(line).rstrip("0").rstrip(".")


def _pick_first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping:
            return mapping.get(key)
    return None


def _flatten_offers(source_layer: str, event_id: Any, offers: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for offer in offers or []:
        offer_type = offer.get("betOfferType", {}) or {}
        criterion = offer.get("criterion", {}) or {}
        outcomes = offer.get("outcomes", []) or []

        offer_id = _pick_first(offer, "id", "betOfferId")
        criterion_id = _pick_first(criterion, "id")
        offer_label = _pick_first(offer_type, "label", "englishLabel")
        offer_name = _pick_first(offer_type, "englishLabel", "label")
        criterion_label = _pick_first(criterion, "label", "englishLabel")

        for outcome in outcomes:
            row = {
                "source_layer": _clean_cell(source_layer),
                "event_id": _clean_cell(event_id),
                "offer_id": _clean_cell(offer_id),
                "criterion_id": _clean_cell(criterion_id),
                "outcome_id": _clean_cell(_pick_first(outcome, "id", "outcomeId")),
                "offer_label": _clean_cell(offer_label),
                "offer_name": _clean_cell(offer_name),
                "criterion_label": _clean_cell(criterion_label),
                "outcome_label": _clean_cell(_pick_first(outcome, "label", "englishLabel")),
                "participant": _clean_cell(_pick_first(outcome, "participant", "participantName")),
                "odds_decimal": _clean_cell(_decimal_odds(outcome)),
                "line_guess": _clean_cell(_line_guess(offer, outcome)),
                "cashout_available": _clean_cell(_pick_first(outcome, "cashOutAvailable", "cashoutAvailable", "cashOut", "cashout")),
                "suspended": _clean_cell(_pick_first(outcome, "suspended", "isSuspended")),
            }
            rows.append(row)
    return rows


def _rows_sort_key(row: dict[str, str]) -> tuple:
    try:
        odds_sort = float(row.get("odds_decimal", "") or 0.0)
    except ValueError:
        odds_sort = 0.0
    return (
        row.get("offer_name", "").lower(),
        row.get("participant", "").lower(),
        row.get("outcome_label", "").lower(),
        row.get("source_layer", "").lower(),
        odds_sort,
        row.get("offer_id", ""),
        row.get("outcome_id", ""),
    )


def _fetch_deep_offers(event_id: Any) -> list[dict[str, Any]]:
    offers_deep: list[dict[str, Any]] = []
    if not event_id:
        return offers_deep

    for path_tpl in BETPLAY_EVENT_ENDPOINTS:
        data = _betplay_get_json(path_tpl.format(event_id=event_id))
        if not data:
            continue
        found = _betplay_find_betoffers_root(data)
        if found:
            offers_deep.extend(found)
    return offers_deep


def _print_summary(event: dict[str, Any], rows: list[dict[str, str]], root_rows: list[dict[str, str]], deep_rows: list[dict[str, str]]) -> None:
    print("EVENTO_ENCONTRADO")
    print(json.dumps({
        "event_id": event.get("id"),
        "home": event.get("homeName") or (event.get("home", {}) or {}).get("name"),
        "away": event.get("awayName") or (event.get("away", {}) or {}).get("name"),
        "league": event.get("group") or event.get("groupName"),
    }, ensure_ascii=False, indent=2))
    print()
    print(f"TOTAL_ROWS:\t{len(rows)}")
    counts = Counter(row["source_layer"] for row in rows)
    print(f"ROOT_ROWS:\t{counts.get('root', 0)}")
    print(f"DEEP_ROWS:\t{counts.get('deep', 0)}")
    if not root_rows:
        print("WARN:\troot vacío")
    if not deep_rows:
        print("WARN:\tdeep vacío")
    print()


def _print_rows(rows: list[dict[str, str]]) -> None:
    print("\t".join(ROW_FIELDS))
    for row in rows:
        print("\t".join(_clean_cell(row.get(field, "")) for field in ROW_FIELDS))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Dump total y lossless de mercados BetPlay/Kambi para un partido.",
    )
    parser.add_argument("--home", required=True, help="Nombre del equipo local")
    parser.add_argument("--away", required=True, help="Nombre del equipo visitante")
    parser.add_argument("--league", required=True, help="Nombre de la liga/torneo")
    parser.add_argument(
        "--raw-json",
        action="store_true",
        help="Imprime también el payload crudo con event, offers_root y offers_deep",
    )
    args = parser.parse_args()

    item, offers_root = _betplay_find_best_event(args.home, args.away, args.league)
    if not item:
        print(
            f"SIN_EVENTO\thome={_clean_cell(args.home)}\taway={_clean_cell(args.away)}\tleague={_clean_cell(args.league)}"
        )
        return 1

    event = item.get("event", {}) or {}
    event_id = event.get("id")
    offers_root = offers_root or []
    offers_deep = _fetch_deep_offers(event_id)

    root_rows = _flatten_offers("root", event_id, offers_root)
    deep_rows = _flatten_offers("deep", event_id, offers_deep)
    all_rows = sorted(root_rows + deep_rows, key=_rows_sort_key)

    _print_summary(event, all_rows, root_rows, deep_rows)
    _print_rows(all_rows)

    if args.raw_json:
        print()
        print("RAW_JSON")
        print(json.dumps({
            "event": event,
            "offers_root": offers_root,
            "offers_deep": offers_deep,
        }, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
