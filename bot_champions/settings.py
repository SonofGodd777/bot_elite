from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")

BOT_NAME = "BOT CHAMPIONS LAB"
CHAMPIONS_LEAGUE_ID = 2

# Idealmente usa un token distinto para no tocar el bot normal.
TELEGRAM_TOKEN_CHAMPIONS = (
    os.getenv("TELEGRAM_TOKEN_CHAMPIONS")
    or os.getenv("TELEGRAM_TOKEN", "")
)

DEFAULT_MODE = os.getenv("CHAMPIONS_ANALYSIS_MODE", "grinding")
SCRIPTS_DIR = ROOT_DIR / "scripts"
