import argparse
import json

from ai_engine import (
    _betplay_find_best_event,
    _obtener_cuotas_betplay_directas,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--away", required=True)
    parser.add_argument("--league", required=True)
    parser.add_argument("--contains", default="")
    parser.add_argument("--show-raw", action="store_true")
    args = parser.parse_args()

    item, offers = _betplay_find_best_event(args.home, args.away, args.league)
    if not item:
        print("SIN_EVENTO")
        return

    ev = item.get("event", {}) or {}
    print("EVENTO_ENCONTRADO")
    print(json.dumps({
        "event_id": ev.get("id"),
        "home": ev.get("homeName") or ev.get("home", {}).get("name"),
        "away": ev.get("awayName") or ev.get("away", {}).get("name"),
        "league": ev.get("group") or ev.get("groupName"),
        "offers_listview": len(offers or []),
    }, ensure_ascii=False, indent=2))

    cuotas = _obtener_cuotas_betplay_directas(args.home, args.away, args.league)
    keys = sorted(cuotas.keys())

    if args.contains:
        keys = [k for k in keys if args.contains.lower() in k.lower()]

    print("\nTOTAL_KEYS:", len(keys))
    for k in keys[:200]:
        print(f"{k} -> {cuotas[k]}")

    if args.show_raw:
        print("\nRAW_OFFERS")
        for offer in offers or []:
            print(json.dumps(offer, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
