"""Offline-прогон двух сценариев Day25."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import chat_config
from chat_llm import ExtractiveChatLLM
from chat_pipeline import ChatSession
from clients.memory_client import MemoryWorkerClient
from clients.rag_client import RagWorkerClient
from history import DialogueHistory
from query_rewrite import RuleBasedQueryRewriter
from scenario_metrics import scenario_metrics
from task_memory import TaskMemory


class ScenarioError(RuntimeError):
    pass


class ScenarioClock:
    def __init__(self) -> None:
        self._minute = 0

    def __call__(self) -> str:
        value = f"2026-12-05T00:{self._minute:02d}:00+00:00"
        self._minute += 1
        return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_scenario(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    messages = payload.get("messages")
    if not isinstance(messages, list) or len(messages) != 15:
        raise ScenarioError(f"{path}: ожидается 15 пользовательских сообщений")
    controls = [item for item in messages if item.get("control_id")]
    if len(controls) != 5:
        raise ScenarioError(f"{path}: ожидается 5 control-вопросов, найдено {len(controls)}")
    if [item.get("index") for item in messages] != list(range(1, 16)):
        raise ScenarioError(f"{path}: индексы сообщений должны быть 1..15")
    return payload


def validate_expected_chunks(
    rag: RagWorkerClient,
    scenario: dict[str, Any],
) -> list[dict[str, Any]]:
    controls = [item for item in scenario["messages"] if item.get("control_id")]
    ids = [item["expected_chunk_id"] for item in controls]
    result = rag.check_chunks(ids)
    missing = set(result.get("missing", []))
    found = {item["chunk_id"]: item for item in result.get("found", [])}
    problems: list[str] = []
    for item in controls:
        chunk = found.get(item["expected_chunk_id"])
        if item["expected_chunk_id"] in missing or chunk is None:
            problems.append(f"{item['control_id']}: missing {item['expected_chunk_id']}")
            continue
        for field in ("source", "title", "section"):
            actual = chunk.get(field)
            expected = item.get(f"expected_{field}")
            if actual != expected:
                problems.append(
                    f"{item['control_id']}: {field}={actual!r}, ожидалось {expected!r}"
                )
        text = str(chunk.get("text", "")).casefold()
        if not text.strip():
            problems.append(f"{item['control_id']}: пустой текст чанка")
        for anchor in item.get("content_anchors", []):
            if str(anchor).casefold() not in text:
                problems.append(
                    f"{item['control_id']}: chunk не содержит anchor {anchor!r}"
                )
    if problems:
        raise ScenarioError("; ".join(problems))
    return controls


def run_scenario(
    path: Path,
    *,
    run_id: str,
    rag: RagWorkerClient | None = None,
    memory_client: MemoryWorkerClient | None = None,
) -> dict[str, Any]:
    scenario = load_scenario(path)
    scenario_id = str(scenario["scenario_id"])
    state_dir = chat_config.STATE_DIR / run_id / scenario_id
    if state_dir.exists() and any(state_dir.iterdir()):
        raise ScenarioError(f"state dir уже существует: {state_dir}")
    own_rag = rag is None
    own_memory = memory_client is None
    rag = rag or RagWorkerClient()
    memory_client = memory_client or MemoryWorkerClient(state_dir=state_dir)
    try:
        rag.start()
        rag.health()
        memory_client.health()
        controls = validate_expected_chunks(rag, scenario)
        task_memory = TaskMemory(memory_client, task_id=f"{scenario_id}-task")
        history = DialogueHistory()
        session = ChatSession(
            rag=rag,
            memory=task_memory,
            history=history,
            rewriter=RuleBasedQueryRewriter(),
            llm=ExtractiveChatLLM(),
            clock=ScenarioClock(),
        )
        rows: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        goal_initial: str | None = None
        with session:
            for message in scenario["messages"]:
                text = str(message["text"])
                original_retrieval = None
                if message.get("control_id"):
                    original_retrieval = rag.retrieve(
                        text,
                        family=chat_config.FAMILY,
                        raw_k=chat_config.RAW_K,
                        top_k=chat_config.TOP_K,
                    )
                turn = session.ask(text)
                turns.append(turn.to_dict())
                snapshot = session.memory.snapshot()
                if goal_initial is None:
                    goal_initial = snapshot.goal
                if message.get("control_id"):
                    assert original_retrieval is not None
                    original_id = original_retrieval.get("retrieval_id")
                    if isinstance(original_id, str):
                        try:
                            rag.discard_retrieval(original_id)
                        except Exception:
                            pass
                    rewrite_retrieval = session.last_retrieval or {}
                    original_evidence = original_retrieval.get("evidence", [])
                    rewrite_evidence = rewrite_retrieval.get("evidence", [])
                    expected = message["expected_chunk_id"]
                    original_rank = next(
                        (
                            item.get("rank")
                            for item in original_evidence
                            if item.get("chunk_id") == expected
                        ),
                        None,
                    )
                    rewrite_rank = next(
                        (
                            item.get("rank")
                            for item in rewrite_evidence
                            if item.get("chunk_id") == expected
                        ),
                        None,
                    )
                    rows.append(
                        {
                            "control_id": message["control_id"],
                            "message_index": message["index"],
                            "original_question": text,
                            "rewrite_query": session.last_rewritten.search_query
                            if session.last_rewritten
                            else text,
                            "expected_chunk_id": expected,
                            "original_rank": original_rank,
                            "rewrite_rank": rewrite_rank,
                            "original_top5": [
                                item.get("chunk_id") for item in original_evidence[:5]
                            ],
                            "rewrite_top5": [
                                item.get("chunk_id") for item in rewrite_evidence[:5]
                            ],
                            "sources": list(turn.sources),
                        }
                    )
            final_snapshot = session.memory.snapshot()
        metrics = scenario_metrics(rows)
        answers = [turn for turn in turns]
        with_sources = [turn for turn in answers if turn.get("sources")]
        non_abstained = [turn for turn in answers if not turn.get("abstained")]
        source_coverage = len(with_sources) / len(answers) if answers else 0.0
        answered_source_coverage = (
            len([turn for turn in non_abstained if turn.get("sources")])
            / len(non_abstained)
            if non_abstained
            else 0.0
        )
        unsupported = sum(len(turn.get("rejected_quotes", [])) for turn in answers)
        errors = [turn for turn in answers if turn.get("error")]
        # Проверка, что источники взяты из rewrite retrieval, а не из истории.
        for row in rows:
            allowed = set(row.get("rewrite_top5", []))
            for source in row.get("sources", []):
                if source.get("chunk_id") not in allowed:
                    raise ScenarioError(
                        f"{row['control_id']}: source {source.get('chunk_id')} "
                        "не входит в rewrite retrieval"
                    )
        result = {
            "scenario_id": scenario_id,
            "run_id": run_id,
            "scenario_sha256": _sha256(path),
            "messages": len(scenario["messages"]),
            "history_messages": len(session.history),
            "control_count": len(controls),
            "goal_initial": goal_initial,
            "goal_final": final_snapshot.goal,
            "goal_retained_at_15": (
                " ".join((goal_initial or "").casefold().split())
                == " ".join((final_snapshot.goal or "").casefold().split())
                and bool(goal_initial)
            ),
            "memory_final": final_snapshot.to_dict(),
            "source_coverage": round(source_coverage, 6),
            "answered_source_coverage": round(answered_source_coverage, 6),
            "abstentions": sum(1 for turn in answers if turn.get("abstained")),
            "errors": len(errors),
            "unsupported_quote_count": unsupported,
            "metrics": metrics,
            "turns": turns,
        }
        result["status"] = (
            "ok"
            if result["errors"] == 0
            and result["control_count"] == 5
            and result["goal_retained_at_15"]
            and result["answered_source_coverage"] == 1.0
            else "attention"
        )
        return result
    finally:
        if own_memory:
            memory_client.close()
        if own_rag:
            rag.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day25 offline scenarios")
    parser.add_argument("--scenario", type=Path, action="append", required=True)
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--out-dir", type=Path, default=chat_config.RESULTS_DIR)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    all_results = []
    for path in args.scenario:
        result = run_scenario(path, run_id=args.run_id)
        out = args.out_dir / f"{result['scenario_id']}_{args.run_id}.json"
        if out.exists():
            print(f"ERROR: {out} уже существует", file=sys.stderr)
            return 2
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        all_results.append(result)
        print(json.dumps({
            "scenario_id": result["scenario_id"],
            "status": result["status"],
            "goal_retained_at_15": result["goal_retained_at_15"],
            "original_hit_count": result["metrics"]["original_hit_count"],
            "rewrite_hit_count": result["metrics"]["rewrite_hit_count"],
            "delta": result["metrics"]["delta"],
            "source_coverage": result["source_coverage"],
            "abstentions": result["abstentions"],
            "errors": result["errors"],
        }, ensure_ascii=False, indent=2))
    summary = {
        "run_id": args.run_id,
        "scenarios": len(all_results),
        "original_hit_count": sum(item["metrics"]["original_hit_count"] for item in all_results),
        "rewrite_hit_count": sum(item["metrics"]["rewrite_hit_count"] for item in all_results),
        "delta": sum(item["metrics"]["delta"] for item in all_results),
        "goal_retained": all(item["goal_retained_at_15"] for item in all_results),
        "source_coverage": round(
            sum(item["source_coverage"] for item in all_results) / len(all_results), 6
        ) if all_results else 0.0,
        "abstentions": sum(item["abstentions"] for item in all_results),
        "errors": sum(item["errors"] for item in all_results),
    }
    out = args.out_dir / f"scenario_summary_{args.run_id}.json"
    if out.exists():
        print(f"ERROR: {out} уже существует", file=sys.stderr)
        return 2
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if all(item["status"] == "ok" for item in all_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
