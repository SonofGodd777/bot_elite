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

from ai_engine import (  # noqa: E402
    BETPLAY_EVENT_ENDPOINTS,
    _betplay_extract_line,
    _betplay_find_best_event,
    _betplay_find_betoffers_root,
    _betplay_get_json,
)
from bot_champions.analysis.candidate_board import build_candidate_board  # noqa: E402
from bot_champions.parsers.betplay_catalog_parser import (  # noqa: E402
    flatten_betplay_offers,
    mark_multilayer_duplicates,
)


ROW_FIELDS = [
    "candidate_uid",
    "market_bucket",
    "family",
    "scope",
    "period",
    "entity_type",
    "entity_name",
    "selection",
    "line_guess",
    "odds",
    "source_layers",
    "raw_count",
    "duplicate_multilayer",
    "display",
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


def _print_counter(title: str, counter: Counter) -> None:
    print(title)
    for key, count in sorted(counter.items(), key=lambda item: (str(item[0]), item[1])):
        print(f"- {key}: {count}")
    print()


def _print_rows(rows: list[dict[str, str]]) -> None:
    print("\t".join(ROW_FIELDS))
    for row in rows:
        print("\t".join(_clean_cell(row.get(field, "")) for field in ROW_FIELDS))


def main() -> int:
    parser = argparse.ArgumentParser(description="Construye el tablero amplio de candidatos BetPlay para Claude.")
    parser.add_argument("--home", required=True, help="Nombre del equipo local")
    parser.add_argument("--away", required=True, help="Nombre del equipo visitante")
    parser.add_argument("--league", required=True, help="Nombre de la liga/torneo")
    parser.add_argument("--min-odds", type=float, default=1.50, help="Cuota minima para entrar al tablero")
    parser.add_argument("--raw-json", action="store_true", help="Imprime tambien event, offers_root y offers_deep")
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

    catalog_rows = flatten_betplay_offers(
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
    catalog_rows = mark_multilayer_duplicates(catalog_rows)

    board = build_candidate_board(catalog_rows, home_name, away_name, args.min_odds)

    print("EVENTO_ENCONTRADO")
    print(
        json.dumps(
            {
                "event_id": event.get("id"),
                "home": home_name,
                "away": away_name,
                "league": event.get("group") or event.get("groupName"),
                "min_odds": args.min_odds,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    print()
    print(f"TOTAL_CATALOG_ROWS:\t{board.total_catalog_rows}")
    print(f"ELIGIBLE_ROWS:\t{board.eligible_rows}")
    print(f"UNIQUE_CANDIDATES:\t{len(board.unique_candidates)}")
    print()

    _print_counter("CANDIDATES_BY_BUCKET", Counter(item.market_bucket for item in board.unique_candidates))
    _print_counter("CANDIDATES_BY_FAMILY", Counter(item.family.value for item in board.unique_candidates))
    _print_counter("CANDIDATES_BY_SCOPE", Counter(item.scope.value for item in board.unique_candidates))

    printable_rows = [
        {
            "candidate_uid": row.candidate_uid,
            "market_bucket": row.market_bucket,
            "family": row.family.value,
            "scope": row.scope.value,
            "period": row.period.value,
            "entity_type": row.entity_type.value,
            "entity_name": row.entity_name,
            "selection": row.selection.value,
            "line_guess": row.line_guess,
            "odds": f"{row.odds:.2f}",
            "source_layers": ",".join(row.source_layers),
            "raw_count": str(row.raw_count),
            "duplicate_multilayer": str(row.duplicate_multilayer),
            "display": row.display,
        }
        for row in board.unique_candidates
    ]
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
