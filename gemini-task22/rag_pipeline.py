"""RAG pipeline: no-rag и rag используют один LLM-интерфейс."""

from __future__ import annotations

from models import Question, QuestionResult, RetrievalResult
from prompts import build_request, prompt_sha256
from evaluation import evaluate_generation, classify_error, citation_ok
from llm_client import LLMClient
from retrieval import Retriever


def run_question(
    question: Question,
    *,
    mode: str,
    family: str,
    retriever: Retriever,
    llm: LLMClient,
    top_k: int = 5,
) -> QuestionResult:
    if mode not in {"no-rag", "rag"}:
        raise ValueError(f"Неизвестный mode: {mode}")
    retrieval: RetrievalResult | None = None
    chunks = None
    if mode == "rag":
        retrieval = retriever.retrieve(question, family, top_k=top_k)
        chunks = retrieval.chunks
    request = build_request(question, mode, chunks)
    response = llm.generate(request)
    generation = evaluate_generation(question, response.text, llm_error=response.error)
    result = QuestionResult(
        question_id=question.id,
        question=question.question,
        mode=mode,
        family=("none" if mode == "no-rag" else family),
        prompt=request.user_prompt,
        prompt_sha256=prompt_sha256(request.user_prompt),
        retrieval=retrieval,
        answer=response.text,
        llm=response,
        generation=generation,
        error_category=classify_error(mode=mode, retrieval=retrieval, generation=generation),
        citation_ok=citation_ok(mode, response.text, retrieval),
    )
    return result
