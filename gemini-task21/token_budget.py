"""Единый token budget и разбиение по лимиту E5."""

from __future__ import annotations

import hashlib
from dataclasses import replace

from chunking.base import make_chunk
from models import Chunk, Document
from normalize import sentence_spans


class TokenOverflowError(RuntimeError):
    pass


class TokenBudget:
    def __init__(
        self,
        tokenizer,
        budget: int = 508,
        hard_limit: int = 512,
        max_chars: int = 1000,
    ) -> None:
        if budget <= 0 or budget > hard_limit:
            raise ValueError("token budget должен быть в диапазоне 1..512")
        if max_chars <= 0:
            raise ValueError("max_chars должен быть > 0")
        self.tokenizer = tokenizer
        self.budget = budget
        self.hard_limit = hard_limit
        self.max_chars = max_chars

    def embedding_text(self, chunk: Chunk) -> str:
        header = chunk.context_header.strip()
        prefix = "passage: "
        if header:
            return f"{prefix}{header}\n\n{chunk.text}"
        return prefix + chunk.text

    def text_for_slice(self, chunk: Chunk, text: str) -> str:
        header = chunk.context_header.strip()
        prefix = "passage: "
        if header:
            return f"{prefix}{header}\n\n{text}"
        return prefix + text

    def count(self, text: str) -> int:
        return int(self.tokenizer.count_tokens(text))

    def _semantic_units(self, document: Document, start: int, end: int, chunk: Chunk) -> list[tuple[int, int]]:
        units: list[tuple[int, int]] = []
        if document.structure:
            for span in document.structure.sentences:
                a, b = max(start, span.start), min(end, span.end)
                if b > a:
                    units.append((a, b))
        if not units:
            # Для кода/таблиц/списков режем по строкам, сохраняя непустые строки.
            cursor = start
            for line in document.text[start:end].splitlines(keepends=True):
                a, b = cursor, cursor + len(line)
                if document.text[a:b].strip():
                    units.append((a, b))
                cursor = b
        # Убираем вложенность/пересечения, оставляя непересекающиеся единицы.
        units.sort()
        clean: list[tuple[int, int]] = []
        for a, b in units:
            if not clean or a >= clean[-1][1]:
                clean.append((a, b))
            elif b > clean[-1][1]:
                clean[-1] = (clean[-1][0], b)
        # Добавляем промежутки (заголовки, отступы), чтобы не потерять текст
        # при разбиении по предложениям.
        covered: list[tuple[int, int]] = []
        cursor = start
        for a, b in clean:
            if a > cursor:
                covered.append((cursor, a))
            covered.append((a, b))
            cursor = b
        if cursor < end:
            covered.append((cursor, end))
        covered = [item for item in covered if item[1] > item[0]]
        # Хвостовой whitespace (обычно финальный \n) не должен стать отдельным
        # whitespace-only чанком; приклеиваем его к предыдущей единице.
        if len(covered) > 1 and not document.text[covered[-1][0]:covered[-1][1]].strip():
            covered[-2] = (covered[-2][0], covered[-1][1])
            covered.pop()
        return covered or [(start, end)]

    def _char_fallback(self, document: Document, chunk: Chunk, start: int, end: int) -> list[tuple[int, int]]:
        if end - start <= self.max_chars:
            return [(start, end)]
        if end - start <= 1:
            raise TokenOverflowError(
                f"Невозможно уложить фрагмент {chunk.chunk_id} в {self.max_chars} символов"
            )
        best = min(start + self.max_chars, end)
        # Если хвост состоит только из whitespace, сдвигаем границу влево,
        # чтобы последний непробельный символ остался в хвосте.
        if not document.text[best:end].strip():
            tail = end
            while tail > start and document.text[tail - 1:tail].isspace():
                tail -= 1
            if tail > start:
                best = min(best, max(start + 1, tail - 1))
                if best <= start:
                    best = start + 1
        # Не разрываем слово, если рядом есть пробел/перевод строки.
        window_start = max(start + 1, best - 80)
        for pos in range(best, window_start - 1, -1):
            if document.text[pos - 1:pos].isspace():
                best = pos
                break
        if best <= start:
            best = min(start + self.max_chars, end)
        if best >= end:
            return [(start, end)]
        first = (start, best)
        rest = self._char_fallback(document, chunk, best, end)
        return self._avoid_whitespace_only_tail(document, [first, *rest])

    def _avoid_whitespace_only_tail(
        self, document: Document, parts: list[tuple[int, int]]
    ) -> list[tuple[int, int]]:
        """Не оставляет финальный whitespace-only фрагмент.

        Хвостовой перевод строки — часть документа, но отдельный чанк из одного
        пробела/перевода строки бесполезен. Переносим границу на один символ
        влево, чтобы хвост содержал последний непробельный символ.
        """
        if len(parts) < 2:
            return parts
        a, b = parts[-1]
        if document.text[a:b].strip():
            return parts
        pa, pb = parts[-2]
        if (b - pa) <= self.max_chars:
            return [*parts[:-2], (pa, b)]
        k = pb - 1
        while k > pa + 1 and document.text[k - 1:k].isspace():
            k -= 1
        if k > pa + 1:
            return [*parts[:-2], (pa, k), (k, b)]
        return parts

    def _token_fallback(self, document: Document, chunk: Chunk, start: int, end: int) -> list[tuple[int, int]]:
        """Ищет максимальный префикс, который помещается в бюджет, по границе символа."""
        if end - start <= 1:
            raise TokenOverflowError(
                f"Невозможно уложить фрагмент {chunk.chunk_id} в {self.budget} токенов"
            )
        lo, hi = start + 1, end
        best = start
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = self.text_for_slice(chunk, document.text[start:mid])
            if self.count(candidate) <= self.budget:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        if best <= start:
            raise TokenOverflowError(
                f"Даже минимальный префикс {chunk.chunk_id} превышает token budget"
            )
        if best >= end:
            # Защита от вырожденного бинарного поиска: не возвращаем переполненный
            # диапазон и не рекурсируем в пустой остаток.
            if self.count(self.text_for_slice(chunk, document.text[start:end])) > self.budget:
                raise TokenOverflowError(
                    f"Фрагмент {chunk.chunk_id} не помещается в token budget"
                )
            return [(start, end)]
        first = (start, best)
        rest = self._token_fallback(document, chunk, best, end)
        return [first, *rest]

    def _split_range(self, document: Document, chunk: Chunk, start: int, end: int) -> list[tuple[int, int, str]]:
        full_text = document.text[start:end]
        if not full_text.strip():
            return []
        if (
            self.count(self.text_for_slice(chunk, full_text)) <= self.budget
            and len(full_text) <= self.max_chars
        ):
            return [(start, end, "")]

        units = self._semantic_units(document, start, end, chunk)
        if len(units) <= 1 and units and units[0] == (start, end):
            if len(full_text) > self.max_chars:
                parts = self._char_fallback(document, chunk, start, end)
                out: list[tuple[int, int, str]] = []
                for a, b in parts:
                    nested = self._split_range(document, chunk, a, b)
                    out.extend(
                        (x, y, reason or "token_limit_char_fallback")
                        for x, y, reason in nested
                    )
                return out
            parts = self._token_fallback(document, chunk, start, end)
            return [(a, b, "token_limit_char_fallback") for a, b in parts]

        pieces: list[tuple[int, int, str]] = []
        current_start, current_end = units[0]
        for a, b in units[1:]:
            candidate = document.text[current_start:b]
            if (
                self.count(self.text_for_slice(chunk, candidate)) > self.budget
                or len(candidate) > self.max_chars
            ) and current_end > current_start:
                pieces.extend(self._split_range(document, chunk, current_start, current_end))
                current_start, current_end = a, b
            else:
                current_end = b
        pieces.extend(self._split_range(document, chunk, current_start, current_end))
        if len(pieces) == 1 and pieces[0][:2] == (start, end):
            if len(full_text) > self.max_chars:
                parts = self._char_fallback(document, chunk, start, end)
                out = []
                for a, b in parts:
                    nested = self._split_range(document, chunk, a, b)
                    out.extend(
                        (x, y, reason or "token_limit_char_fallback")
                        for x, y, reason in nested
                    )
                return out
            parts = self._token_fallback(document, chunk, start, end)
            return [(a, b, "token_limit_char_fallback") for a, b in parts]
        return [(a, b, reason or "token_limit_semantic") for a, b, reason in pieces]

    def _new_chunk(
        self,
        document: Document,
        chunk: Chunk,
        *,
        ordinal: int,
        text: str,
        start: int,
        end: int,
        is_continuation: bool,
        split_reason: str,
        parent_chunk_id: str = "",
    ) -> Chunk:
        result = make_chunk(
            document,
            strategy=chunk.strategy,
            ordinal=ordinal,
            text=text,
            char_start=start,
            char_end=end,
            section_path=chunk.section_path,
            section=chunk.section,
            chunk_type=chunk.chunk_type,
            context_header=chunk.context_header,
            overlap_prev=0,
            is_continuation=is_continuation,
            forced_split=bool(split_reason),
            split_reason=split_reason,
            parent_block_id=chunk.parent_block_id,
            parent_chunk_id=parent_chunk_id,
            token_limit_adjusted=bool(split_reason),
            metadata=dict(chunk.metadata),
        )
        result.token_count = self.count(self.embedding_text(result))
        result.token_limit = self.budget
        result.embedding_text_sha256 = hashlib.sha256(
            self.embedding_text(result).encode("utf-8")
        ).hexdigest()
        return result

    def apply(self, chunks: list[Chunk], documents: dict[str, Document]) -> list[Chunk]:
        result: list[Chunk] = []
        by_doc: dict[str, list[Chunk]] = {}
        for chunk in chunks:
            by_doc.setdefault(chunk.document_id, []).append(chunk)
        for document_id, doc_chunks in by_doc.items():
            document = documents[document_id]
            ordinal = 0
            for chunk in sorted(doc_chunks, key=lambda item: (item.char_start, item.ordinal)):
                pieces = self._split_range(document, chunk, chunk.char_start, chunk.char_end)
                if not pieces:
                    continue
                for index, (start, end, reason) in enumerate(pieces):
                    ordinal += 1
                    text = document.text[start:end]
                    is_cont = chunk.is_continuation or index > 0
                    parent_id = chunk.chunk_id if reason else ""
                    final = self._new_chunk(
                        document,
                        chunk,
                        ordinal=ordinal,
                        text=text,
                        start=start,
                        end=end,
                        is_continuation=is_cont,
                        split_reason=reason,
                        parent_chunk_id=parent_id,
                    )
                    if final.token_count > self.budget:
                        raise TokenOverflowError(
                            f"Чанк {final.chunk_id} превышает token budget: "
                            f"{final.token_count} > {self.budget} "
                            f"(hard limit {self.hard_limit})"
                        )
                    result.append(final)
        return result
