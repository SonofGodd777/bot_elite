import argparse
import json
from typing import Any

import sportmonks


def _walk_sections(obj: Any, path: str = "", out: list | None = None) -> list:
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            new_path = f"{path}.{k}" if path else k
            out.append(new_path)
            _walk_sections(v, new_path, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:5]):
            new_path = f"{path}[{i}]"
            out.append(new_path)
            _walk_sections(v, new_path, out)
    return out


def _safe_preview(value: Any, max_len: int = 180) -> str:
    txt = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    txt = " ".join(txt.split())
    return txt[:max_len] + ("..." if len(txt) > max_len else "")


def main():
    parser = argparse.ArgumentParser(description="Explora qué trae FotMob para un partido.")
    parser.add_argument("--match-id", type=int, help="FotMob matchId directo")
    parser.add_argument("--home", help="Equipo local para buscar matchId")
    parser.add_argument("--away", help="Equipo visitante para buscar matchId")
    parser.add_argument("--date", help="Fecha YYYY-MM-DD")
    parser.add_argument("--provider", default="RushBet_Colombia", help="Provider para matchOdds")
    parser.add_argument("--country", default="COL", help="Código país para matchOdds")
    parser.add_argument("--dump-json", action="store_true", help="Imprime JSON completo de matchDetails")
    args = parser.parse_args()

    match_id = args.match_id or 0
    if not match_id:
        if not (args.home and args.away and args.date):
            raise SystemExit("Pasa --match-id o (--home --away --date).")
        match_id = sportmonks._fotmob_guess_match_id(args.home, args.away, args.date)

    if not match_id:
        raise SystemExit("No se pudo resolver el matchId de FotMob.")

    print(f"[FOTMOB] match_id={match_id}")

    match_details = sportmonks._fotmob_get_json(
        f"https://www.fotmob.com/api/data/matchDetails?matchId={match_id}",
        cache_name=f"fotmob_matchdetails_{match_id}",
        fecha=args.date,
        max_age_min=180,
    )
    match_odds = sportmonks._fotmob_get_json(
        f"https://www.fotmob.com/api/data/matchOdds?matchId={match_id}&ccode3={args.country}&bettingProvider={args.provider}",
        cache_name=f"fotmob_matchodds_{match_id}_{args.provider}_{args.country}",
        fecha=args.date,
        max_age_min=180,
    )

    print(f"[matchDetails] ok={bool(match_details)} keys={list(match_details.keys())[:20] if isinstance(match_details, dict) else []}")
    print(f"[matchOdds] ok={bool(match_odds)} keys={list(match_odds.keys())[:20] if isinstance(match_odds, dict) else []}")

    if match_details:
        insights = []
        sportmonks._fotmob_collect_insights(match_details, insights)
        players = []
        sportmonks._fotmob_collect_player_names(match_details, players)
        dedup_players = []
        seen = set()
        for p in players:
            k = sportmonks._fotmob_norm(p)
            if k and k not in seen:
                seen.add(k)
                dedup_players.append(p)

        print(f"[INSIGHTS] total={len(insights)}")
        for i, txt in enumerate(insights[:8], 1):
            print(f"  {i}. {_safe_preview(txt)}")

        print(f"[PLAYERS] total={len(dedup_players)}")
        for i, txt in enumerate(dedup_players[:20], 1):
            print(f"  {i}. {txt}")

        print("[SECTIONS]")
        for sec in sorted(set(_walk_sections(match_details)))[:120]:
            print(f"  - {sec}")

    if match_odds:
        print("[ODDS PREVIEW]")
        if isinstance(match_odds, dict):
            for k, v in list(match_odds.items())[:20]:
                print(f"  - {k}: {_safe_preview(v)}")

    if args.dump_json and match_details:
        print(json.dumps(match_details, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
