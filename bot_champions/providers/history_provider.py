from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd

from bot_champions.core.config import DATA_DIR


@dataclass
class TeamHistoryProfile:
    team_name: str
    sample_size: int = 0
    goals_for_avg: float = 0.0
    goals_against_avg: float = 0.0
    xg_for_avg: float = 0.0
    xg_against_avg: float = 0.0
    corners_for_avg: float = 0.0
    corners_against_avg: float = 0.0
    cards_avg: float = 0.0
    fouls_avg: float = 0.0
    offsides_avg: float = 0.0
    shots_avg: float = 0.0
    shots_against_avg: float = 0.0
    shots_on_target_avg: float = 0.0
    shots_on_target_against_avg: float = 0.0


@dataclass
class PlayerHistoryProfile:
    player_name: str
    sample_size: int = 0
    minutes_avg: float = 0.0
    goals_avg: float = 0.0
    assists_avg: float = 0.0
    shots_total_avg: float = 0.0
    shots_on_target_avg: float = 0.0
    cards_avg: float = 0.0
    fouls_avg: float = 0.0


_MATCH_DF: pd.DataFrame | None = None
_PLAYER_DF: pd.DataFrame | None = None


def _normalize(text: Any) -> str:
    base = unicodedata.normalize("NFKD", str(text or ""))
    base = "".join(ch for ch in base if not unicodedata.combining(ch))
    base = base.lower().replace("/", " ")
    base = re.sub(r"[^a-z0-9]+", " ", base)
    return " ".join(base.split())


def _token_set(text: str) -> set[str]:
    stop = {"fc", "cf", "sc", "ac", "club", "de", "the"}
    return {token for token in _normalize(text).split() if token and token not in stop}


def _mean(values: list[float]) -> float:
    clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
    return round(sum(clean) / len(clean), 3) if clean else 0.0


def _find_existing_file(*paths: Path) -> Path | None:
    for path in paths:
        if path.is_file():
            return path
    return None


def _load_match_df() -> pd.DataFrame:
    global _MATCH_DF
    if _MATCH_DF is not None:
        return _MATCH_DF

    path = _find_existing_file(
        DATA_DIR / "stats_partidos.csv",
        Path("data") / "stats_partidos.csv",
    )
    if path is None:
        _MATCH_DF = pd.DataFrame()
        return _MATCH_DF

    usecols = [
        "liga",
        "local",
        "visitante",
        "goles_home",
        "goles_away",
        "corners_home",
        "corners_away",
        "disparos_home",
        "disparos_away",
        "al_arco_home",
        "al_arco_away",
        "amarillas_home",
        "amarillas_away",
        "rojas_home",
        "rojas_away",
        "faltas_home",
        "faltas_away",
        "fueras_home",
        "fueras_away",
        "xg_home",
        "xg_away",
        "fecha",
        "fecha_iso",
    ]
    df = pd.read_csv(path, usecols=usecols, low_memory=False)
    df["local_norm"] = df["local"].map(_normalize)
    df["visitante_norm"] = df["visitante"].map(_normalize)
    if "fecha_iso" in df.columns:
        dt = pd.to_datetime(df["fecha_iso"], errors="coerce")
    else:
        dt = pd.to_datetime(df["fecha"], unit="s", errors="coerce")
    df["sort_dt"] = dt.fillna(pd.Timestamp("1970-01-01"))
    _MATCH_DF = df
    return _MATCH_DF


def _load_player_df() -> pd.DataFrame:
    global _PLAYER_DF
    if _PLAYER_DF is not None:
        return _PLAYER_DF

    frames: list[pd.DataFrame] = []
    for path in (
        DATA_DIR / "stats_jugadores_total.csv",
        DATA_DIR / "stats_jugadores_nuevo.csv",
        Path("data") / "stats_jugadores_total.csv",
        Path("data") / "stats_jugadores_nuevo.csv",
    ):
        if not path.is_file():
            continue
        try:
            df = pd.read_csv(path, low_memory=False, on_bad_lines="skip")
        except TypeError:
            df = pd.read_csv(path, low_memory=False)
        frames.append(df)

    if not frames:
        _PLAYER_DF = pd.DataFrame()
        return _PLAYER_DF

    df = pd.concat(frames, ignore_index=True, sort=False)
    df["jugador_norm"] = df.get("jugador", pd.Series(dtype=str)).map(_normalize)
    if "equipo" in df.columns:
        df["equipo_norm"] = df["equipo"].map(_normalize)
    else:
        df["equipo_norm"] = ""
    _PLAYER_DF = df
    return _PLAYER_DF


def _team_mask(df: pd.DataFrame, team_name: str) -> pd.Series:
    target = _normalize(team_name)
    tokens = _token_set(team_name)
    if not target:
        return pd.Series(False, index=df.index)

    exact = (df["local_norm"] == target) | (df["visitante_norm"] == target)
    if exact.any():
        return exact

    def contains_tokens(series: pd.Series) -> pd.Series:
        mask = pd.Series(True, index=series.index)
        for token in tokens:
            mask = mask & series.str.contains(rf"\b{re.escape(token)}\b", na=False)
        return mask

    fallback = contains_tokens(df["local_norm"]) | contains_tokens(df["visitante_norm"])
    if fallback.any():
        return fallback

    def _token_soft_match(candidate: str) -> bool:
        cand_tokens = set(candidate.split())
        if not cand_tokens or not tokens:
            return False
        matched = 0
        for token in tokens:
            for cand in cand_tokens:
                if token == cand or token.startswith(cand[:4]) or cand.startswith(token[:4]):
                    matched += 1
                    break
        return matched >= max(1, len(tokens) - 1)

    soft = df["local_norm"].map(_token_soft_match) | df["visitante_norm"].map(_token_soft_match)
    return soft


def get_team_history_profile(team_name: str, limit: int = 20) -> TeamHistoryProfile:
    df = _load_match_df()
    if df.empty:
        return TeamHistoryProfile(team_name=team_name)

    mask = _team_mask(df, team_name)
    if not mask.any():
        return TeamHistoryProfile(team_name=team_name)

    sample = df[mask].sort_values("sort_dt", ascending=False).head(limit)
    records: list[dict[str, float]] = []
    team_norm = _normalize(team_name)
    for _, row in sample.iterrows():
        as_home = row.get("local_norm") == team_norm
        records.append(
            {
                "goals_for": float(row.get("goles_home") if as_home else row.get("goles_away") or 0),
                "goals_against": float(row.get("goles_away") if as_home else row.get("goles_home") or 0),
                "xg_for": float(row.get("xg_home") if as_home else row.get("xg_away") or 0),
                "xg_against": float(row.get("xg_away") if as_home else row.get("xg_home") or 0),
                "corners_for": float(row.get("corners_home") if as_home else row.get("corners_away") or 0),
                "corners_against": float(row.get("corners_away") if as_home else row.get("corners_home") or 0),
                "shots_for": float(row.get("disparos_home") if as_home else row.get("disparos_away") or 0),
                "shots_against": float(row.get("disparos_away") if as_home else row.get("disparos_home") or 0),
                "shots_on_for": float(row.get("al_arco_home") if as_home else row.get("al_arco_away") or 0),
                "shots_on_against": float(row.get("al_arco_away") if as_home else row.get("al_arco_home") or 0),
                "cards": float((row.get("amarillas_home") if as_home else row.get("amarillas_away") or 0))
                + float((row.get("rojas_home") if as_home else row.get("rojas_away") or 0)),
                "fouls": float(row.get("faltas_home") if as_home else row.get("faltas_away") or 0),
                "offsides": float(row.get("fueras_home") if as_home else row.get("fueras_away") or 0),
            }
        )

    return TeamHistoryProfile(
        team_name=team_name,
        sample_size=len(records),
        goals_for_avg=_mean([row["goals_for"] for row in records]),
        goals_against_avg=_mean([row["goals_against"] for row in records]),
        xg_for_avg=_mean([row["xg_for"] for row in records]),
        xg_against_avg=_mean([row["xg_against"] for row in records]),
        corners_for_avg=_mean([row["corners_for"] for row in records]),
        corners_against_avg=_mean([row["corners_against"] for row in records]),
        cards_avg=_mean([row["cards"] for row in records]),
        fouls_avg=_mean([row["fouls"] for row in records]),
        offsides_avg=_mean([row["offsides"] for row in records]),
        shots_avg=_mean([row["shots_for"] for row in records]),
        shots_against_avg=_mean([row["shots_against"] for row in records]),
        shots_on_target_avg=_mean([row["shots_on_for"] for row in records]),
        shots_on_target_against_avg=_mean([row["shots_on_against"] for row in records]),
    )


def build_player_profiles(players_raw: list[dict[str, Any]]) -> dict[str, PlayerHistoryProfile]:
    profiles: dict[str, PlayerHistoryProfile] = {}
    for item in players_raw or []:
        player = item.get("player", {}) or {}
        stats_list = item.get("statistics", []) or []
        if not stats_list:
            continue
        stats = stats_list[0] or {}
        games = stats.get("games", {}) or {}
        appearances = int(games.get("appearences") or 0)
        if appearances < 1:
            continue
        name = " ".join(str(player.get("name", "")).split())
        if not name:
            continue
        cards = (stats.get("cards", {}) or {})
        goals = (stats.get("goals", {}) or {})
        shots = (stats.get("shots", {}) or {})
        fouls = (stats.get("fouls", {}) or {})
        profiles[_normalize(name)] = PlayerHistoryProfile(
            player_name=name,
            sample_size=appearances,
            minutes_avg=round(float(games.get("minutes") or 0) / appearances, 3) if appearances else 0.0,
            goals_avg=round(float(goals.get("total") or 0) / appearances, 3),
            assists_avg=round(float(goals.get("assists") or 0) / appearances, 3),
            shots_total_avg=round(float(shots.get("total") or 0) / appearances, 3),
            shots_on_target_avg=round(float(shots.get("on") or 0) / appearances, 3),
            cards_avg=round((float(cards.get("yellow") or 0) + float(cards.get("red") or 0)) / appearances, 3),
            fouls_avg=round(float(fouls.get("committed") or 0) / appearances, 3),
        )
    return profiles


def get_local_player_profile(player_name: str, limit: int = 20) -> PlayerHistoryProfile:
    df = _load_player_df()
    if df.empty:
        return PlayerHistoryProfile(player_name=player_name)

    target = _normalize(player_name)
    mask = df["jugador_norm"] == target
    if not mask.any():
        tokens = _token_set(player_name)
        mask = pd.Series(True, index=df.index)
        for token in tokens:
            mask = mask & df["jugador_norm"].str.contains(rf"\b{re.escape(token)}\b", na=False)
        if not mask.any():
            last = player_name.split()[-1] if player_name.split() else ""
            if last:
                mask = df["jugador_norm"].str.contains(rf"\b{re.escape(_normalize(last))}\b", na=False)
    if not mask.any():
        return PlayerHistoryProfile(player_name=player_name)

    sample = df[mask].head(limit)
    shots_total = pd.to_numeric(sample.get("totalShots"), errors="coerce").fillna(0)
    shots_on = pd.to_numeric(sample.get("shotsOnTarget"), errors="coerce").fillna(0)
    assists = pd.to_numeric(sample.get("goalAssist"), errors="coerce").fillna(0)
    fouls = pd.to_numeric(sample.get("fouls"), errors="coerce").fillna(0)
    minutes = pd.to_numeric(sample.get("minutesPlayed"), errors="coerce").fillna(0)
    yellow = pd.to_numeric(sample.get("yellowCard"), errors="coerce").fillna(0)
    if not yellow.any():
        yellow = pd.to_numeric(sample.get("tarjetas_amarillas"), errors="coerce").fillna(0)
    red = pd.to_numeric(sample.get("redCard"), errors="coerce").fillna(0)
    if not red.any():
        red = pd.to_numeric(sample.get("tarjetas_rojas"), errors="coerce").fillna(0)

    return PlayerHistoryProfile(
        player_name=player_name,
        sample_size=len(sample),
        minutes_avg=_mean(minutes.tolist()),
        assists_avg=_mean(assists.tolist()),
        shots_total_avg=_mean(shots_total.tolist()),
        shots_on_target_avg=_mean(shots_on.tolist()),
        cards_avg=_mean((yellow + red).tolist()),
        fouls_avg=_mean(fouls.tolist()),
    )
