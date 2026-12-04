"""Mini-chat pipeline: history + task memory + rewrite + RAG + sources."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable

import chat_config
from chat_llm import ChatLLM, ExtractiveChatLLM
from clients.rag_client import RagWorkerClient
from history import DialogueHistory
from models25 import ChatTurn, RewrittenQuery, TaskMemorySnapshot
from query_rewrite import RuleBasedQueryRewriter
from task_memory import TaskMemory


class ChatError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_context(evidence: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for item in evidence:
        blocks.append(
            "\n".join(
                [
                    f"[S{item['rank']}]",
                    f"source: {item['source']}",
                    f"section: {item['section']}",
                    f"lines: {item['line_start']}-{item['line_end']}",
                    "",
                    str(item["text"]),
                ]
            )
        )
    return "\n\n".join(blocks)


def build_prompt(
    *,
    question: str,
    evidence: list[dict[str, Any]],
    history_text: str,
    memory: TaskMemorySnapshot,
) -> str:
    context = build_context(evidence) if evidence else "(контекст не найден)"
    return (
        "Ты — mini-chat ассистент. Отвечай только по RAG-контексту. "
        "История и task memory нужны для понимания ссылок, но НЕ являются источниками.\n"
        "Верни строгий JSON: "
        '{"answer":"...", "abstained":false, "quotes":[{"text":"...", "source_label":"S1"}]}\n'
        "Если в RAG-контексте нет ответа, верни abstained=true, пустые quotes и отказ.\n\n"
        f"[TASK MEMORY]\n{memory.rendered or '(пусто)'}\n\n"
        f"[DIALOGUE HISTORY]\n{history_text or '(пусто)'}\n\n"
        f"[RAG CONTEXT]\n{context}\n\n"
        f"[CURRENT QUESTION]\n{question}\n\nОтвет:"
    )


def parse_chat_response(text: str) -> tuple[str, bool, list[dict[str, str]]]:
    try:
        payload = json.loads((text or "").strip())
    except json.JSONDecodeError as exc:
        raise ChatError(f"ответ не JSON: {exc.msg}") from exc
    if not isinstance(payload, dict) or set(payload) != {"answer", "abstained", "quotes"}:
        raise ChatError("ответ должен содержать answer, abstained, quotes")
    answer = payload.get("answer")
    abstained = payload.get("abstained")
    quotes = payload.get("quotes")
    if not isinstance(answer, str) or not answer.strip():
        raise ChatError("пустой answer")
    if type(abstained) is not bool:
        raise ChatError("abstained должен быть bool")
    if not isinstance(quotes, list):
        raise ChatError("quotes должен быть списком")
    normalized: list[dict[str, str]] = []
    for quote in quotes:
        if not isinstance(quote, dict) or set(quote) != {"text", "source_label"}:
            raise ChatError("quote должен содержать только text/source_label")
        if not isinstance(quote["text"], str) or not quote["text"].strip():
            raise ChatError("пустая цитата")
        if not isinstance(quote["source_label"], str):
            raise ChatError("source_label должен быть строкой")
        normalized.append({"text": quote["text"], "source_label": quote["source_label"]})
    return answer, abstained, normalized


class ChatSession:
    def __init__(
        self,
        *,
        rag: RagWorkerClient,
        memory: TaskMemory,
        history: DialogueHistory | None = None,
        rewriter: RuleBasedQueryRewriter | None = None,
        llm: ChatLLM | None = None,
        clock: Callable[[], str] = _utc_now,
    ) -> None:
        self.rag = rag
        self.memory = memory
        self.history = history or DialogueHistory()
        self.rewriter = rewriter or RuleBasedQueryRewriter()
        self.llm = llm or ExtractiveChatLLM()
        self.clock = clock
        self.last_rewritten: RewrittenQuery | None = None
        self.last_retrieval: dict[str, Any] | None = None
        self._session_no = 0

    def _abstain(
        self,
        *,
        question: str,
        reason: str,
        rewritten: RewrittenQuery | None,
        memory: TaskMemorySnapshot,
        error: str | None = None,
        gate: dict[str, Any] | None = None,
    ) -> ChatTurn:
        turn = ChatTurn(
            question=question,
            answer=chat_config.REFUSAL_TEMPLATE,
            abstained=True,
            abstention_reason=reason,
            rewritten=rewritten,
            memory=memory,
            error=error,
            gate=gate or {},
        )
        self.history.add("assistant", turn.answer)
        return turn

    def ask(self, question: str) -> ChatTurn:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("question не должен быть пустым")
        question = question.strip()
        prior = list(self.history.messages)
        self._session_no += 1
        message_no = len(self.history.messages) + 1
        timestamp = self.clock()
        try:
            memory = self.memory.update_from_message(
                question,
                assistant_text=self.history.last_assistant_text(),
                message_no=message_no,
                timestamp=timestamp,
            )
        except Exception as exc:
            return self._abstain(
                question=question,
                reason="memory_error",
                rewritten=None,
                memory=TaskMemorySnapshot(),
                error=f"{type(exc).__name__}: {exc}",
            )
        rewritten = self.rewriter.rewrite(question, prior, memory)
        self.last_rewritten = rewritten
        self.history.add("user", question)
        try:
            retrieval = self.rag.retrieve(
                rewritten.search_query,
                family=chat_config.FAMILY,
                raw_k=chat_config.RAW_K,
                top_k=chat_config.TOP_K,
            )
        except Exception as exc:
            return self._abstain(
                question=question,
                reason="retrieval_error",
                rewritten=rewritten,
                memory=memory,
                error=f"{type(exc).__name__}: {exc}",
            )
        self.last_retrieval = retrieval
        retrieval_id = retrieval.get("retrieval_id")
        evidence = retrieval.get("evidence", [])
        gate = retrieval.get("gate", {})
        if not gate.get("passed"):
            if isinstance(retrieval_id, str):
                try:
                    self.rag.discard_retrieval(retrieval_id)
                except Exception:
                    pass
            return self._abstain(
                question=question,
                reason="insufficient_relevance",
                rewritten=rewritten,
                memory=memory,
                gate=gate,
            )
        if not evidence:
            if isinstance(retrieval_id, str):
                try:
                    self.rag.discard_retrieval(retrieval_id)
                except Exception:
                    pass
            return self._abstain(
                question=question,
                reason="no_evidence",
                rewritten=rewritten,
                memory=memory,
                gate=gate,
            )
        prompt = build_prompt(
            question=question,
            evidence=evidence,
            history_text=self.history.render(limit=chat_config.HISTORY_WINDOW),
            memory=memory,
        )
        try:
            raw_answer = self.llm.generate(prompt, question=rewritten.search_query)
            answer, abstained, quotes = parse_chat_response(raw_answer)
        except Exception as exc:
            try:
                self.rag.discard_retrieval(retrieval_id)
            except Exception:
                pass
            return self._abstain(
                question=question,
                reason="llm_error",
                rewritten=rewritten,
                memory=memory,
                error=f"{type(exc).__name__}: {exc}",
                gate=gate,
            )
        if abstained:
            try:
                self.rag.discard_retrieval(retrieval_id)
            except Exception:
                pass
            turn = ChatTurn(
                question=question,
                answer=answer if "не знаю" in answer.casefold() else chat_config.REFUSAL_TEMPLATE,
                abstained=True,
                abstention_reason="model_abstained",
                rewritten=rewritten,
                retrieval_id=retrieval_id,
                memory=memory,
                gate=gate,
            )
            self.history.add("assistant", turn.answer)
            return turn
        if not quotes:
            try:
                self.rag.discard_retrieval(retrieval_id)
            except Exception:
                pass
            return self._abstain(
                question=question,
                reason="no_quotes",
                rewritten=rewritten,
                memory=memory,
                gate=gate,
            )
        try:
            validated = self.rag.validate_answer(
                retrieval_id=retrieval_id,
                question_id=f"chat-{message_no}",
                answer=answer,
                quotes=quotes,
            )
        except Exception as exc:
            return self._abstain(
                question=question,
                reason="validation_error",
                rewritten=rewritten,
                memory=memory,
                error=f"{type(exc).__name__}: {exc}",
                gate=gate,
            )
        turn = ChatTurn(
            question=question,
            answer=answer,
            sources=list(validated.get("sources", [])),
            quotes=list(validated.get("quotes", [])),
            rejected_quotes=list(validated.get("rejected_quotes", [])),
            claims=list(validated.get("claims", [])),
            abstained=False,
            rewritten=rewritten,
            retrieval_id=retrieval_id,
            memory=memory,
            gate=gate,
            validation=dict(validated.get("validation", {})),
        )
        self.history.add("assistant", turn.answer)
        return turn

    def close(self) -> None:
        self.memory.close()
        self.rag.close()

    def __enter__(self) -> "ChatSession":
        self.memory.open()
        self.rag.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
