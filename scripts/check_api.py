"""
🔍 check_api.py — Ver cuántas API calls quedan hoy
"""
import requests
from config import APIFOOTBALL_KEY, APIFOOTBALL_BASE

def check():
    url = f"{APIFOOTBALL_BASE}/status"
    r = requests.get(url, headers={"x-apisports-key": APIFOOTBALL_KEY})
    data = r.json()
    resp = data.get("response", {})
    requests_info = resp.get("requests", {})
    current = requests_info.get("current", "?")
    limit_day = requests_info.get("limit_day", 7500)
    remaining = limit_day - (current if isinstance(current, int) else 0)
    print(f"📊 API-Football Status:")
    print(f"   Usadas hoy: {current}")
    print(f"   Límite: {limit_day}")
    print(f"   Disponibles: {remaining}")
    print(f"   Reset: 6pm hora Colombia")
    return resp

if __name__ == "__main__":
    check()
