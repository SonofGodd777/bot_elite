from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")

BOT_NAME = "BOT CHAMPIONS LAB"
CHAMPIONS_LEAGUE_ID = 2
DATA_DIR = ROOT_DIR / "data"
TELEGRAM_TOKEN_CHAMPIONS = os.getenv("TELEGRAM_TOKEN_CHAMPIONS") or os.getenv("TELEGRAM_TOKEN", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL_CHAMPIONS = os.getenv("ANTHROPIC_MODEL_CHAMPIONS", "claude-sonnet-4-6")
ANTHROPIC_MODEL_CHAMPIONS_FALLBACK = os.getenv("ANTHROPIC_MODEL_CHAMPIONS_FALLBACK", "claude-sonnet-4-20250514")
ANTHROPIC_MODEL_CHUNK = os.getenv("ANTHROPIC_MODEL_CHUNK", "claude-haiku-4-5-20251001")
ANTHROPIC_MODEL_CHUNK_FALLBACK = os.getenv("ANTHROPIC_MODEL_CHUNK_FALLBACK", ANTHROPIC_MODEL_CHAMPIONS)
try:
    JUDGE_MIN_ODDS = float(os.getenv("JUDGE_MIN_ODDS", "1.50"))
except ValueError:
    JUDGE_MIN_ODDS = 1.50
try:
    JUDGE_MAX_LLM_CANDIDATES = int(os.getenv("JUDGE_MAX_LLM_CANDIDATES", "160"))
except ValueError:
    JUDGE_MAX_LLM_CANDIDATES = 160
try:
    JUDGE_PREFILTER_MAX_PER_FAMILY = int(os.getenv("JUDGE_PREFILTER_MAX_PER_FAMILY", "14"))
except ValueError:
    JUDGE_PREFILTER_MAX_PER_FAMILY = 14
try:
    JUDGE_PREFILTER_MAX_PER_ENTITY = int(os.getenv("JUDGE_PREFILTER_MAX_PER_ENTITY", "8"))
except ValueError:
    JUDGE_PREFILTER_MAX_PER_ENTITY = 8
PROMPT_CACHE_ENABLED = str(os.getenv("PROMPT_CACHE_ENABLED", "1")).strip().lower() not in {"0", "false", "no", "off"}
try:
    HISTORY_MATCH_LIMIT = int(os.getenv("HISTORY_MATCH_LIMIT", "20"))
except ValueError:
    HISTORY_MATCH_LIMIT = 20
CHAMPIONS_TRACE = str(os.getenv("CHAMPIONS_TRACE", "1")).strip().lower() not in {"0", "false", "no", "off"}
SCRIPTS_DIR = ROOT_DIR / "scripts"
