"""CLI мини-чата Day25."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import chat_config
from answer_presenter import format_turn
from chat_llm import ExtractiveChatLLM
from chat_pipeline import ChatSession
from clients.memory_client import MemoryWorkerClient
from clients.rag_client import RagWorkerClient
from history import DialogueHistory
from query_rewrite import RuleBasedQueryRewriter
from task_memory import TaskMemory


def _run_scenario(path: Path, run_id: str) -> int:
    from scenario_runner import run_scenario

    result = run_scenario(path, run_id=run_id)
    out = chat_config.RESULTS_DIR / f"{result['scenario_id']}_{run_id}.json"
    if out.exists():
        print(f"ERROR: {out} уже существует", file=sys.stderr)
        return 2
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "scenario_id": result["scenario_id"],
        "status": result["status"],
        "metrics": result["metrics"],
        "goal_retained_at_15": result["goal_retained_at_15"],
        "source_coverage": result["source_coverage"],
        "answered_source_coverage": result["answered_source_coverage"],
        "abstentions": result["abstentions"],
        "errors": result["errors"],
    }, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else 1


def _interactive(args) -> int:
    rag = RagWorkerClient(db_path=args.db, threshold_path=args.threshold)
    memory_client = MemoryWorkerClient()
    memory = TaskMemory(memory_client)
    history = DialogueHistory(chat_config.STATE_DIR / "cli_history.jsonl")
    session = ChatSession(
        rag=rag,
        memory=memory,
        history=history,
        rewriter=RuleBasedQueryRewriter(),
        llm=ExtractiveChatLLM(),
    )
    try:
        rag.start()
        rag.health()
        memory_client.health()
        with session:
            print("Day25 mini-chat. Команды: /exit, /json, /debug")
            json_mode = False
            debug = bool(args.debug)
            while True:
                try:
                    text = input("Вы: ").strip()
                except EOFError:
                    break
                if not text:
                    continue
                if text == "/exit":
                    break
                if text == "/json":
                    json_mode = not json_mode
                    print(f"JSON mode: {json_mode}")
                    continue
                if text == "/debug":
                    debug = not debug
                    print(f"Debug mode: {debug}")
                    continue
                turn = session.ask(text)
                if json_mode:
                    print(json.dumps(turn.to_dict(), ensure_ascii=False, indent=2))
                else:
                    print(format_turn(turn, debug=debug))
                print()
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day25 mini-chat with RAG and memory")
    parser.add_argument("--db", type=Path, default=chat_config.TASK21_DB)
    parser.add_argument("--threshold", type=Path, default=chat_config.THRESHOLD_PATH)
    parser.add_argument("--scenario", type=Path)
    parser.add_argument("--run-id", default="cli")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)
    if args.scenario:
        return _run_scenario(args.scenario, args.run_id)
    return _interactive(args)


if __name__ == "__main__":
    raise SystemExit(main())
