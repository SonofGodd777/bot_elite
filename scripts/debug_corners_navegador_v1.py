"""
debug_corners_navegador_v1.py

Prueba mini para extraer corners por navegador desde SofaScore.
No toca la base. Solo debug.

Qué hace:
- pide uno o varios match_id
- abre la API de SofaScore en Chrome con undetected-chromedriver
- prueba varios endpoints
- guarda JSON crudo de lo que responda
- busca automáticamente nodos relacionados con corners
- genera un reporte

Uso:
    pip install undetected-chromedriver selenium
    python debug_corners_navegador_v1.py
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

MAIN_BROWSER_VERSION = 145
PAUSE = 1.0

ENDPOINTS = [
    ("statistics", "https://api.sofascore.com/api/v1/event/{match_id}/statistics"),
    ("statistics_overall", "https://api.sofascore.com/api/v1/event/{match_id}/statistics/overall"),
    ("details", "https://api.sofascore.com/api/v1/event/{match_id}/details"),
    ("event", "https://api.sofascore.com/api/v1/event/{match_id}"),
    ("incidents", "https://api.sofascore.com/api/v1/event/{match_id}/incidents"),
]

WORDS = {"corner", "corners", "corner kick", "corner kicks", "córner", "córners"}


def crear_driver():
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")
    user_data_dir = os.path.join(tempfile.gettempdir(), "chrome_debug_corners_v1")
    os.makedirs(user_data_dir, exist_ok=True)
    options.add_argument(f"--user-data-dir={user_data_dir}")
    return uc.Chrome(options=options, version_main=MAIN_BROWSER_VERSION)


def leer_json(driver, url: str) -> Tuple[Optional[Any], str]:
    try:
        driver.get(url)
        time.sleep(PAUSE)
        raw = driver.find_element(By.TAG_NAME, "pre").text
        return json.loads(raw), raw
    except Exception as e:
        return None, str(e)


def looks_corner(text: str) -> bool:
    t = str(text).lower()
    return any(w in t for w in WORDS)


def to_num(x: Any) -> Optional[float]:
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(",", ".")
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return float(s)
    return None


def scan(obj: Any) -> List[Dict[str, Any]]:
    hits = []
    q = deque([("root", obj)])

    while q:
        path, cur = q.popleft()

        if isinstance(cur, dict):
            text_blob = " | ".join(
                [str(k) for k in cur.keys()] +
                [str(v) for v in cur.values() if isinstance(v, str)]
            )
            if looks_corner(text_blob):
                hits.append({
                    "path": path,
                    "type": "dict",
                    "keys": list(cur.keys())[:25],
                    "preview": text_blob[:700],
                })
            for k, v in cur.items():
                q.append((f"{path}.{k}", v))

        elif isinstance(cur, list):
            for i, item in enumerate(cur):
                q.append((f"{path}[{i}]", item))

        elif isinstance(cur, str):
            if looks_corner(cur):
                hits.append({
                    "path": path,
                    "type": "str",
                    "keys": [],
                    "preview": cur[:700],
                })

    return hits


def try_extract_direct(d: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    text_blob = " | ".join([str(k) for k in d.keys()] + [str(v) for v in d.values() if isinstance(v, str)])

    pairs = [
        ("home", "away"),
        ("homeValue", "awayValue"),
        ("valueHome", "valueAway"),
        ("homeTeam", "awayTeam"),
        ("homeText", "awayText"),
    ]

    if looks_corner(text_blob):
        for hk, ak in pairs:
            if hk in d and ak in d:
                hv = to_num(d.get(hk))
                av = to_num(d.get(ak))
                if hv is not None and av is not None:
                    return int(round(hv)), int(round(av))

    for key in ["value", "values", "stat", "stats", "statistics"]:
        sub = d.get(key)
        if isinstance(sub, dict):
            for hk, ak in pairs:
                hv = to_num(sub.get(hk))
                av = to_num(sub.get(ak))
                if hv is not None and av is not None and looks_corner(text_blob):
                    return int(round(hv)), int(round(av))

    return None


def try_extract_from_obj(obj: Any) -> Optional[Tuple[int, int]]:
    q = deque([obj])
    seen = 0
    while q and seen < 1500:
        seen += 1
        cur = q.popleft()
        if isinstance(cur, dict):
            got = try_extract_direct(cur)
            if got:
                return got
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    q.append(v)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    q.append(item)
    return None


def main() -> None:
    raw_ids = input("Match IDs (separados por coma): ").strip()
    match_ids = [x.strip() for x in raw_ids.split(",") if x.strip()]
    if not match_ids or not all(re.fullmatch(r"\d+", x) for x in match_ids):
        raise SystemExit("❌ Debes ingresar uno o varios match_id numéricos separados por coma.")

    root_dir = Path("debug_corners_navegador")
    root_dir.mkdir(exist_ok=True)

    report_lines: List[str] = []
    report_lines.append("DEBUG CORNERS NAVEGADOR V1")
    report_lines.append("=" * 80)
    report_lines.append(f"match_ids={', '.join(match_ids)}")
    report_lines.append("")

    driver = crear_driver()
    try:
        for match_id in match_ids:
            report_lines.append(f"## match_id={match_id}")
            match_dir = root_dir / f"match_{match_id}"
            match_dir.mkdir(parents=True, exist_ok=True)

            for name, template in ENDPOINTS:
                url = template.format(match_id=match_id)
                print(f"[{match_id}] {name} ...")
                data, raw = leer_json(driver, url)

                report_lines.append(f"[{name}]")
                report_lines.append(f"url={url}")

                if data is None:
                    err_path = match_dir / f"{name}_error.txt"
                    err_path.write_text(raw, encoding="utf-8")
                    report_lines.append(f"error_guardado={err_path.name}")
                    report_lines.append("")
                    continue

                json_path = match_dir / f"{name}.json"
                json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

                hits = scan(data)
                extracted = try_extract_from_obj(data)

                report_lines.append(f"json_guardado={json_path.name}")
                report_lines.append(f"hits_corner={len(hits)}")
                report_lines.append(f"extracted={extracted}")

                for h in hits[:12]:
                    report_lines.append(f"- path={h['path']}")
                    report_lines.append(f"  type={h['type']}")
                    if h["keys"]:
                        report_lines.append(f"  keys={h['keys']}")
                    report_lines.append(f"  preview={h['preview']}")

                report_lines.append("")

            report_lines.append("")
    finally:
        try:
            driver.quit()
        except Exception:
            pass

    out_path = root_dir / "reporte_debug_corners_navegador.txt"
    out_path.write_text("\n".join(report_lines), encoding="utf-8")

    print("\n" + "=" * 80)
    print(f"Carpeta debug: {root_dir}")
    print(f"Reporte: {out_path}")


if __name__ == "__main__":
    main()
