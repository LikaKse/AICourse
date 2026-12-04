"""QueryRewriter: контекстный вопрос → самостоятельный поисковый запрос."""

from __future__ import annotations

import re
from typing import Iterable

from models25 import ChatMessage, RewrittenQuery, TaskMemorySnapshot

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_./-]+")
STOPWORDS = {
    "что", "как", "какие", "какой", "какая", "какое", "где", "почему", "при",
    "в", "на", "по", "и", "с", "для", "это", "этот", "эта", "эти", "или",
    "а", "но", "же", "ли", "бы", "из", "от", "до", "за", "над", "под", "о",
    "об", "у", "к", "ко", "не", "ни", "то", "так", "там", "тут", "если",
    "чем", "что-то", "нужно", "можно", "есть", "был", "была", "были",
    "the", "what", "which", "is", "are", "a", "an", "of", "to", "in", "on",
    "and", "or", "for", "with", "how", "why", "where",
}
ANAPHORA = {
    "это", "этот", "эта", "эти", "такой", "такая", "такие", "он", "она",
    "оно", "они", "его", "её", "их", "там", "туда", "тогда", "него", "неё",
    "ним", "ними", "нему", "ней",
}
CONTEXT_PHRASES = ("в проде", "так же", "в этом случае", "по нему", "с ним", "у него")
COMPARATIVES = {"больше", "меньше", "лучше", "хуже"}
LEADING_CONJUNCTIONS = {"а", "и", "но", "тогда", "если"}
DOMAIN_TERMS = {
    "sqlite", "mcp", "filesystem", "toolroute", "flowagent", "multimcpmanager",
    "observationstore", "read_observations", "build_report", "calltoolresult",
    "fetched_at", "observed_at", "relevance", "gate", "production", "rrf",
    "mmr", "bm25", "rag", "chunk", "retrieval", "citation", "claim", "demo",
}
SAFE_INTENT_TERMS = {
    "настройка", "запуск", "ограничения", "структуры", "серверы", "фильтрация",
    "период", "отчёты", "агрегаты", "рост", "объёма", "документов", "индексы",
    "валидный", "результат", "маршрутизация", "production", "поведение",
}
TOPIC_FAMILIES = {
    "filesystem": "filesystem",
    "mcp": "mcp",
    "multimcpmanager": "mcp",
    "calltoolresult": "mcp",
    "mcp-контракты": "mcp",
    "toolroute": "toolrouting",
    "catalog__search": "toolrouting",
    "notes__search": "toolrouting",
    "flowagent": "flow",
    "choose_action": "flow",
    "observationstore": "sqlite",
    "sqlite": "sqlite",
    "read_observations": "sqlite",
    "build_report": "sqlite",
    "fetched_at": "sqlite",
    "observed_at": "sqlite",
    "demo": "demo",
    "--read-only": "filesystem",
    "--confine-roots": "filesystem",
    "filesystem-сервер": "filesystem",
    "2.4.0": "filesystem",
    "20": "mcp",
    "18": "sqlite",
}


def topic_family(term: str) -> str:
    return TOPIC_FAMILIES.get(term.casefold(), "other")


def tokenize(text: str) -> list[str]:
    return [
        item.strip(".,:;!?()[]{}«»\"'").casefold()
        for item in TOKEN_RE.findall(text)
        if item.strip(".,:;!?()[]{}«»\"'")
    ]


def is_technical(token: str) -> bool:
    lowered = token.casefold()
    if lowered in DOMAIN_TERMS:
        return True
    if any(char.isdigit() for char in token):
        return True
    if any(char in token for char in "_./-"):
        return True
    return token.isascii() and any(c.isupper() for c in token) and any(c.islower() for c in token)


def content_tokens(text: str) -> list[str]:
    return [token for token in tokenize(text) if token not in STOPWORDS]


def explicit_topics(text: str) -> list[str]:
    topics: list[str] = []
    seen: set[str] = set()
    for raw in TOKEN_RE.findall(text):
        token = raw.strip(".,:;!?()[]{}«»\"'")
        if not token:
            continue
        lowered = token.casefold()
        if lowered in STOPWORDS:
            continue
        if is_technical(token) or lowered in DOMAIN_TERMS:
            if lowered not in seen:
                seen.add(lowered)
                topics.append(token)
    return topics


def _has_switch(text: str) -> bool:
    lowered = text.casefold()
    return any(
        marker in lowered
        for marker in ("теперь", "ещё про", "еще про", "дальше", "перейд")
    )


def _has_marker(question: str) -> bool:
    tokens = tokenize(question)
    if tokens and tokens[0] in LEADING_CONJUNCTIONS:
        return True
    if any(token in ANAPHORA for token in tokens):
        return True
    lowered = question.casefold()
    if any(phrase in lowered for phrase in CONTEXT_PHRASES):
        return True
    if any(token in COMPARATIVES for token in tokens):
        return True
    if "если" in tokens:
        return True
    if len(tokens) <= 2 and tokens and tokens[0] in {"а", "и", "почему", "как", "что"}:
        return True
    return False


def classify(question: str) -> tuple[str, str]:
    tokens = content_tokens(question)
    marker = _has_marker(question)
    topics = explicit_topics(question)
    if marker:
        if topics:
            return "contextual", "context_marker_with_topic"
        return "unresolved", "context_marker_without_topic"
    if topics:
        return "standalone", "explicit_subject"
    if len(tokens) >= 4 and tokens[0] in {
        "что", "как", "какие", "какой", "почему", "где",
    }:
        return "standalone", "self_contained_question"
    return "unresolved", "no_explicit_subject"


def intent_terms(question: str) -> list[str]:
    lowered = question.casefold()
    terms: list[str] = []
    if "настро" in lowered or "запу" in lowered:
        terms.extend(["настройка", "запуск"])
    if "огранич" in lowered:
        terms.append("ограничения")
    if "структур" in lowered or "связыва" in lowered:
        terms.append("структуры")
    if "сервер" in lowered:
        terms.append("серверы")
    if "фильтр" in lowered:
        terms.append("фильтрация")
    if "период" in lowered:
        terms.append("период")
    if "отчёт" in lowered or "отчет" in lowered:
        terms.extend(["отчёты", "агрегаты"])
    if "больше" in lowered or "рост" in lowered or "масштаб" in lowered:
        terms.extend(["индексы", "observations", "reports", "fetched_at"])
    if "валид" in lowered:
        terms.extend(["валидный", "результат"])
    if "провер" in lowered:
        terms.append("проверка")
    if "накоплен" in lowered:
        terms.append("накопление")
    if "конфликт" in lowered:
        terms.extend(["маршрутизация"])
    if "шаг" in lowered or "выбира" in lowered:
        terms.extend(["выбирает", "следующий", "шаг", "когда", "необходимо"])
    if "прод" in lowered:
        terms.append("production")
    return [term for term in terms if term not in STOPWORDS]


class RuleBasedQueryRewriter:
    """Детерминированный offline rewrite без LLM и без выдумывания фактов."""

    def __init__(self, *, history_limit: int = 12) -> None:
        self.history_limit = history_limit

    def _topic_from_history(
        self,
        history: Iterable[ChatMessage],
        memory: TaskMemorySnapshot | None,
    ) -> tuple[list[str], int, str]:
        messages = list(history)[-self.history_limit :]
        candidates: list[tuple[int, list[str], str]] = []
        for index, message in enumerate(messages):
            if message.role != "user":
                continue
            topics = explicit_topics(message.text)
            if topics:
                candidates.append((index, topics, message.text))
        if candidates:
            # Последняя явная тема важнее: смена темы — это нормальный диалог.
            latest_index, latest_topics, latest_text = candidates[-1]
            latest_topics = list(latest_topics)
            families = {topic_family(term) for term in latest_topics}
            if len(families) > 1 and not _has_switch(latest_text):
                return [], 0, "ambiguous_topics_in_last_message"
            # Antecedent — только последнее явное topic-сообщение.
            # Предыдущие темы не подмешиваются, чтобы не размывать запрос.
            return list(latest_topics), len(messages), ""
        if memory and memory.goal:
            topics = explicit_topics(memory.goal)
            if topics:
                return topics, len(messages), "task_memory_goal"
        return [], len(messages), "no_topic"

    def rewrite(
        self,
        question: str,
        history: Iterable[ChatMessage] = (),
        memory: TaskMemorySnapshot | None = None,
    ) -> RewrittenQuery:
        original = str(question)
        mode, reason = classify(original)
        messages = list(history)
        current_topics = explicit_topics(original)
        topic_terms: list[str] = []
        history_used = 0
        if mode == "standalone":
            return RewrittenQuery(
                original=original,
                search_query=original,
                mode="standalone",
                reason=reason,
                history_turns_used=len(messages[-self.history_limit :]),
                confidence=1.0,
            )
        if mode == "unresolved" and not current_topics:
            topic_terms, history_used, topic_reason = self._topic_from_history(
                messages, memory
            )
            if not topic_terms:
                return RewrittenQuery(
                    original=original,
                    search_query=original,
                    mode="unresolved",
                    reason=topic_reason,
                    history_turns_used=history_used,
                    confidence=0.0,
                )
        if current_topics:
            topic_terms = current_topics
            history_used = len(messages[-self.history_limit :])
        elif not topic_terms:
            topic_terms, history_used, topic_reason = self._topic_from_history(
                messages, memory
            )
            if not topic_terms:
                return RewrittenQuery(
                    original=original,
                    search_query=original,
                    mode="unresolved",
                    reason=topic_reason,
                    history_turns_used=history_used,
                    confidence=0.0,
                )
        intent = intent_terms(original)
        # FlowAgent и choose_action относятся к одной теме; для retrieval
        # конкретный идентификатор choose_action точнее общего имени.
        folded_topics = {term.casefold() for term in topic_terms}
        if "flowagent" in folded_topics and "choose_action" in folded_topics:
            topic_terms = [term for term in topic_terms if term.casefold() != "flowagent"]
        original_tokens = set(tokenize(original))
        added: list[str] = []
        for term in topic_terms + intent:
            if term.casefold() not in original_tokens and term not in added:
                added.append(term)
        search_query = " ".join(topic_terms + intent).strip() or original
        return RewrittenQuery(
            original=original,
            search_query=search_query,
            mode="contextual",
            reason="topic_resolved",
            topic_terms=tuple(topic_terms),
            added_terms=tuple(added),
            history_turns_used=history_used,
            confidence=0.8,
        )
