"""Формирование ответа с обязательной секцией Sources."""

from __future__ import annotations

from models25 import ChatTurn


def format_turn(turn: ChatTurn, *, debug: bool = False) -> str:
    lines = [f"Ассистент: {turn.answer}", "", "Sources:"]
    if turn.sources:
        for source in turn.sources:
            lines.append(
                f"- [{source.get('label')}] {source.get('source')} | "
                f"{source.get('section')} | {source.get('chunk_id')} | "
                f"lines {source.get('line_start')}-{source.get('line_end')}"
            )
    else:
        lines.append("- нет подходящих источников (sources=[])")
    if debug:
        if turn.rewritten:
            lines += [
                "",
                f"Rewrite: {turn.rewritten.original} -> {turn.rewritten.search_query}",
                f"Rewrite mode: {turn.rewritten.mode} ({turn.rewritten.reason})",
            ]
        if turn.memory:
            lines.append(
                f"Memory: goal={turn.memory.goal!r}; "
                f"constraints={list(turn.memory.constraints)!r}; "
                f"status={turn.memory.status}"
            )
        if turn.gate:
            lines.append(
                f"Gate: passed={turn.gate.get('passed')} "
                f"reason={turn.gate.get('reason')} "
                f"top1={turn.gate.get('top1_score')}"
            )
        if turn.error:
            lines.append(f"Error: {turn.error}")
    return "\n".join(lines)
