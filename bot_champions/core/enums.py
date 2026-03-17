from __future__ import annotations

from enum import Enum


class Scope(str, Enum):
    MATCH = "match"
    HOME = "home"
    AWAY = "away"
    PLAYER = "player"
    UNKNOWN = "unknown"


class Period(str, Enum):
    FULL_TIME = "ft"
    FIRST_HALF = "1h"
    SECOND_HALF = "2h"
    UNKNOWN = "unknown"


class Family(str, Enum):
    GOALS = "goals"
    CORNERS = "corners"
    CARDS = "cards"
    SHOTS_ON_TARGET = "shots_on_target"
    SHOTS = "shots"
    WINNER = "winner"
    DOUBLE_CHANCE = "double_chance"
    BTTS = "btts"
    HANDICAP = "handicap"
    CORRECT_SCORE = "correct_score"
    GOALSCORER = "goalscorer"
    ASSISTS = "assists"
    CLEAN_SHEET = "clean_sheet"
    FOULS = "fouls"
    OFFSIDES = "offsides"
    COMBO = "combo"
    SPECIAL = "special"
    UNKNOWN = "unknown"


class Selection(str, Enum):
    OVER = "over"
    UNDER = "under"
    YES = "yes"
    NO = "no"
    HOME = "home"
    DRAW = "draw"
    AWAY = "away"
    HOME_DRAW = "home_draw"
    HOME_AWAY = "home_away"
    DRAW_AWAY = "draw_away"
    EXACT = "exact"
    RANGE = "range"
    OTHER = "other"
    UNKNOWN = "unknown"


class EntityType(str, Enum):
    MATCH = "match"
    TEAM = "team"
    PLAYER = "player"
    UNKNOWN = "unknown"
