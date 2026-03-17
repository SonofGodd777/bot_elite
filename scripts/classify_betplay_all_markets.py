from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections import Counter
from typing import Any

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot_champions.parsers.betplay_catalog_parser import (  # noqa: E402
    flatten_betplay_offers,
    mark_multilayer_duplicates,
)

from ai_engine import (  # noqa: E402
    BETPLAY_EVENT_ENDPOINTS,
    _betplay_extract_line,
    _betplay_find_best_event,
    _betplay_find_betoffers_root,
    _betplay_get_json,
)


ROW_FIELDS = [
    "market_uid",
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
    "family",
    "scope",
    "period",
    "entity_type",
    "entity_name",
    "selection",
    "market_bucket",
    "is_combo",
    "duplicate_multilayer",
]


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    return " ".join(text.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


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


def _rows_sort_key(row: dict[str, str]) -> tuple:
    try:
        odds_sort = float(row.get("odds_decimal", "") or 0.0)
    except ValueError:
        odds_sort = 0.0
    return (
        row.get("family", "").lower(),
        row.get("scope", "").lower(),
        row.get("offer_name", "").lower(),
        row.get("participant", "").lower(),
        row.get("outcome_label", "").lower(),
        row.get("source_layer", "").lower(),
        odds_sort,
    )


def _print_counter(title: str, counter: Counter) -> None:
    print(title)
    for key, count in sorted(counter.items(), key=lambda item: (str(item[0]), item[1])):
        print(f"- {key}: {count}")
    print()


def _print_summary(event: dict[str, Any], rows: list[dict[str, str]]) -> None:
    print("EVENTO_ENCONTRADO")
    print(
        json.dumps(
            {
                "event_id": event.get("id"),
                "home": event.get("homeName") or (event.get("home", {}) or {}).get("name"),
                "away": event.get("awayName") or (event.get("away", {}) or {}).get("name"),
                "league": event.get("group") or event.get("groupName"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    print()
    print(f"TOTAL_ROWS:\t{len(rows)}")
    print(f"ROOT_ROWS:\t{sum(1 for row in rows if row['source_layer'] == 'root')}")
    print(f"DEEP_ROWS:\t{sum(1 for row in rows if row['source_layer'] == 'deep')}")
    print(f"DUPLICATE_MULTILAYER_ROWS:\t{sum(1 for row in rows if row['duplicate_multilayer'] == 'True')}")
    print()

    _print_counter("COUNTS_BY_FAMILY", Counter(row["family"] for row in rows))
    _print_counter("COUNTS_BY_BUCKET", Counter(row["market_bucket"] for row in rows))
    _print_counter("COUNTS_BY_SCOPE", Counter(row["scope"] for row in rows))
    _print_counter("COUNTS_BY_PERIOD", Counter(row["period"] for row in rows))


def _print_rows(rows: list[dict[str, str]]) -> None:
    print("\t".join(ROW_FIELDS))
    for row in rows:
        print("\t".join(_clean_cell(row.get(field, "")) for field in ROW_FIELDS))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Catalogo total y etiquetado de mercados BetPlay/Kambi para un partido.",
    )
    parser.add_argument("--home", required=True, help="Nombre del equipo local")
    parser.add_argument("--away", required=True, help="Nombre del equipo visitante")
    parser.add_argument("--league", required=True, help="Nombre de la liga/torneo")
    parser.add_argument(
        "--raw-json",
        action="store_true",
        help="Imprime tambien el payload crudo con event, offers_root y offers_deep",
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

    home_name = _clean_cell(event.get("homeName") or (event.get("home", {}) or {}).get("name") or args.home)
    away_name = _clean_cell(event.get("awayName") or (event.get("away", {}) or {}).get("name") or args.away)

    rows = flatten_betplay_offers(
        "root",
        event_id,
        offers_root,
        home_name,
        away_name,
        _betplay_extract_line,
    ) + flatten_betplay_offers(
        "deep",
        event_id,
        offers_deep,
        home_name,
        away_name,
        _betplay_extract_line,
    )
    rows = mark_multilayer_duplicates(rows)

    printable_rows: list[dict[str, str]] = []
    for row in rows:
        printable_rows.append(
            {
                "market_uid": row.market_uid,
                "source_layer": row.source_layer,
                "event_id": row.event_id,
                "offer_id": row.offer_id,
                "criterion_id": row.criterion_id,
                "outcome_id": row.outcome_id,
                "offer_label": row.offer_label,
                "offer_name": row.offer_name,
                "criterion_label": row.criterion_label,
                "outcome_label": row.outcome_label,
                "participant": row.participant,
                "odds_decimal": "" if row.odds_decimal is None else f"{row.odds_decimal:.2f}",
                "line_guess": row.line_guess,
                "cashout_available": row.cashout_available,
                "suspended": row.suspended,
                "family": row.family.value,
                "scope": row.scope.value,
                "period": row.period.value,
                "entity_type": row.entity_type.value,
                "entity_name": row.entity_name,
                "selection": row.selection.value,
                "market_bucket": row.market_bucket,
                "is_combo": str(row.is_combo),
                "duplicate_multilayer": str(row.duplicate_multilayer),
            }
        )

    printable_rows = sorted(printable_rows, key=_rows_sort_key)

    _print_summary(event, printable_rows)
    _print_rows(printable_rows)

    if args.raw_json:
        print()
        print("RAW_JSON")
        print(
            json.dumps(
                {
                    "event": event,
                    "offers_root": offers_root,
                    "offers_deep": offers_deep,
                },
                ensure_ascii=False,
                indent=2,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
