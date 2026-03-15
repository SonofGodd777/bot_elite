import json

def get_shots():
    with open('scripts/odds_debug_dump.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    with open('scripts/shots_dump.txt', 'w', encoding='utf-8') as out:
        for p in data.get('odds', []):
            for b in p.get('bookmakers', []):
                if b['name'] == 'Bet365':
                    for m in b.get('bets', []):
                        if "Player" in m['name'] and "Shot" in m['name']:
                            out.write(json.dumps(m, indent=2) + "\n")

if __name__ == "__main__":
    get_shots()
