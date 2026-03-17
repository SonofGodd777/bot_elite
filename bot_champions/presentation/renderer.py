from __future__ import annotations
from bot_champions.core.models import MatchLabBundle


def _compact_text(text: str, max_len: int = 220) -> str:
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    # Si cabe completo, devolver completo
    if len(clean) <= max_len:
        return clean
    # Buscar el último punto/cierre de oración que quepa dentro del límite
    window = clean[:max_len]
    last_cut = -1
    for stop_char in ".!?":
        idx = window.rfind(stop_char)
        if idx > last_cut:
            last_cut = idx
    if last_cut > max_len // 2:
        return clean[: last_cut + 1]
    # Si no hay punto bueno, cortar en el último espacio
    last_space = window.rfind(" ")
    if last_space > 0:
        return clean[:last_space] + "..."
    return window + "..."


def render_match_bundle(bundle: MatchLabBundle) -> str:
    ctx = bundle.context
    board = bundle.candidate_board
    verdict = bundle.judge_verdict
    is_explore = bool(verdict is not None and verdict.request_mode == "explore")
    lines: list[str] = [
        f"{'OTRAS OPCIONES' if is_explore else 'TOP 5 ESTRATEGIAS'} - {bundle.home_name} vs {bundle.away_name}",
        f"Cuota minima: {(board.min_odds if board else 1.50):.2f}",
        "",
    ]
    if verdict is not None and verdict.strategies:
        medals = ["1.", "2.", "3.", "4.", "5."]
        for idx, strategy in enumerate(verdict.strategies[:5]):
            medal = medals[idx] if idx < len(medals) else f"{idx + 1}."
            lines.append(f"{medal} {strategy.market_display}")
            if not is_explore:
                lines.append(f"Confianza: {strategy.confidence}/100")
                if strategy.model_probability is not None and strategy.implied_probability is not None:
                    edge_txt = f" | edge {strategy.edge:+.1f}%" if strategy.edge is not None else ""
                    lines.append(
                        f"Respaldo: modelo {strategy.model_probability:.1f}% vs implicita {strategy.implied_probability:.1f}%{edge_txt}"
                    )
                elif strategy.support_summary:
                    lines.append(f"Respaldo: {_compact_text(strategy.support_summary, max_len=120)}")
            lines.append(f"Tactica: {_compact_text(strategy.tactical_reason or 'Sin detalle', max_len=280 if not is_explore else 180)}")
            if strategy.risk_note:
                lines.append(f"Riesgo: {_compact_text(strategy.risk_note, max_len=160 if not is_explore else 120)}")
            lines.append("")
    else:
        lines.append(
            "No se generaron todavia opciones nuevas utilizables para este partido."
            if is_explore
            else "No se genero todavia un Top 5 utilizable para este partido."
        )
        lines.append("")

    if is_explore:
        if verdict is not None and verdict.summary:
            lines.append(f"Lectura: {_compact_text(verdict.summary, max_len=160)}")
        if verdict is not None and verdict.caution:
            lines.append(f"Nota: {_compact_text(verdict.caution, max_len=130)}")
    else:
        lines.extend(
            [
                "CONTEXTO",
                f"- Fase: {ctx.hard_context.stage or 'Sin dato'}",
                f"- Agregado: {ctx.tactical_context.aggregate_score or 'Sin dato'}",
                f"- Senal tactica: {ctx.tactical_context.tactical_signal or 'Sin lectura'}",
                f"- Forma: {bundle.home_name} {' '.join(ctx.sporting_context.form_home) or 'Sin dato'} | "
                f"{bundle.away_name} {' '.join(ctx.sporting_context.form_away) or 'Sin dato'}",
            ]
        )
        if verdict is not None and verdict.summary:
            lines.extend(["", "LECTURA GLOBAL", f"- {_compact_text(verdict.summary, max_len=260)}"])
        if verdict is not None and verdict.caution:
            lines.extend(["", "ALERTA FINAL", f"- {_compact_text(verdict.caution, max_len=200)}"])

    return "\n".join(lines).strip()
