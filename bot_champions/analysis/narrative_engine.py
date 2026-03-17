from __future__ import annotations

import json
import re
from collections import Counter
from time import perf_counter
from typing import Any, Callable, Iterable

from anthropic import Anthropic

from bot_champions.core.config import (
    ANTHROPIC_API_KEY,
    ANTHROPIC_MODEL_CHAMPIONS,
    ANTHROPIC_MODEL_CHAMPIONS_FALLBACK,
    ANTHROPIC_MODEL_CHUNK,
    ANTHROPIC_MODEL_CHUNK_FALLBACK,
    JUDGE_MIN_ODDS,
    JUDGE_MAX_LLM_CANDIDATES,
    JUDGE_PREFILTER_MAX_PER_ENTITY,
    JUDGE_PREFILTER_MAX_PER_FAMILY,
    PROMPT_CACHE_ENABLED,
)
from bot_champions.core.enums import Period
from bot_champions.core.models import CandidateBoard, CandidateBoardEntry, JudgeStrategy, JudgeVerdict, MatchLabBundle
from bot_champions.utils.trace import trace, trace_elapsed


CHUNK_SIZE = 80
MAX_PER_FAMILY = 2
MAX_PER_ENTITY = 2
MAX_EXPOSED_REPEATS = 1
MAX_JSON_RETRIES = 2
MIN_EDGE_NORMAL = 0.0


def _extract_text(response: Any) -> str:
    parts: list[str] = []
    for block in getattr(response, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts).strip()


def _strip_code_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _iter_balanced_json_objects(raw: str) -> Iterable[str]:
    text = _strip_code_fences(raw)
    depth = 0
    start_idx: int | None = None
    in_string = False
    escaped = False

    for idx, char in enumerate(text):
        if start_idx is None:
            if char == "{":
                start_idx = idx
                depth = 1
                in_string = False
                escaped = False
            continue

        if escaped:
            escaped = False
            continue
        if char == "\\" and in_string:
            escaped = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                yield text[start_idx : idx + 1]
                start_idx = None


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(raw)
    errors: list[Exception] = []

    try:
        payload = json.loads(cleaned)
        if isinstance(payload, dict):
            return payload
        raise ValueError("payload_json_not_object")
    except Exception as exc:
        errors.append(exc)

    for candidate in _iter_balanced_json_objects(cleaned):
        try:
            payload = json.loads(candidate)
            if isinstance(payload, dict):
                return payload
            raise ValueError("payload_json_not_object")
        except Exception as exc:
            errors.append(exc)

    if errors:
        raise errors[-1]
    raise ValueError("payload_json_not_found")


def _validate_shortlist_payload(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("shortlist_payload_not_object")
    shortlist = data.get("shortlist")
    if not isinstance(shortlist, list):
        raise ValueError("shortlist_missing")
    valid_items = [
        item
        for item in shortlist
        if isinstance(item, dict)
        and str(item.get("candidate_uid", "") or "").strip()
        and item.get("confidence") is not None
        and str(item.get("tactical_reason", "") or item.get("rationale", "") or "").strip()
    ]
    if not valid_items:
        raise ValueError("shortlist_without_valid_items")
    return {"shortlist": valid_items}


def _validate_final_payload(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("final_payload_not_object")
    for field_name in ("approved", "summary", "strategies"):
        if field_name not in data:
            raise ValueError(f"final_missing_{field_name}")
    strategies = data.get("strategies")
    if not isinstance(strategies, list):
        raise ValueError("final_strategies_not_list")
    valid_items = [
        item
        for item in strategies
        if isinstance(item, dict)
        and str(item.get("candidate_uid", "") or "").strip()
        and item.get("confidence") is not None
        and str(item.get("tactical_reason", "") or item.get("rationale", "") or "").strip()
    ]
    if not valid_items:
        raise ValueError("final_without_valid_strategies")
    return {
        "approved": data.get("approved"),
        "summary": str(data.get("summary", "") or ""),
        "strategies": valid_items,
        "caution": str(data.get("caution", "") or ""),
    }


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "si", "aprobado"}
    return bool(value)


def _normalize_confidence(value: Any) -> int:
    candidate: int | None = None
    if isinstance(value, bool):
        candidate = int(value)
    elif isinstance(value, (int, float)):
        candidate = int(value)
    elif isinstance(value, str):
        match = re.search(r"\d{1,3}", value)
        if match:
            candidate = int(match.group(0))
    if candidate is None:
        candidate = 60
    return max(1, min(candidate, 100))


def _normalize_strategy_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    aliases = {
        "numeric": "numeric",
        "numerico": "numeric",
        "math": "numeric",
        "matematico": "numeric",
        "tactical": "tactical",
        "tactico": "tactical",
        "logic": "tactical",
        "hybrid": "hybrid",
        "mixto": "hybrid",
        "mixed": "hybrid",
    }
    return aliases.get(text, "")


def _normalize_strategy(value: Any, fallback_rank: int) -> JudgeStrategy | None:
    if not isinstance(value, dict):
        return None
    candidate_uid = str(value.get("candidate_uid", "") or "").strip()
    market_display = str(value.get("market_display", "") or value.get("display", "") or "").strip()
    tactical_reason = str(value.get("tactical_reason", "") or value.get("rationale", "") or "").strip()
    if not market_display and not candidate_uid:
        return None
    rank_value = value.get("rank", fallback_rank)
    try:
        rank = max(1, int(rank_value))
    except Exception:
        rank = fallback_rank
    return JudgeStrategy(
        rank=rank,
        candidate_uid=candidate_uid,
        market_display=market_display,
        strategy_type=_normalize_strategy_type(value.get("strategy_type", "") or value.get("style", "")),
        confidence=_normalize_confidence(value.get("confidence", 60)),
        tactical_reason=tactical_reason,
        risk_note=str(value.get("risk_note", "") or value.get("risk", "") or "").strip(),
    )


def _filter_strategies_by_allowed_uids(
    strategies: list[JudgeStrategy],
    allowed_uids: set[str],
) -> list[JudgeStrategy]:
    if not allowed_uids:
        return []
    filtered: list[JudgeStrategy] = []
    seen: set[str] = set()
    for strategy in strategies:
        uid = (strategy.candidate_uid or "").strip()
        if not uid or uid not in allowed_uids or uid in seen:
            continue
        seen.add(uid)
        filtered.append(strategy)
    for idx, strategy in enumerate(filtered, start=1):
        strategy.rank = idx
    return filtered


def _dedupe_models(*values: str) -> list[str]:
    models: list[str] = []
    for value in values:
        model = str(value or "").strip()
        if model and model not in models:
            models.append(model)
    return models


def _chunk_models() -> list[str]:
    return _dedupe_models(
        ANTHROPIC_MODEL_CHAMPIONS,
        ANTHROPIC_MODEL_CHAMPIONS_FALLBACK,
        ANTHROPIC_MODEL_CHUNK,
        ANTHROPIC_MODEL_CHUNK_FALLBACK,
        "claude-sonnet-4-20250514",
    )


def _final_models() -> list[str]:
    return _dedupe_models(
        ANTHROPIC_MODEL_CHAMPIONS,
        ANTHROPIC_MODEL_CHAMPIONS_FALLBACK,
        "claude-sonnet-4-20250514",
    )


def _family_key(item: CandidateBoardEntry | JudgeStrategy) -> str:
    bucket = getattr(item, "market_bucket", "") or ""
    if bucket:
        return str(bucket)
    display = getattr(item, "market_display", "") or getattr(item, "display", "") or ""
    return display.split("|", 3)[2].strip().lower() if "|" in display else "unknown"


def _entity_key(item: CandidateBoardEntry | JudgeStrategy) -> str:
    entity_name = getattr(item, "entity_name", "") or ""
    if entity_name and entity_name.lower() != "partido":
        return entity_name.strip().lower()
    display = getattr(item, "market_display", "") or getattr(item, "display", "") or ""
    head = display.split("|", 1)[0].strip().lower() if "|" in display else ""
    if head and head != "partido":
        return head
    return ""


def _market_core_key(item: CandidateBoardEntry | JudgeStrategy) -> str:
    bucket = getattr(item, "market_bucket", "") or ""
    entity = (getattr(item, "entity_name", "") or "").strip().lower()
    period = getattr(item, "period", None)
    period_value = getattr(period, "value", "") if period is not None else ""
    selection = getattr(item, "selection", None)
    selection_value = getattr(selection, "value", "") if selection is not None else ""
    line_guess = str(getattr(item, "line_guess", "") or "").strip()

    if selection_value in {"over", "under"}:
        return f"{bucket}|{entity}|{period_value}|{selection_value}"
    if line_guess:
        return f"{bucket}|{entity}|{period_value}|{selection_value}|{line_guess}"
    return f"{bucket}|{entity}|{period_value}|{selection_value}"


def _market_theme_key(item: CandidateBoardEntry | JudgeStrategy) -> str:
    bucket = getattr(item, "market_bucket", "") or ""
    family = _family_key(item)
    selection = getattr(item, "selection", None)
    selection_value = getattr(selection, "value", "") if selection is not None else ""
    if bucket in {"goals_match_total", "goals_team_total", "corners_match_total", "corners_team_total"} and selection_value in {"over", "under"}:
        return f"{family}:{selection_value}"
    return ""


def _ordered_candidates(board: CandidateBoard, exposed_uids: set[str]) -> list[CandidateBoardEntry]:
    return sorted(
        board.unique_candidates,
        key=lambda item: (
            item.candidate_uid in exposed_uids,
            item.period == Period.UNKNOWN,
            -item.sort_score,
            item.market_bucket,
            item.display.lower(),
        ),
    )


def _ordered_candidates_explore(board: CandidateBoard, exposed_uids: set[str]) -> list[CandidateBoardEntry]:
    return sorted(
        board.unique_candidates,
        key=lambda item: (
            item.candidate_uid in exposed_uids,
            item.period == Period.UNKNOWN,
            abs(item.odds - 2.4),
            item.market_bucket,
            item.display.lower(),
        ),
    )


ALLOWED_BUCKETS: set[str] = {
    "goals_match_total", "goals_team_total", "goals_btts",
    "corners_match_total", "corners_team_total",
    "cards_match_total", "cards_team_total",
    "cards_player", "cards_player_red",
    "result_1x2", "result_double_chance", "result_ht_ft",
    "result_to_qualify", "result_win_either_half", "result_period_winner",
    "player_shots_total", "player_shots_on_target",
    "player_to_score", "player_to_score_header", "player_to_score_outside_box",
    "combo_goal_or_assist", "player_assist",
    "goalkeeper_saves",
}


def _prefilter_candidates(board: CandidateBoard, exposed_uids: set[str], explore_mode: bool) -> list[CandidateBoardEntry]:
    if explore_mode:
        ordered = _ordered_candidates_explore(board, exposed_uids)
    else:
        ordered = _ordered_candidates(board, exposed_uids)

    # Solo pasar familias permitidas al juez
    ordered = [item for item in ordered if item.market_bucket in ALLOWED_BUCKETS]

    if len(ordered) <= JUDGE_MAX_LLM_CANDIDATES:
        return ordered

    # Clasificar candidatos por tipo para garantizar mezcla táctica + numérica
    positive_supported = [
        item
        for item in ordered
        if item.support is not None and item.support.edge is not None and item.support.edge > 0
    ]
    supported_other = [
        item
        for item in ordered
        if item.support is not None and item not in positive_supported
    ]
    unsupported = [item for item in ordered if item.support is None]

    family_counts: Counter[str] = Counter()
    entity_counts: Counter[str] = Counter()
    theme_counts: Counter[str] = Counter()
    # Conteo de estilos para garantizar mezcla táctica/numérica en el prefilter
    prefilter_numeric_count = 0
    prefilter_tactical_count = 0
    # Cuántos slots reservar por tipo (de JUDGE_MAX_LLM_CANDIDATES)
    NUMERIC_RESERVE = max(JUDGE_MAX_LLM_CANDIDATES // 3, 10)
    TACTICAL_RESERVE = max(JUDGE_MAX_LLM_CANDIDATES // 3, 10)
    selected: list[CandidateBoardEntry] = []
    seen: set[str] = set()
    seen_market_cores: set[str] = set()

    def can_take(item: CandidateBoardEntry) -> bool:
        family = _family_key(item)
        entity = _entity_key(item)
        market_core = _market_core_key(item)
        theme = _market_theme_key(item)
        if not explore_mode and item.support is not None and item.support.edge is not None and item.support.edge < MIN_EDGE_NORMAL:
            return False
        if family_counts[family] >= JUDGE_PREFILTER_MAX_PER_FAMILY:
            return False
        if entity and entity_counts[entity] >= JUDGE_PREFILTER_MAX_PER_ENTITY:
            return False
        if market_core in seen_market_cores:
            return False
        if not explore_mode and theme and theme_counts[theme] >= 2:
            return False
        return True

    def take(item: CandidateBoardEntry) -> None:
        nonlocal prefilter_numeric_count, prefilter_tactical_count
        family = _family_key(item)
        entity = _entity_key(item)
        market_core = _market_core_key(item)
        theme = _market_theme_key(item)
        selected.append(item)
        seen.add(item.candidate_uid)
        seen_market_cores.add(market_core)
        family_counts[family] += 1
        if theme:
            theme_counts[theme] += 1
        if entity:
            entity_counts[entity] += 1
        style = _infer_strategy_type(item)
        if style == "numeric":
            prefilter_numeric_count += 1
        else:
            prefilter_tactical_count += 1

    # Primera pasada: numéricos con edge positivo (hasta NUMERIC_RESERVE slots)
    for item in positive_supported:
        if prefilter_numeric_count >= NUMERIC_RESERVE:
            break
        if item.candidate_uid in seen:
            continue
        if can_take(item):
            take(item)

    # Segunda pasada: tácticos/sin soporte (hasta TACTICAL_RESERVE slots)
    for item in unsupported:
        if prefilter_tactical_count >= TACTICAL_RESERVE:
            break
        if item.candidate_uid in seen:
            continue
        if can_take(item):
            take(item)

    # Tercera pasada: rellenar con lo que quede sin importar tipo
    for pool in (positive_supported, supported_other, unsupported):
        for item in pool:
            if len(selected) >= JUDGE_MAX_LLM_CANDIDATES:
                break
            if item.candidate_uid in seen:
                continue
            if can_take(item):
                take(item)
        if len(selected) >= JUDGE_MAX_LLM_CANDIDATES:
            break

    if len(selected) < min(40, JUDGE_MAX_LLM_CANDIDATES):
        for item in ordered:
            if len(selected) >= JUDGE_MAX_LLM_CANDIDATES:
                break
            if item.candidate_uid in seen:
                continue
            if can_take(item):
                take(item)

    return selected


def _support_numeric_strength(item: CandidateBoardEntry | JudgeStrategy) -> float:
    model_probability = getattr(item, "model_probability", None)
    implied_probability = getattr(item, "implied_probability", None)
    edge = getattr(item, "edge", None)
    support = getattr(item, "support", None)
    sample_size = 0
    if support is not None:
        sample_size = int(getattr(support, "sample_size", 0) or 0)
        if model_probability is None:
            model_probability = getattr(support, "model_probability", None)
        if implied_probability is None:
            implied_probability = getattr(support, "implied_probability", None)
        if edge is None:
            edge = getattr(support, "edge", None)
    if model_probability is None or implied_probability is None or edge is None:
        return 0.0
    sample_factor = min(sample_size / 12.0, 1.0)
    return float(max(edge, -10.0)) + (sample_factor * 4.0)


def _infer_strategy_type(item: CandidateBoardEntry | JudgeStrategy) -> str:
    explicit = _normalize_strategy_type(getattr(item, "strategy_type", ""))
    if explicit:
        return explicit
    strength = _support_numeric_strength(item)
    if strength >= 5.0:
        return "numeric"
    if strength >= 1.0:
        return "hybrid"
    return "tactical"


def _board_summary(board: CandidateBoard) -> dict[str, Any]:
    return {
        "total_catalog_rows": board.total_catalog_rows,
        "eligible_rows": board.eligible_rows,
        "unique_candidates": len(board.unique_candidates),
        "supported_candidates": sum(1 for item in board.unique_candidates if item.support and item.support.model_probability is not None),
        "by_bucket": Counter(item.market_bucket for item in board.unique_candidates),
        "by_family": Counter(item.family.value for item in board.unique_candidates),
        "by_scope": Counter(item.scope.value for item in board.unique_candidates),
    }


def _base_context(bundle: MatchLabBundle, board: CandidateBoard) -> str:
    ctx = bundle.context
    summary = _board_summary(board)
    bucket_top = sorted(summary["by_bucket"].items(), key=lambda item: (-item[1], item[0]))[:20]
    family_top = sorted(summary["by_family"].items(), key=lambda item: (-item[1], item[0]))
    scope_top = sorted(summary["by_scope"].items(), key=lambda item: (-item[1], item[0]))
    parts = [
        f"PARTIDO: {bundle.home_name} vs {bundle.away_name}",
        f"COMPETICION: {bundle.league_name}",
        f"KICKOFF: {bundle.kickoff_label}",
        f"MIN_ODDS: {board.min_odds:.2f}",
        f"Fase: {ctx.hard_context.stage or 'Sin dato'}",
        f"Estadio: {ctx.hard_context.venue or 'Sin dato'}",
        f"Arbitro: {ctx.hard_context.referee or 'Sin dato'}",
        f"Descanso: {bundle.home_name}={ctx.hard_context.rest_days_home} | {bundle.away_name}={ctx.hard_context.rest_days_away}",
        f"Forma: {bundle.home_name}={' '.join(ctx.sporting_context.form_home) or 'Sin dato'} | {bundle.away_name}={' '.join(ctx.sporting_context.form_away) or 'Sin dato'}",
        f"Missing home: {', '.join(ctx.sporting_context.missing_home[:6]) or 'Sin dato'}",
        f"Missing away: {', '.join(ctx.sporting_context.missing_away[:6]) or 'Sin dato'}",
        f"Tactical leg: {ctx.tactical_context.leg}",
        f"Aggregate: {ctx.tactical_context.aggregate_score}",
        f"Pressure side: {ctx.tactical_context.pressure_side}",
        f"Tactical signal: {ctx.tactical_context.tactical_signal}",
        *[f"Note: {note}" for note in ctx.tactical_context.notes[:5]],
        f"Board total rows: {summary['total_catalog_rows']}",
        f"Board eligible rows: {summary['eligible_rows']}",
        f"Board unique candidates: {summary['unique_candidates']}",
        f"Board supported candidates: {summary['supported_candidates']}",
        f"Buckets: {dict(bucket_top)}",
        f"Families: {dict(family_top)}",
        f"Scopes: {dict(scope_top)}",
    ]
    return "\n".join(parts)


def _candidate_support_text(item: CandidateBoardEntry) -> str:
    support = item.support
    if support is None:
        return "numeric=na"
    parts = [f"sample={support.sample_size}"]
    if support.model_probability is not None:
        parts.append(f"model={support.model_probability:.1f}")
    if support.implied_probability is not None:
        parts.append(f"implied={support.implied_probability:.1f}")
    if support.edge is not None:
        parts.append(f"edge={support.edge:+.1f}")
    if support.summary:
        parts.append(f"note={support.summary}")
    return " | ".join(parts)


def _candidate_line(item: CandidateBoardEntry, exposed_uids: set[str], include_numeric: bool) -> str:
    parts = [f"[CID={item.candidate_uid}] [{item.market_bucket}] {item.display}"]
    if include_numeric:
        parts.append(_candidate_support_text(item))
    parts.append(f"already_shown={'yes' if item.candidate_uid in exposed_uids else 'no'}")
    return " || ".join(parts)


def _chunked(items: list[CandidateBoardEntry], size: int) -> Iterable[list[CandidateBoardEntry]]:
    for idx in range(0, len(items), size):
        yield items[idx : idx + size]


def _chunk_prompt(
    bundle: MatchLabBundle,
    board: CandidateBoard,
    chunk: list[CandidateBoardEntry],
    chunk_index: int,
    chunk_total: int,
    exposed_uids: set[str],
    include_numeric: bool,
) -> tuple[str, str]:
    context = _base_context(bundle, board)
    candidate_lines = [
        _candidate_line(item, exposed_uids, include_numeric)
        for item in chunk
    ]
    parts = [
        f"CHUNK: {chunk_index}/{chunk_total}",
        f"YA_MOSTRADOS: {sorted(exposed_uids)[:25]}",
        "CANDIDATOS_DEL_CHUNK:",
        *candidate_lines,
    ]
    return context, "\n".join(parts)


def _final_prompt(
    bundle: MatchLabBundle,
    board: CandidateBoard,
    finalists: list[JudgeStrategy],
    exposed_uids: set[str],
    include_numeric: bool,
) -> tuple[str, str]:
    context = _base_context(bundle, board)
    lookup = {item.candidate_uid: item for item in board.unique_candidates}
    finalist_lines: list[str] = []
    for item in finalists:
        parts = [f"[CID={item.candidate_uid}] {item.market_display}", f"confidence={item.confidence}"]
        if include_numeric and item.candidate_uid in lookup:
            parts.append(f"numeric={_candidate_support_text(lookup[item.candidate_uid])}")
        parts.append(f"already_shown={'yes' if item.candidate_uid in exposed_uids else 'no'}")
        parts.append(f"base={item.tactical_reason}")
        parts.append(f"risk={item.risk_note}")
        finalist_lines.append(" || ".join(parts))
    parts = [
        f"YA_MOSTRADOS: {sorted(exposed_uids)[:40]}",
        "FINALISTAS_PRESELECCIONADOS:",
        *finalist_lines,
    ]
    return context, "\n".join(parts)


def _build_request_content(cached_prefix: str, dynamic_prompt: str) -> list[dict[str, Any]] | str:
    if not PROMPT_CACHE_ENABLED:
        return f"{cached_prefix}\n\n{dynamic_prompt}".strip()
    content: list[dict[str, Any]] = []
    if cached_prefix.strip():
        content.append(
            {
                "type": "text",
                "text": cached_prefix.strip(),
                "cache_control": {"type": "ephemeral"},
            }
        )
    content.append({"type": "text", "text": dynamic_prompt.strip()})
    return content


def _build_system_content(system_prompt: str) -> list[dict[str, Any]] | str:
    if not PROMPT_CACHE_ENABLED:
        return system_prompt
    return [
        {
            "type": "text",
            "text": system_prompt,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def _call_json(
    client: Anthropic,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    validator: Callable[[dict[str, Any]], dict[str, Any]],
    models: list[str],
    cached_user_prefix: str = "",
) -> tuple[dict[str, Any], str, str]:
    errors: list[str] = []
    for model_name in models:
        try:
            response = client.messages.create(
                model=model_name,
                max_tokens=max_tokens,
                temperature=0.2,
                system=_build_system_content(system_prompt),
                messages=[
                    {
                        "role": "user",
                        "content": _build_request_content(cached_user_prefix, user_prompt),
                    }
                ],
            )
            raw = _extract_text(response)
            data = validator(_extract_json(raw))
            return data, raw, model_name
        except Exception as exc:
            errors.append(f"{model_name}: {type(exc).__name__}: {exc}")
    raise RuntimeError(" || ".join(errors[:4]))


def _build_raw_trace(
    origin: str,
    *,
    model_name: str = "",
    raw: str = "",
    final_errors: list[str] | None = None,
    chunk_errors: list[str] | None = None,
) -> str:
    parts = [f"origin={origin}"]
    if model_name:
        parts.append(f"model={model_name}")
    if final_errors:
        parts.append(f"final_errors={' || '.join(final_errors[:4])}")
    if chunk_errors:
        parts.append(f"chunk_errors={' || '.join(chunk_errors[:6])}")
    if raw:
        parts.append(f"raw={raw}")
    return "\n".join(parts)


def _resolve_strategy_displays(board: CandidateBoard, strategies: list[JudgeStrategy]) -> list[JudgeStrategy]:
    lookup = {item.candidate_uid: item for item in board.unique_candidates}
    resolved: list[JudgeStrategy] = []
    for strategy in strategies:
        board_item = lookup.get(strategy.candidate_uid)
        if board_item is None:
            continue
        strategy.market_display = board_item.display
        if board_item.support is not None:
            strategy.support_summary = board_item.support.summary
            strategy.model_probability = board_item.support.model_probability
            strategy.implied_probability = board_item.support.implied_probability
            strategy.edge = board_item.support.edge
        strategy.strategy_type = _infer_strategy_type(board_item or strategy)
        resolved.append(strategy)
    return resolved


def _fallback_strategy_from_entry(entry: CandidateBoardEntry, rank: int) -> JudgeStrategy:
    support = entry.support
    return JudgeStrategy(
        rank=rank,
        candidate_uid=entry.candidate_uid,
        market_display=entry.display,
        strategy_type=_infer_strategy_type(entry),
        confidence=55,
        tactical_reason="Seleccion de exploracion del tablero con diversidad obligatoria.",
        risk_note="Sin lectura nueva del juez para este reemplazo.",
        support_summary=support.summary if support else "",
        model_probability=support.model_probability if support else None,
        implied_probability=support.implied_probability if support else None,
        edge=support.edge if support else None,
    )


def _apply_strategy_constraints(
    primary: list[JudgeStrategy],
    backup: list[JudgeStrategy],
    board: CandidateBoard,
    exposed_uids: set[str],
    explore_mode: bool = False,
) -> list[JudgeStrategy]:
    lookup = {item.candidate_uid: item for item in board.unique_candidates}
    family_counts: Counter[str] = Counter()
    entity_counts: Counter[str] = Counter()
    style_counts: Counter[str] = Counter()
    theme_counts: Counter[str] = Counter()
    exposed_repeats = 0
    selected: list[JudgeStrategy] = []
    seen: set[str] = set()
    seen_market_cores: set[str] = set()

    pool = [*primary, *backup]
    available_styles = Counter(_infer_strategy_type(lookup.get(item.candidate_uid) or item) for item in pool)
    enough_numeric = available_styles["numeric"] >= 2
    enough_tactical = available_styles["tactical"] >= 2

    def style_cap(style: str) -> int:
        if style == "hybrid":
            return 5
        if enough_numeric and enough_tactical:
            return 3
        if style == "numeric" and enough_tactical:
            return 4
        if style == "tactical" and enough_numeric:
            return 4
        return 5

    def style_floor(style: str) -> int:
        if style == "numeric" and enough_numeric and enough_tactical:
            return 1
        if style == "tactical" and enough_numeric and enough_tactical:
            return 1
        return 0

    def pending_style_need(style: str, remaining_slots: int) -> bool:
        floor = style_floor(style)
        if floor <= 0:
            return False
        return style_counts[style] < floor and remaining_slots <= (floor - style_counts[style])

    def can_take(strategy: JudgeStrategy) -> bool:
        nonlocal exposed_repeats
        uid = strategy.candidate_uid.strip()
        if not uid or uid in seen:
            return False
        board_item = lookup.get(uid)
        family = _family_key(board_item or strategy)
        entity = _entity_key(board_item or strategy)
        style = _infer_strategy_type(board_item or strategy)
        market_core = _market_core_key(board_item or strategy)
        theme = _market_theme_key(board_item or strategy)
        remaining_slots = max(0, 5 - len(selected))
        other_style = "numeric" if style == "tactical" else "tactical"
        support = getattr(board_item, "support", None)
        edge = getattr(support, "edge", None) if support is not None else getattr(strategy, "edge", None)
        if family_counts[family] >= MAX_PER_FAMILY:
            return False
        if entity and entity_counts[entity] >= MAX_PER_ENTITY:
            return False
        if market_core in seen_market_cores:
            return False
        if not explore_mode and theme and theme_counts[theme] >= 1:
            return False
        if style_counts[style] >= style_cap(style):
            return False
        if pending_style_need(other_style, remaining_slots):
            return False
        if not explore_mode and edge is not None and edge < MIN_EDGE_NORMAL:
            return False
        if uid in exposed_uids and exposed_repeats >= MAX_EXPOSED_REPEATS:
            return False
        return True

    def take(strategy: JudgeStrategy) -> None:
        nonlocal exposed_repeats
        uid = strategy.candidate_uid.strip()
        board_item = lookup.get(uid)
        family = _family_key(board_item or strategy)
        entity = _entity_key(board_item or strategy)
        style = _infer_strategy_type(board_item or strategy)
        market_core = _market_core_key(board_item or strategy)
        theme = _market_theme_key(board_item or strategy)
        strategy.strategy_type = style
        seen.add(uid)
        seen_market_cores.add(market_core)
        family_counts[family] += 1
        if theme:
            theme_counts[theme] += 1
        if entity:
            entity_counts[entity] += 1
        style_counts[style] += 1
        if uid in exposed_uids:
            exposed_repeats += 1
        selected.append(strategy)

    for pool_group in (primary, backup):
        for strategy in pool_group:
            if len(selected) >= 5:
                break
            if can_take(strategy):
                take(strategy)
        if len(selected) >= 5:
            break

    for idx, strategy in enumerate(selected, start=1):
        strategy.rank = idx
    return selected[:5]


def _shortlist_chunk(
    client: Anthropic,
    bundle: MatchLabBundle,
    board: CandidateBoard,
    chunk: list[CandidateBoardEntry],
    chunk_index: int,
    chunk_total: int,
    exposed_uids: set[str],
    explore_mode: bool,
) -> tuple[list[JudgeStrategy], list[str]]:
    allowed_uids = {item.candidate_uid for item in chunk}
    if explore_mode:
        base_prompt = (
            "Eres un juez tactico de apuestas para Champions League. "
            "Solo puedes usar el contexto del partido y los candidatos entregados. "
            "Debes elegir exactamente 2 estrategias fuertes dentro de este chunk. "
            "Penaliza fuerte lo ya mostrado. "
            "No te apoyes en modelos numericos ni edges para decidir; aqui manda la lectura tactica, el guion del partido y la cuota. "
            "Clasifica cada elegida como tactical. "
            "Debes devolver el candidate_uid exacto. "
            "No devuelvas explicaciones extra. "
            "Usa texto corto, sin markdown, sin comillas dobles dentro de los valores y sin saltos de linea dentro de strings. "
            "Responde JSON valido con esta forma exacta: "
            "{"
            "\"shortlist\": ["
            "{\"rank\": integer, \"candidate_uid\": string, \"style\": string, \"confidence\": integer, \"tactical_reason\": string, \"risk_note\": string}"
            "]"
            "}."
        )
    else:
        base_prompt = (
            "Eres un juez tactico de apuestas para Champions League. "
            "Solo puedes usar el contexto y los candidatos entregados. "
            "Debes elegir exactamente 2 estrategias fuertes dentro de este chunk. "
            "REGLA DE COHERENCIA TACTICA: antes de elegir cualquier candidato, verifica que la direccion de la apuesta tenga sentido con el guion del partido. "
            "PICKS PROHIBIDOS por incoherencia: menos corners cuando el local esta obligado a atacar; menos goles en serie abierta donde ambos necesitan marcar; under en cualquier metrica cuando el guion empuja a volumen alto. "
            "Un edge alto NO justifica una apuesta incoherente: si el numero contradice el guion del partido, descarta ese candidato. "
            "REGLA DE MEZCLA: elige 1 numerico coherente con el guion Y 1 tactico claro. Si no hay numerico coherente, elige los 2 mejores tacticos. "
            "Si un candidato ya fue mostrado antes, penalizalo fuerte. "
            "No elijas dos lineas casi gemelas del mismo mercado base. "
            "La razon tactica debe explicar POR QUE la direccion tiene sentido en este partido especifico. Menciona el agregado, presion, forma o guion. Escribe al menos 2 oraciones completas. Nunca pongas solo el lambda o el edge como razon. "
            "Clasifica cada elegida como tactical, numeric o hybrid segun el motivo dominante. "
            "Debes devolver el candidate_uid exacto de cada estrategia elegida. "
            "No devuelvas explicaciones extra. "
            "Usa texto sin markdown, sin comillas dobles dentro de los valores y sin saltos de linea dentro de strings. "
            "Responde JSON valido con esta forma exacta: "
            "{"
            "\"shortlist\": ["
            "{\"rank\": integer, \"candidate_uid\": string, \"style\": string, \"confidence\": integer, \"tactical_reason\": string, \"risk_note\": string}"
            "]"
            "}."
        )
    cached_prefix, user_prompt = _chunk_prompt(
        bundle,
        board,
        chunk,
        chunk_index,
        chunk_total,
        exposed_uids,
        include_numeric=not explore_mode,
    )
    started = perf_counter()
    errors: list[str] = []
    for attempt in range(1, MAX_JSON_RETRIES + 1):
        system_prompt = base_prompt
        if attempt > 1:
            system_prompt = (
                base_prompt
                + " IMPORTANTE: tu respuesta anterior fue invalida. Devuelve exactamente un solo objeto JSON, sin texto antes ni despues, sin markdown y sin un segundo bloque."
            )
            trace(f"Judge chunk retry | {chunk_index}/{chunk_total} | attempt={attempt}")
        try:
            data, _, model_name = _call_json(
                client,
                system_prompt,
                user_prompt,
                max_tokens=1400,
                validator=_validate_shortlist_payload,
                models=_chunk_models(),
                cached_user_prefix=cached_prefix,
            )
            shortlist: list[JudgeStrategy] = []
            for idx, item in enumerate(data.get("shortlist", []) or [], start=1):
                strategy = _normalize_strategy(item, idx)
                if not strategy:
                    continue
                strategy.rank = len(shortlist) + 1
                shortlist.append(strategy)
                if len(shortlist) >= 2:
                    break
            shortlist = _filter_strategies_by_allowed_uids(shortlist, allowed_uids)
            trace_elapsed(
                "Judge chunk",
                started,
                f"{chunk_index}/{chunk_total} | input={len(chunk)} | picked={len(shortlist)} | attempt={attempt} | model={model_name}",
            )
            return shortlist, errors
        except Exception as exc:
            errors.append(f"chunk={chunk_index} attempt={attempt}: {type(exc).__name__}: {exc}")
    trace_elapsed("Judge chunk failed", started, f"{chunk_index}/{chunk_total} | input={len(chunk)}")
    return [], errors


def _final_rank(
    client: Anthropic,
    bundle: MatchLabBundle,
    board: CandidateBoard,
    finalists: list[JudgeStrategy],
    exposed_uids: set[str],
    explore_mode: bool,
) -> tuple[JudgeVerdict | None, list[str], str]:
    allowed_uids = {item.candidate_uid for item in finalists}
    if explore_mode:
        base_prompt = (
            "Eres un juez tactico de apuestas para Champions League. "
            "Recibiras finalistas ya limpios del tablero del partido. "
            f"Todas las cuotas ya cumplen minimo {JUDGE_MIN_ODDS:.2f}. "
            "Tu trabajo es devolver otras opciones de valor tactico, no repetir lo ya mostrado y no rellenar por obligacion. "
            "Si solo hay 2, 3 o 4 opciones nuevas realmente buenas, devuelve solo esas. "
            f"No repitas mas de {MAX_PER_FAMILY} picks de la misma familia. "
            f"No repitas mas de {MAX_PER_ENTITY} picks del mismo protagonista si es equipo o jugador. "
            "Penaliza muy fuerte los ya mostrados. "
            "Aqui manda el criterio tactico y la lectura del partido; no bases la decision en edge o numeric. "
            "Clasifica cada elegida como tactical. "
            "Debes devolver el candidate_uid exacto de cada estrategia elegida. "
            "No expliques lo que dejas por fuera. "
            "Usa texto corto, sin markdown, sin comillas dobles dentro de los valores y sin saltos de linea dentro de strings. "
            "Responde solo JSON valido con esta forma exacta: "
            "{"
            "\"approved\": boolean, "
            "\"summary\": string, "
            "\"strategies\": ["
            "{\"rank\": integer, \"candidate_uid\": string, \"style\": string, \"confidence\": integer, \"tactical_reason\": string, \"risk_note\": string}"
            "], "
            "\"caution\": string"
            "}."
        )
    else:
        base_prompt = (
            "Eres un juez tactico de apuestas para Champions League. "
            "Recibiras un grupo de finalistas ya preseleccionados desde todo el universo BetPlay del partido. "
            f"Todas las cuotas ya cumplen minimo {JUDGE_MIN_ODDS:.2f}. "
            "Tu trabajo es devolver un TOP 5 ESTRATEGIAS final, ordenado del 1 al 5. "
            "REGLA DE COHERENCIA OBLIGATORIA: cada pick debe tener sentido con el guion real del partido. "
            "PICKS PROHIBIDOS: menos corners cuando el local esta obligado a atacar; menos goles en serie abierta donde ambos necesitan marcar; under en cualquier metrica cuando el guion empuja a volumen alto. Un edge alto no rescata una apuesta incoherente con el guion. "
            "REGLA DE COMPOSICION: minimo 2 picks con logica tactica real Y minimo 1 pick numerico coherente con el guion. Si no hay numerico coherente, incluye mas tacticos. Nunca fuerces picks contradictorios por tener edge alto. "
            "La razon tactica de cada pick debe ser especifica: menciona el agregado, la presion, la forma reciente o el guion esperado. Escribe al menos 2 oraciones completas. Nunca pongas solo el lambda o el xG como razon. "
            f"No repitas mas de {MAX_PER_FAMILY} picks de la misma familia. "
            f"No repitas mas de {MAX_PER_ENTITY} picks del mismo protagonista si es equipo o jugador. "
            "No repitas dos lineas casi gemelas del mismo mercado base. "
            "Los candidatos ya mostrados antes deben quedar penalizados y solo pueden repetirse si son demasiado fuertes para ignorarlos. "
            "No metas picks con edge negativo salvo que el caso tactico sea excepcional, muy claro y unico. "
            "No armes un Top 5 dominado por unders de goles/corners o por una sola tesis de partido corto. "
            "La confianza debe reflejar la fortaleza conjunta entre precio, contexto y respaldo numerico: no la uses como adorno. "
            "Clasifica cada elegida como tactical, numeric o hybrid segun el motivo dominante. "
            "Debes devolver el candidate_uid exacto de cada estrategia elegida. "
            "No expliques lo que dejas por fuera. "
            "Usa texto corto, sin markdown, sin comillas dobles dentro de los valores y sin saltos de linea dentro de strings. "
            "Responde solo JSON valido con esta forma exacta: "
            "{"
            "\"approved\": boolean, "
            "\"summary\": string, "
            "\"strategies\": ["
            "{\"rank\": integer, \"candidate_uid\": string, \"style\": string, \"confidence\": integer, \"tactical_reason\": string, \"risk_note\": string}"
            "], "
            "\"caution\": string"
            "}."
        )
    cached_prefix, user_prompt = _final_prompt(bundle, board, finalists, exposed_uids, include_numeric=not explore_mode)
    started = perf_counter()
    errors: list[str] = []
    for attempt in range(1, MAX_JSON_RETRIES + 1):
        system_prompt = base_prompt
        if attempt > 1:
            system_prompt = (
                base_prompt
                + " IMPORTANTE: tu respuesta anterior fue invalida. Devuelve exactamente un solo objeto JSON, sin texto antes ni despues, sin markdown y sin un segundo bloque."
            )
            trace(f"Judge final retry | attempt={attempt}")
        try:
            data, raw, model_name = _call_json(
                client,
                system_prompt,
                user_prompt,
                max_tokens=2500,
                validator=_validate_final_payload,
                models=_final_models(),
                cached_user_prefix=cached_prefix,
            )

            strategies: list[JudgeStrategy] = []
            seen: set[str] = set()
            for idx, item in enumerate(data.get("strategies", []) or [], start=1):
                strategy = _normalize_strategy(item, idx)
                if not strategy:
                    continue
                key = (strategy.candidate_uid or strategy.market_display).strip().lower()
                if key in seen:
                    continue
                seen.add(key)
                strategy.rank = len(strategies) + 1
                strategies.append(strategy)
                if len(strategies) >= 5:
                    break

            strategies = _filter_strategies_by_allowed_uids(strategies, allowed_uids)
            strategies = _resolve_strategy_displays(board, strategies)
            origin = "retry_final" if attempt > 1 else "normal"
            trace_elapsed("Judge final", started, f"model={model_name} | picked={len(strategies)} | attempt={attempt}")
            return (
                JudgeVerdict(
                    approved=_normalize_bool(data.get("approved", True)),
                    strategies=strategies,
                    summary=str(data.get("summary", "") or ""),
                    caution=str(data.get("caution", "") or ""),
                    raw_response=raw,
                    result_origin=origin,
                ),
                errors,
                model_name,
            )
        except Exception as exc:
            errors.append(f"final attempt={attempt}: {type(exc).__name__}: {exc}")
    trace_elapsed("Judge final failed", started, "ranking final sin JSON valido")
    return None, errors, ""


def judge_bundle(
    bundle: MatchLabBundle,
    exposed_uids: set[str] | None = None,
    explore_mode: bool = False,
) -> JudgeVerdict | None:
    if not ANTHROPIC_API_KEY:
        return None

    board = bundle.candidate_board
    if board is None or not board.unique_candidates:
        return None
    exposed_uids = set(exposed_uids or set())
    trace(
        f"Judge start | fixture_id={bundle.fixture_id} | candidates={len(board.unique_candidates)} | exposed={len(exposed_uids)}"
    )

    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    try:
        total_started = perf_counter()
        shortlist: list[JudgeStrategy] = []
        seen: set[str] = set()
        chunk_errors: list[str] = []
        llm_candidates = _prefilter_candidates(board, exposed_uids, explore_mode=explore_mode)
        trace(
            f"Judge prefilter | original={len(board.unique_candidates)} | llm={len(llm_candidates)} | limit={JUDGE_MAX_LLM_CANDIDATES}"
        )
        chunks = list(_chunked(llm_candidates, CHUNK_SIZE))
        trace(f"Judge chunks | total={len(chunks)} | chunk_size={CHUNK_SIZE}")
        for idx, chunk in enumerate(chunks, start=1):
            picked, errors = _shortlist_chunk(
                client,
                bundle,
                board,
                chunk,
                idx,
                len(chunks),
                exposed_uids,
                explore_mode=explore_mode,
            )
            chunk_errors.extend(errors)
            for item in picked:
                key = (item.candidate_uid or item.market_display).strip().lower()
                if key in seen:
                    continue
                seen.add(key)
                shortlist.append(item)

        if not shortlist:
            return JudgeVerdict(
                approved=False,
                strategies=[],
                summary="No se pudo recuperar un Top 5 confiable desde los chunks del tablero.",
                caution="No hubo suficientes finalistas validos para recuperar el ranking.",
                raw_response=_build_raw_trace("error", chunk_errors=chunk_errors),
                result_origin="error",
                request_mode="explore" if explore_mode else "fresh",
            )

        shortlist = _resolve_strategy_displays(board, shortlist)
        verdict, final_errors, model_name = _final_rank(
            client,
            bundle,
            board,
            shortlist,
            exposed_uids,
            explore_mode=explore_mode,
        )

        if verdict is not None:
            verdict.strategies = _apply_strategy_constraints(
                primary=verdict.strategies,
                backup=shortlist,
                board=board,
                exposed_uids=exposed_uids,
                explore_mode=explore_mode,
            )
            if not verdict.strategies:
                verdict = None
            else:
                if chunk_errors and verdict.result_origin == "normal":
                    verdict.result_origin = "fallback_partial_chunks"
                verdict.raw_response = _build_raw_trace(
                    verdict.result_origin or "normal",
                    model_name=model_name,
                    raw=verdict.raw_response,
                    final_errors=final_errors,
                    chunk_errors=chunk_errors,
                )

        if verdict is None:
            trace("Judge fallback shortlist | usando finalistas validados del tablero")
            fallback_strategies = _apply_strategy_constraints(
                primary=shortlist,
                backup=[],
                board=board,
                exposed_uids=exposed_uids,
                explore_mode=explore_mode,
            )
            verdict = JudgeVerdict(
                approved=bool(fallback_strategies),
                strategies=fallback_strategies,
                summary="Top 5 recuperado desde finalistas ya validados del tablero.",
                caution="",
                raw_response=_build_raw_trace(
                    "fallback_shortlist",
                    final_errors=final_errors,
                    chunk_errors=chunk_errors,
                ),
                result_origin="fallback_shortlist",
                request_mode="explore" if explore_mode else "fresh",
            )
        verdict.request_mode = "explore" if explore_mode else "fresh"

        style_mix = Counter(strategy.strategy_type or "unknown" for strategy in verdict.strategies)
        trace_elapsed(
            "Judge done",
            total_started,
            f"shortlist={len(shortlist)} | final={len(verdict.strategies)} | styles={dict(style_mix)} | origin={verdict.result_origin or 'normal'}",
        )
        return verdict
    except Exception as exc:
        return JudgeVerdict(
            approved=False,
            strategies=[],
            summary="Claude no estuvo disponible para rankear el Top 5 de este partido.",
            caution=str(exc),
            raw_response=_build_raw_trace("error", final_errors=[str(exc)]),
            result_origin="error",
            request_mode="explore" if explore_mode else "fresh",
        )
