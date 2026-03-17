from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import sys
from time import perf_counter
from typing import Any
import re
import unicodedata

from bot_champions.core.config import HISTORY_MATCH_LIMIT, SCRIPTS_DIR
from bot_champions.core.enums import Period, Scope, Selection
from bot_champions.core.models import CandidateBoard, CandidateBoardEntry, CandidateSupport, MatchLabBundle
from bot_champions.providers.api_football_provider import get_team_players
from bot_champions.providers.history_provider import (
    PlayerHistoryProfile,
    TeamHistoryProfile,
    build_player_profiles,
    get_local_player_profile,
    get_team_history_profile,
)
from bot_champions.utils.trace import trace_elapsed


if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from poisson_engine import (  # type: ignore  # noqa: E402
    calcular_goles_esperados,
    cuota_a_probabilidad,
    poisson_over,
    poisson_under,
    probabilidades_goles,
)


def _as_float(value: Any) -> float | None:
    try:
        if value in (None, "", "?"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _norm(text: Any) -> str:
    base = unicodedata.normalize("NFKD", str(text or ""))
    base = "".join(ch for ch in base if not unicodedata.combining(ch))
    base = base.lower().replace("/", " ")
    base = re.sub(r"[^a-z0-9]+", " ", base)
    return " ".join(base.split())


def _blend(*values: Any) -> float:
    nums = [float(v) for v in values if _as_float(v) is not None and float(v) > 0]
    if not nums:
        return 0.0
    return round(sum(nums) / len(nums), 3)


def _sample_from_avg(avg: dict[str, Any]) -> int:
    value = _as_float(avg.get("partidos") if isinstance(avg, dict) else None)
    return int(value or 0)


def _edge(probability: float | None, odds: float) -> tuple[float | None, float | None]:
    implied = cuota_a_probabilidad(float(odds)) if odds > 0 else None
    if probability is None or implied is None:
        return implied, None
    return implied, round(float(probability) - float(implied), 2)


def _line_value(entry: CandidateBoardEntry) -> float | None:
    return _as_float(entry.line_guess)


def _support(
    source: str,
    sample_size: int,
    expected_value: float | None,
    model_probability: float | None,
    odds: float,
    summary: str,
) -> CandidateSupport:
    implied, edge = _edge(model_probability, odds)
    return CandidateSupport(
        source=source,
        sample_size=sample_size,
        expected_value=round(expected_value, 3) if expected_value is not None else None,
        model_probability=round(model_probability, 2) if model_probability is not None else None,
        implied_probability=implied,
        edge=edge,
        summary=summary,
    )


def _bucket_reliability(entry: CandidateBoardEntry) -> float:
    bucket = entry.market_bucket
    if bucket in {"goals_match_total", "goals_team_total", "goals_btts", "result_1x2", "result_double_chance"}:
        return 0.68
    if bucket in {"corners_match_total", "corners_team_total"}:
        return 0.45
    if bucket in {"cards_match_total", "cards_team_total", "cards_player"}:
        return 0.52
    if bucket in {"player_shots_total", "player_shots_on_target"}:
        return 0.48
    if bucket in {"player_to_score", "player_assist"}:
        return 0.42
    if bucket in {"shots_total", "team_shots_total", "shots_on_target_total", "team_shots_on_target_total", "goalkeeper_saves"}:
        return 0.24
    if bucket in {"fouls_total", "team_fouls_total"}:
        return 0.36
    return 0.30


def _sample_target(entry: CandidateBoardEntry) -> int:
    bucket = entry.market_bucket
    if bucket in {"shots_total", "team_shots_total", "shots_on_target_total", "team_shots_on_target_total", "goalkeeper_saves"}:
        return 12
    if bucket in {"corners_match_total", "corners_team_total", "cards_match_total", "cards_team_total", "goals_match_total", "goals_team_total", "goals_btts"}:
        return 10
    if bucket in {"player_shots_total", "player_shots_on_target", "player_to_score", "player_assist", "cards_player", "fouls_total"}:
        return 16
    return 12


def _calibrate_support(entry: CandidateBoardEntry, support: CandidateSupport | None) -> CandidateSupport | None:
    if support is None or support.model_probability is None or support.implied_probability is None:
        return support
    sample_target = _sample_target(entry)
    sample_factor = min(max(support.sample_size, 0) / max(sample_target, 1), 1.0)
    reliability = _bucket_reliability(entry)
    blend = max(0.08, min(reliability * max(sample_factor, 0.35), 0.95))
    calibrated = support.implied_probability + (support.model_probability - support.implied_probability) * blend
    support.model_probability = round(calibrated, 2)
    support.edge = round(support.model_probability - support.implied_probability, 2)
    support.summary = f"{support.summary} | calib={blend:.2f}".strip(" |")
    return support


def _period_factor(period: Period) -> float:
    if period == Period.FIRST_HALF:
        return 0.46
    if period == Period.SECOND_HALF:
        return 0.54
    return 1.0


def _period_expected(entry: CandidateBoardEntry, lam: float) -> float:
    return round(max(lam, 0.0) * _period_factor(entry.period), 3)


def _prob_from_lambda(entry: CandidateBoardEntry, lam: float) -> tuple[float | None, str]:
    line = _line_value(entry)
    model_lam = _period_expected(entry, lam)
    if model_lam <= 0 or line is None:
        return None, ""
    if entry.selection == Selection.OVER:
        return round(poisson_over(model_lam, line) * 100, 2), f"lambda={model_lam:.2f}"
    if entry.selection == Selection.UNDER:
        return round(poisson_under(model_lam, line) * 100, 2), f"lambda={model_lam:.2f}"
    return None, ""


def _prob_from_lambda_cached(
    entry: CandidateBoardEntry,
    lam: float,
    cache: dict[tuple[str, str, float, float], tuple[float | None, str]],
) -> tuple[float | None, str]:
    line = _line_value(entry)
    if line is None:
        return None, ""
    key = (
        entry.selection.value,
        entry.period.value,
        round(float(lam), 4),
        round(float(line), 4),
    )
    if key not in cache:
        cache[key] = _prob_from_lambda(entry, lam)
    return cache[key]


def _build_goal_model(home: TeamHistoryProfile, away: TeamHistoryProfile, league_name: str) -> dict[str, float]:
    home_xg, away_xg = calcular_goles_esperados(
        home.goals_for_avg or 1.1,
        home.goals_against_avg or 1.1,
        away.goals_for_avg or 1.1,
        away.goals_against_avg or 1.1,
        xg_home_real=home.xg_for_avg,
        xg_away_real=away.xg_for_avg,
        es_elite="champions" in str(league_name).lower(),
    )
    probs = probabilidades_goles(home_xg, away_xg)
    probs["home_team_xg"] = home_xg
    probs["away_team_xg"] = away_xg
    return probs


def _team_side_profile(
    entry: CandidateBoardEntry,
    home_profile: TeamHistoryProfile,
    away_profile: TeamHistoryProfile,
) -> tuple[str, TeamHistoryProfile, TeamHistoryProfile]:
    if entry.scope == Scope.AWAY:
        return "away", away_profile, home_profile
    return "home", home_profile, away_profile


def _player_profile(entry: CandidateBoardEntry, player_profiles: dict[str, PlayerHistoryProfile]) -> PlayerHistoryProfile:
    profile = player_profiles.get(_norm(entry.entity_name))
    if profile:
        return profile
    return get_local_player_profile(entry.entity_name, limit=20)


def _build_support_context(
    bundle: MatchLabBundle,
    home_profile: TeamHistoryProfile,
    away_profile: TeamHistoryProfile,
    avg_home: dict[str, Any],
    avg_away: dict[str, Any],
) -> dict[str, Any]:
    home_avg_sample = _sample_from_avg(avg_home)
    away_avg_sample = _sample_from_avg(avg_away)
    return {
        "goal_model": _build_goal_model(home_profile, away_profile, bundle.league_name),
        "home_avg_sample": home_avg_sample,
        "away_avg_sample": away_avg_sample,
        "match_sample": min(max(home_profile.sample_size, home_avg_sample), max(away_profile.sample_size, away_avg_sample)),
        "home_corners_for": _blend(home_profile.corners_for_avg, avg_home.get("corners_favor_avg")),
        "away_corners_for": _blend(away_profile.corners_for_avg, avg_away.get("corners_favor_avg")),
        "home_corners_against": _blend(home_profile.corners_against_avg, avg_home.get("corners_contra_avg")),
        "away_corners_against": _blend(away_profile.corners_against_avg, avg_away.get("corners_contra_avg")),
        "home_cards": _blend(home_profile.cards_avg, avg_home.get("tarjetas_avg")),
        "away_cards": _blend(away_profile.cards_avg, avg_away.get("tarjetas_avg")),
        "home_shots": _blend(home_profile.shots_avg, avg_home.get("disparos_avg")),
        "away_shots": _blend(away_profile.shots_avg, avg_away.get("disparos_avg")),
        "home_sot": _blend(home_profile.shots_on_target_avg, avg_home.get("disparos_arco_avg")),
        "away_sot": _blend(away_profile.shots_on_target_avg, avg_away.get("disparos_arco_avg")),
    }


def _candidate_support(
    entry: CandidateBoardEntry,
    bundle: MatchLabBundle,
    home_profile: TeamHistoryProfile,
    away_profile: TeamHistoryProfile,
    player_profiles: dict[str, PlayerHistoryProfile],
    avg_home: dict[str, Any],
    avg_away: dict[str, Any],
    support_context: dict[str, Any],
    prob_cache: dict[tuple[str, str, float, float], tuple[float | None, str]],
    player_cache: dict[str, PlayerHistoryProfile],
) -> CandidateSupport | None:
    goal_model = support_context["goal_model"]
    line = _line_value(entry)
    home_avg_sample = support_context["home_avg_sample"]
    away_avg_sample = support_context["away_avg_sample"]
    match_sample = support_context["match_sample"]

    if entry.market_bucket in {"goals_match_total", "goals_asian_total"} and line is not None:
        probability, desc = _prob_from_lambda_cached(entry, goal_model.get("total_xg", 0), prob_cache)
        return _support(
            source="team_goals_model",
            sample_size=match_sample,
            expected_value=_period_expected(entry, goal_model.get("total_xg", 0)),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | xG total blend={goal_model.get('total_xg', 0):.2f}",
        )

    if entry.market_bucket == "goals_team_total" and line is not None:
        side, team_profile, opp_profile = _team_side_profile(entry, home_profile, away_profile)
        team_lam = goal_model.get("home_team_xg" if side == "home" else "away_team_xg", 0)
        probability, desc = _prob_from_lambda_cached(entry, team_lam, prob_cache)
        return _support(
            source="team_total_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_lam),
            model_probability=probability,
            odds=entry.odds,
            summary=(
                f"{desc} | {entry.entity_name} GF={team_profile.goals_for_avg:.2f} "
                f"GA rival={opp_profile.goals_against_avg:.2f}"
            ),
        )

    if entry.market_bucket == "goals_btts":
        probability = goal_model.get("btts_yes" if entry.selection == Selection.YES else "btts_no")
        return _support(
            source="btts_model",
            sample_size=match_sample,
            expected_value=goal_model.get("total_xg"),
            model_probability=probability,
            odds=entry.odds,
            summary=f"xG home={goal_model.get('home_xg', 0):.2f} | xG away={goal_model.get('away_xg', 0):.2f}",
        )

    if entry.market_bucket in {"result_1x2", "result_double_chance"}:
        key_map = {
            Selection.HOME: "home_win",
            Selection.DRAW: "draw",
            Selection.AWAY: "away_win",
            Selection.HOME_DRAW: "home_draw",
            Selection.HOME_AWAY: "home_away",
            Selection.DRAW_AWAY: "away_draw",
        }
        probability = goal_model.get(key_map.get(entry.selection, ""))
        return _support(
            source="match_result_model",
            sample_size=match_sample,
            expected_value=goal_model.get("total_xg"),
            model_probability=probability,
            odds=entry.odds,
            summary=f"xG {bundle.home_name}={goal_model.get('home_xg', 0):.2f} | {bundle.away_name}={goal_model.get('away_xg', 0):.2f}",
        )

    if entry.market_bucket == "corners_match_total" and line is not None:
        total_expected = (
            (support_context["home_corners_for"] + support_context["away_corners_against"]) / 2.0
            + (support_context["away_corners_for"] + support_context["home_corners_against"]) / 2.0
        )
        probability, desc = _prob_from_lambda_cached(entry, total_expected, prob_cache)
        return _support(
            source="corners_match_model",
            sample_size=match_sample,
            expected_value=_period_expected(entry, total_expected),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | corners blend {bundle.home_name}={support_context['home_corners_for']:.2f} {bundle.away_name}={support_context['away_corners_for']:.2f}",
        )

    if entry.market_bucket == "corners_team_total" and line is not None:
        _, team_profile, opp_profile = _team_side_profile(entry, home_profile, away_profile)
        if entry.scope == Scope.HOME:
            team_expected = (
                support_context["home_corners_for"]
                + support_context["away_corners_against"]
            ) / 2.0
        else:
            team_expected = (
                support_context["away_corners_for"]
                + support_context["home_corners_against"]
            ) / 2.0
        probability, desc = _prob_from_lambda_cached(entry, team_expected, prob_cache)
        return _support(
            source="corners_team_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_expected),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | corners favor={team_profile.corners_for_avg:.2f} concede_rival={opp_profile.corners_against_avg:.2f}",
        )

    if entry.market_bucket == "cards_match_total" and line is not None:
        total_cards = support_context["home_cards"] + support_context["away_cards"]
        probability, desc = _prob_from_lambda_cached(entry, total_cards, prob_cache)
        return _support(
            source="cards_match_model",
            sample_size=match_sample,
            expected_value=_period_expected(entry, total_cards),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | cards {bundle.home_name}={support_context['home_cards']:.2f} {bundle.away_name}={support_context['away_cards']:.2f}",
        )

    if entry.market_bucket == "cards_team_total" and line is not None:
        _, team_profile, _ = _team_side_profile(entry, home_profile, away_profile)
        team_cards = _blend(
            team_profile.cards_avg,
            avg_home.get("tarjetas_avg") if entry.scope == Scope.HOME else avg_away.get("tarjetas_avg"),
        )
        probability, desc = _prob_from_lambda_cached(entry, team_cards, prob_cache)
        return _support(
            source="cards_team_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_cards),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | tarjetas={team_cards:.2f} faltas={team_profile.fouls_avg:.2f}",
        )

    if entry.market_bucket in {"shots_total", "team_shots_total"} and line is not None:
        if entry.market_bucket == "shots_total" and entry.scope == Scope.MATCH:
            total_shots = support_context["home_shots"] + support_context["away_shots"]
            probability, desc = _prob_from_lambda_cached(entry, total_shots, prob_cache)
            return _support(
                source="shots_match_model",
                sample_size=match_sample,
                expected_value=_period_expected(entry, total_shots),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | tiros {bundle.home_name}={support_context['home_shots']:.2f} {bundle.away_name}={support_context['away_shots']:.2f}",
            )
        _, team_profile, _ = _team_side_profile(entry, home_profile, away_profile)
        team_shots = _blend(
            team_profile.shots_avg,
            avg_home.get("disparos_avg") if entry.scope == Scope.HOME else avg_away.get("disparos_avg"),
        )
        probability, desc = _prob_from_lambda_cached(entry, team_shots, prob_cache)
        return _support(
            source="shots_team_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_shots),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | tiros={team_shots:.2f}",
        )

    if entry.market_bucket in {"shots_on_target_total", "team_shots_on_target_total"} and line is not None:
        if entry.market_bucket == "shots_on_target_total" and entry.scope == Scope.MATCH:
            total_sot = support_context["home_sot"] + support_context["away_sot"]
            probability, desc = _prob_from_lambda_cached(entry, total_sot, prob_cache)
            return _support(
                source="shots_on_target_match_model",
                sample_size=match_sample,
                expected_value=_period_expected(entry, total_sot),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | a puerta {bundle.home_name}={support_context['home_sot']:.2f} {bundle.away_name}={support_context['away_sot']:.2f}",
            )
        _, team_profile, _ = _team_side_profile(entry, home_profile, away_profile)
        team_sot = _blend(
            team_profile.shots_on_target_avg,
            avg_home.get("disparos_arco_avg") if entry.scope == Scope.HOME else avg_away.get("disparos_arco_avg"),
        )
        probability, desc = _prob_from_lambda_cached(entry, team_sot, prob_cache)
        return _support(
            source="shots_on_target_team_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_sot),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | a puerta={team_sot:.2f}",
        )

    if entry.market_bucket == "goalkeeper_saves" and line is not None and entry.scope in {Scope.HOME, Scope.AWAY}:
        _, team_profile, opp_profile = _team_side_profile(entry, home_profile, away_profile)
        save_expected = max(
            _blend(opp_profile.shots_on_target_avg, avg_away.get("disparos_arco_avg") if entry.scope == Scope.HOME else avg_home.get("disparos_arco_avg"))
            - team_profile.goals_against_avg,
            0.25,
        )
        probability, desc = _prob_from_lambda_cached(entry, save_expected, prob_cache)
        return _support(
            source="goalkeeper_saves_model",
            sample_size=match_sample,
            expected_value=_period_expected(entry, save_expected),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | tiros a puerta rival={opp_profile.shots_on_target_avg:.2f} GC={team_profile.goals_against_avg:.2f}",
        )

    if entry.market_bucket in {"fouls_total", "team_fouls_total"} and line is not None:
        if entry.scope == Scope.PLAYER:
            profile = player_cache.get(entry.entity_name)
            if profile is None:
                profile = _player_profile(entry, player_profiles)
                player_cache[entry.entity_name] = profile
            if profile.sample_size <= 0:
                return None
            probability, desc = _prob_from_lambda_cached(entry, profile.fouls_avg, prob_cache)
            return _support(
                source="player_fouls_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, profile.fouls_avg),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | {profile.player_name} faltas/p={profile.fouls_avg:.2f}",
            )
        if entry.market_bucket == "fouls_total" and entry.scope == Scope.MATCH:
            total_fouls = home_profile.fouls_avg + away_profile.fouls_avg
            probability, desc = _prob_from_lambda_cached(entry, total_fouls, prob_cache)
            return _support(
                source="fouls_match_model",
                sample_size=match_sample,
                expected_value=_period_expected(entry, total_fouls),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | faltas {bundle.home_name}={home_profile.fouls_avg:.2f} {bundle.away_name}={away_profile.fouls_avg:.2f}",
            )
        _, team_profile, _ = _team_side_profile(entry, home_profile, away_profile)
        probability, desc = _prob_from_lambda_cached(entry, team_profile.fouls_avg, prob_cache)
        return _support(
            source="fouls_team_model",
            sample_size=max(team_profile.sample_size, home_avg_sample if entry.scope == Scope.HOME else away_avg_sample),
            expected_value=_period_expected(entry, team_profile.fouls_avg),
            model_probability=probability,
            odds=entry.odds,
            summary=f"{desc} | faltas={team_profile.fouls_avg:.2f}",
        )

    if entry.market_bucket in {"player_shots_total", "player_shots_on_target", "player_assist", "player_to_score", "cards_player"}:
        profile = player_cache.get(entry.entity_name)
        if profile is None:
            profile = _player_profile(entry, player_profiles)
            player_cache[entry.entity_name] = profile
        if profile.sample_size <= 0:
            return None
        if entry.market_bucket == "player_shots_total":
            lam = profile.shots_total_avg
            probability, desc = _prob_from_lambda_cached(entry, lam, prob_cache)
            return _support(
                source="player_shots_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, lam),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | {profile.player_name} tiros/p={profile.shots_total_avg:.2f} en {profile.sample_size} PJ",
            )
        if entry.market_bucket == "player_shots_on_target":
            lam = profile.shots_on_target_avg
            probability, desc = _prob_from_lambda_cached(entry, lam, prob_cache)
            return _support(
                source="player_shots_on_target_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, lam),
                model_probability=probability,
                odds=entry.odds,
                summary=f"{desc} | {profile.player_name} al arco/p={profile.shots_on_target_avg:.2f} en {profile.sample_size} PJ",
            )
        if entry.market_bucket == "player_assist":
            prob_yes = round(poisson_over(profile.assists_avg, 0.5) * 100, 2)
            probability = 100.0 - prob_yes if entry.selection == Selection.NO else prob_yes
            return _support(
                source="player_assist_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, profile.assists_avg),
                model_probability=probability,
                odds=entry.odds,
                summary=f"lambda={profile.assists_avg:.2f} | {profile.player_name} asist/p={profile.assists_avg:.2f}",
            )
        if entry.market_bucket == "player_to_score":
            prob_yes = round(poisson_over(profile.goals_avg, 0.5) * 100, 2)
            probability = 100.0 - prob_yes if entry.selection == Selection.NO else prob_yes
            return _support(
                source="player_goals_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, profile.goals_avg),
                model_probability=probability,
                odds=entry.odds,
                summary=f"lambda={profile.goals_avg:.2f} | {profile.player_name} goles/p={profile.goals_avg:.2f}",
            )
        if entry.market_bucket == "cards_player":
            prob_yes = round(poisson_over(profile.cards_avg, 0.5) * 100, 2)
            probability = 100.0 - prob_yes if entry.selection == Selection.NO else prob_yes
            return _support(
                source="player_cards_model",
                sample_size=profile.sample_size,
                expected_value=_period_expected(entry, profile.cards_avg),
                model_probability=probability,
                odds=entry.odds,
                summary=f"lambda={profile.cards_avg:.2f} | {profile.player_name} tarjetas/p={profile.cards_avg:.2f}",
            )

    return None


def _player_profiles_for_match(detail: dict[str, Any]) -> dict[str, PlayerHistoryProfile]:
    season_id = int(detail.get("season_id") or 0)
    league_id = int(detail.get("league_id") or 0)
    if not season_id or not league_id:
        return {}

    team_ids = [int(detail.get(team_key) or 0) for team_key in ("home_id", "away_id")]
    team_ids = [team_id for team_id in team_ids if team_id]
    if not team_ids:
        return {}

    profiles: dict[str, PlayerHistoryProfile] = {}
    with ThreadPoolExecutor(max_workers=min(2, len(team_ids))) as executor:
        futures = [executor.submit(get_team_players, team_id, season_id, league_id) for team_id in team_ids]
        for future in futures:
            for key, profile in build_player_profiles(future.result() or []).items():
                profiles[key] = profile
    return profiles


def _sort_score(entry: CandidateBoardEntry) -> float:
    if entry.support is None:
        return -1000.0
    edge = entry.support.edge if entry.support.edge is not None else -25.0
    bucket_weight = _bucket_reliability(entry)
    sample_bonus = min(entry.support.sample_size, 20) * 0.08
    return round((edge * bucket_weight) + sample_bonus, 3)


def enrich_candidate_board_with_history(
    bundle: MatchLabBundle,
    detail: dict[str, Any],
    avg_home: dict[str, Any],
    avg_away: dict[str, Any],
) -> CandidateBoard | None:
    board = bundle.candidate_board
    if board is None or not board.unique_candidates:
        return board

    started = perf_counter()
    with ThreadPoolExecutor(max_workers=3) as executor:
        home_future = executor.submit(get_team_history_profile, bundle.home_name, HISTORY_MATCH_LIMIT)
        away_future = executor.submit(get_team_history_profile, bundle.away_name, HISTORY_MATCH_LIMIT)
        player_future = executor.submit(_player_profiles_for_match, detail)
        home_profile = home_future.result()
        away_profile = away_future.result()
        player_profiles = player_future.result()
    trace_elapsed(
        "History sources",
        started,
        f"home_sample={home_profile.sample_size} | away_sample={away_profile.sample_size} | players={len(player_profiles)}",
    )

    started = perf_counter()
    support_context = _build_support_context(
        bundle=bundle,
        home_profile=home_profile,
        away_profile=away_profile,
        avg_home=avg_home,
        avg_away=avg_away,
    )
    prob_cache: dict[tuple[str, str, float, float], tuple[float | None, str]] = {}
    player_cache: dict[str, PlayerHistoryProfile] = {}
    for entry in board.unique_candidates:
        entry.support = _calibrate_support(entry, _candidate_support(
            entry=entry,
            bundle=bundle,
            home_profile=home_profile,
            away_profile=away_profile,
            player_profiles=player_profiles,
            avg_home=avg_home,
            avg_away=avg_away,
            support_context=support_context,
            prob_cache=prob_cache,
            player_cache=player_cache,
        ))
        entry.sort_score = _sort_score(entry)
    trace_elapsed(
        "History supports",
        started,
        f"candidates={len(board.unique_candidates)} | prob_cache={len(prob_cache)} | player_cache={len(player_cache)}",
    )

    board.unique_candidates.sort(
        key=lambda item: (
            -item.sort_score,
            item.market_bucket,
            item.display.lower(),
        )
    )
    return board
