"""Разбор документов на блоки и структурные span'ы."""

from __future__ import annotations

import ast
import re
from dataclasses import replace

from models import Block, Document, DocumentStructure, Span, stable_hash
from normalize import LineIndex, sentence_spans

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
SETEXT = re.compile(r"^(=+|-+)\s*$")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TABLE_SEPARATOR = re.compile(r"^\s*\|?[\s:|\-]+\|?\s*$")
FENCE = re.compile(r"^\s*(```+|~~~+)\s*([A-Za-z0-9_+-]*)\s*$")


def _line_offsets(text: str) -> list[int]:
    starts = [0]
    for idx, char in enumerate(text):
        if char == "\n":
            starts.append(idx + 1)
    return starts


def _slice(lines: list[str], starts: list[int], start_line: int, end_line: int) -> tuple[int, int, str]:
    start = starts[start_line]
    end = starts[end_line] + len(lines[end_line])
    return start, end, "\n".join(lines[start_line:end_line + 1])


def _block_id(document_id: str, kind: str, start: int, end: int) -> str:
    return f"blk_{stable_hash([document_id, kind, start, end])[:16]}"


def _span(document_id: str, kind: str, start: int, end: int, anchor_start: int, anchor_end: int, **metadata) -> Span:
    return Span(
        span_id=f"sp_{stable_hash([document_id, kind, start, end])[:16]}",
        kind=kind,
        start=start,
        end=end,
        anchor_start=anchor_start,
        anchor_end=anchor_end,
        metadata=metadata,
    )


def _make_block(
    document_id: str,
    kind: str,
    text: str,
    start: int,
    end: int,
    line_start: int,
    line_end: int,
    path: tuple[str, ...],
    *,
    heading_level: int = 0,
    atomic: bool = False,
    metadata: dict | None = None,
) -> Block:
    return Block(
        block_id=_block_id(document_id, kind, start, end),
        kind=kind,
        text=text,
        char_start=start,
        char_end=end,
        line_start=line_start,
        line_end=line_end,
        section_path=path,
        heading_level=heading_level,
        atomic=atomic,
        metadata=metadata or {},
    )


def _add_sentences(spans: list[Span], document_id: str, text: str, start: int, end: int) -> None:
    for a, b in sentence_spans(text, start, end):
        spans.append(_span(document_id, "sentence", a, b, a, b))


def parse_markdown(document: Document) -> DocumentStructure:
    text = document.text
    lines = text.split("\n")
    starts = _line_offsets(text)
    blocks: list[Block] = []
    headings: list[Span] = []
    sentences: list[Span] = []
    tables: list[Span] = []
    lists: list[Span] = []
    code: list[Span] = []
    heading_stack: list[tuple[int, str]] = []
    path: tuple[str, ...] = ()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        fence = FENCE.match(line)
        if fence:
            marker = fence.group(1)[0]
            j = i + 1
            while j < n and not lines[j].strip().startswith(marker * 3):
                j += 1
            j = min(j, n - 1)
            start, end, body = _slice(lines, starts, i, j)
            block = _make_block(
                document.document_id,
                "code",
                body,
                start,
                end,
                i + 1,
                j + 1,
                path,
                atomic=True,
                metadata={"language": fence.group(2), "fence": marker * 3},
            )
            blocks.append(block)
            code.append(_span(document.document_id, "code", start, end, start, starts[i] + len(line), language=fence.group(2)))
            i = j + 1
            continue

        heading = HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            block_start, block_end, body = _slice(lines, starts, i, i)
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            path = tuple(item[1] for item in heading_stack)
            block = _make_block(
                document.document_id,
                "heading",
                body,
                block_start,
                block_end,
                i + 1,
                i + 1,
                path,
                heading_level=level,
                atomic=True,
                metadata={"title": title},
            )
            blocks.append(block)
            headings.append(
                _span(
                    document.document_id,
                    "heading",
                    block_start,
                    block_end,
                    block_start,
                    block_end,
                    level=level,
                    title=title,
                    path=list(path),
                )
            )
            i += 1
            continue

        # Setext heading
        if i + 1 < n and SETEXT.match(lines[i + 1]) and stripped:
            level = 1 if lines[i + 1].strip().startswith("=") else 2
            title = stripped
            block_start, block_end, body = _slice(lines, starts, i, i + 1)
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            path = tuple(item[1] for item in heading_stack)
            blocks.append(
                _make_block(
                    document.document_id,
                    "heading",
                    body,
                    block_start,
                    block_end,
                    i + 1,
                    i + 2,
                    path,
                    heading_level=level,
                    atomic=True,
                    metadata={"title": title},
                )
            )
            headings.append(
                _span(
                    document.document_id,
                    "heading",
                    block_start,
                    block_end,
                    block_start,
                    starts[i] + len(line),
                    level=level,
                    title=title,
                    path=list(path),
                )
            )
            i += 2
            continue

        # Markdown table
        if "|" in line and i + 1 < n and TABLE_SEPARATOR.match(lines[i + 1]) and "-" in lines[i + 1]:
            j = i + 2
            while j < n and "|" in lines[j] and lines[j].strip():
                j += 1
            start, end, body = _slice(lines, starts, i, j - 1)
            header_end = starts[i] + len(line)
            rows = []
            for row_idx in range(i + 2, j):
                row_start = starts[row_idx]
                rows.append([row_start, row_start + len(lines[row_idx])])
            block = _make_block(
                document.document_id,
                "table",
                body,
                start,
                end,
                i + 1,
                j,
                path,
                atomic=True,
                metadata={
                    "header": line,
                    "header_end": header_end,
                    "rows": rows,
                    "row_count": len(rows),
                },
            )
            blocks.append(block)
            tables.append(_span(document.document_id, "table", start, end, start, header_end, rows=len(rows)))
            i = j
            continue

        # List
        if LIST_ITEM.match(line):
            item_starts = [i]
            j = i + 1
            while j < n:
                if LIST_ITEM.match(lines[j]):
                    item_starts.append(j)
                    j += 1
                    continue
                if lines[j].strip() and (lines[j].startswith("  ") or lines[j].startswith("\t")):
                    j += 1
                    continue
                if not lines[j].strip() and j + 1 < n and LIST_ITEM.match(lines[j + 1]):
                    j += 1
                    continue
                break
            start, end, body = _slice(lines, starts, i, j - 1)
            items = []
            for idx, item_line in enumerate(item_starts):
                item_end_line = (item_starts[idx + 1] - 1) if idx + 1 < len(item_starts) else (j - 1)
                item_start = starts[item_line]
                item_end = starts[item_end_line] + len(lines[item_end_line])
                items.append([item_start, item_end])
            block = _make_block(
                document.document_id,
                "list",
                body,
                start,
                end,
                i + 1,
                j,
                path,
                atomic=True,
                metadata={"intro_end": starts[i] + len(line), "items": items},
            )
            blocks.append(block)
            lists.append(_span(document.document_id, "list", start, end, start, starts[i] + len(line), items=len(items)))
            i = j
            continue

        # Paragraph / quote
        kind = "quote" if stripped.startswith(">") else "paragraph"
        j = i + 1
        while j < n:
            candidate = lines[j]
            cand_stripped = candidate.strip()
            if not cand_stripped:
                break
            if HEADING.match(candidate) or FENCE.match(candidate) or LIST_ITEM.match(candidate):
                break
            if "|" in candidate and j + 1 < n and TABLE_SEPARATOR.match(lines[j + 1]) and "-" in lines[j + 1]:
                break
            if kind == "quote" and not cand_stripped.startswith(">"):
                break
            j += 1
        start, end, body = _slice(lines, starts, i, j - 1)
        blocks.append(
            _make_block(
                document.document_id,
                kind,
                body,
                start,
                end,
                i + 1,
                j,
                path,
                atomic=False,
            )
        )
        _add_sentences(sentences, document.document_id, text, start, end)
        i = j

    return DocumentStructure(
        blocks=blocks,
        headings=headings,
        sentences=sentences,
        functions=[],
        tables=tables,
        lists=lists,
        code=code,
        line_starts=starts,
    )


def _signature_end(lines: list[str], start_line: int, end_line: int) -> int:
    depth = 0
    for idx in range(start_line, min(end_line + 1, len(lines))):
        line = lines[idx]
        for char in line:
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth = max(0, depth - 1)
            elif char == ":" and depth == 0:
                return idx
    return start_line


def _python_span(document_id: str, node: ast.AST, lines: list[str], starts: list[int], path: tuple[str, ...]) -> Span:
    start_line = getattr(node, "lineno", 1) - 1
    end_line = getattr(node, "end_lineno", start_line + 1) - 1
    start = starts[start_line]
    end = starts[end_line] + len(lines[end_line])
    sig_line = start_line
    for idx in range(start_line, end_line + 1):
        if re.search(r"\b(?:def|class)\b", lines[idx]):
            sig_line = idx
            break
    sig_end_line = _signature_end(lines, sig_line, end_line)
    anchor_start = starts[sig_line]
    anchor_end = starts[sig_end_line] + len(lines[sig_end_line])
    kind = "class" if isinstance(node, ast.ClassDef) else "function"
    return _span(
        document_id,
        kind,
        start,
        end,
        anchor_start,
        anchor_end,
        name=getattr(node, "name", ""),
        path=list(path),
        signature="\n".join(lines[sig_line:sig_end_line + 1]),
    )


def parse_python(document: Document) -> DocumentStructure:
    text = document.text
    lines = text.split("\n")
    starts = _line_offsets(text)
    blocks: list[Block] = []
    functions: list[Span] = []
    code_spans: list[Span] = []
    path = (document.title,)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        start, end = 0, len(text.rstrip("\n"))
        blocks.append(
            _make_block(
                document.document_id,
                "code",
                text[start:end],
                start,
                end,
                1,
                max(1, text.count("\n")),
                path,
                atomic=True,
                metadata={"parse_error": True},
            )
        )
        code_spans.append(_span(document.document_id, "code", start, end, start, min(end, start + 80)))
        return DocumentStructure(
            blocks=blocks,
            headings=[],
            sentences=[],
            functions=[],
            tables=[],
            lists=[],
            code=code_spans,
            line_starts=starts,
        )

    def walk(node: ast.AST, current_path: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                span = _python_span(document.document_id, child, lines, starts, current_path)
                functions.append(span)
                child_path = current_path + (child.name,)
                if isinstance(child, ast.ClassDef):
                    walk(child, child_path)
            elif isinstance(child, (ast.If, ast.For, ast.While, ast.Try, ast.With)):
                walk(child, current_path)

    walk(tree, path)

    top_nodes = list(tree.body)
    i = 0
    while i < len(top_nodes):
        node = top_nodes[i]
        if isinstance(node, ast.Import | ast.ImportFrom):
            j = i + 1
            while j < len(top_nodes) and isinstance(top_nodes[j], ast.Import | ast.ImportFrom):
                j += 1
            start_line = top_nodes[i].lineno - 1
            end_line = top_nodes[j - 1].end_lineno - 1
            start, end, body = _slice(lines, starts, start_line, end_line)
            blocks.append(
                _make_block(
                    document.document_id,
                    "imports",
                    body,
                    start,
                    end,
                    start_line + 1,
                    end_line + 1,
                    path,
                    atomic=True,
                )
            )
            i = j
            continue

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start_line = getattr(node, "lineno", 1) - 1
            if getattr(node, "decorator_list", None):
                start_line = min(item.lineno - 1 for item in node.decorator_list)
            while start_line > 0 and lines[start_line - 1].lstrip().startswith("#"):
                start_line -= 1
            end_line = getattr(node, "end_lineno", start_line + 1) - 1
            start, end, body = _slice(lines, starts, start_line, end_line)
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            child_path = path + (node.name,)
            sig_line = next(
                (idx for idx in range(start_line, end_line + 1) if re.search(r"\b(?:def|class)\b", lines[idx])),
                start_line,
            )
            sig_end_line = _signature_end(lines, sig_line, end_line)
            blocks.append(
                _make_block(
                    document.document_id,
                    kind,
                    body,
                    start,
                    end,
                    start_line + 1,
                    end_line + 1,
                    child_path,
                    atomic=True,
                    metadata={
                        "name": node.name,
                        "signature": "\n".join(lines[sig_line:sig_end_line + 1]),
                        "signature_start": starts[sig_line],
                        "signature_end": starts[sig_end_line] + len(lines[sig_end_line]),
                        "methods": [
                            {
                                "name": item.name,
                                "start": starts[item.lineno - 1],
                                "end": starts[item.end_lineno - 1] + len(lines[item.end_lineno - 1]),
                            }
                            for item in getattr(node, "body", [])
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        ],
                    },
                )
            )
            code_spans.append(
                _span(
                    document.document_id,
                    "code",
                    start,
                    end,
                    starts[sig_line],
                    starts[sig_end_line] + len(lines[sig_end_line]),
                    name=node.name,
                )
            )
            i += 1
            continue

        # Модульный docstring и прочие top-level statements
        start_line = getattr(node, "lineno", 1) - 1
        end_line = getattr(node, "end_lineno", start_line + 1) - 1
        start, end, body = _slice(lines, starts, start_line, end_line)
        kind = "docstring" if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) and isinstance(node.value.value, str) else "module"
        blocks.append(
            _make_block(
                document.document_id,
                kind,
                body,
                start,
                end,
                start_line + 1,
                end_line + 1,
                path,
                atomic=True,
            )
        )
        i += 1

    return DocumentStructure(
        blocks=blocks,
        headings=[],
        sentences=[],
        functions=functions,
        tables=[],
        lists=[],
        code=code_spans,
        line_starts=starts,
    )


def _text_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 90:
        return False
    if LIST_ITEM.match(line):
        return False
    if re.match(r"^\d+(?:\.\d+)*[.)]?\s+\S", stripped) and len(stripped) < 80:
        return True
    if stripped.endswith((".", "!", "?", ":", ";", ",")):
        return False
    return stripped.isupper() or (stripped[0].isupper() and len(stripped.split()) <= 10)


def parse_text(document: Document) -> DocumentStructure:
    text = document.text
    lines = text.split("\n")
    starts = _line_offsets(text)
    blocks: list[Block] = []
    headings: list[Span] = []
    sentences: list[Span] = []
    tables: list[Span] = []
    lists: list[Span] = []
    path: tuple[str, ...] = ()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if _text_heading(line) and i + 1 < n and not lines[i + 1].strip():
            start, end, body = _slice(lines, starts, i, i)
            path = (line.strip(),)
            blocks.append(
                _make_block(
                    document.document_id, "heading", body, start, end, i + 1, i + 1, path,
                    heading_level=1, atomic=True, metadata={"title": line.strip()},
                )
            )
            headings.append(
                _span(document.document_id, "heading", start, end, start, end, level=1, title=line.strip(), path=list(path))
            )
            i += 1
            continue
        if LIST_ITEM.match(line):
            j = i + 1
            while j < n and (LIST_ITEM.match(lines[j]) or (lines[j].strip() and lines[j].startswith((" ", "\t")))):
                j += 1
            start, end, body = _slice(lines, starts, i, j - 1)
            blocks.append(_make_block(document.document_id, "list", body, start, end, i + 1, j, path, atomic=True))
            lists.append(_span(document.document_id, "list", start, end, start, starts[i] + len(line)))
            i = j
            continue
        j = i + 1
        while j < n and lines[j].strip() and not (LIST_ITEM.match(lines[j]) or _text_heading(lines[j])):
            j += 1
        start, end, body = _slice(lines, starts, i, j - 1)
        blocks.append(_make_block(document.document_id, "paragraph", body, start, end, i + 1, j, path, atomic=False))
        _add_sentences(sentences, document.document_id, text, start, end)
        i = j
    return DocumentStructure(
        blocks=blocks,
        headings=headings,
        sentences=sentences,
        functions=[],
        tables=tables,
        lists=lists,
        code=[],
        line_starts=starts,
    )


def parse_pdf(document: Document) -> DocumentStructure:
    pages: list[str] = document.metadata.get("pages", [])
    text = document.text
    starts = _line_offsets(text)
    blocks: list[Block] = []
    sentences: list[Span] = []
    cursor = 0
    for page_no, page_text in enumerate(pages, 1):
        page_text = page_text or ""
        start = cursor
        end = start + len(page_text)
        if page_text.strip():
            blocks.append(
                _make_block(
                    document.document_id,
                    "pdf_page",
                    page_text,
                    start,
                    end,
                    LineIndex.from_text(text).line_for_char(start),
                    LineIndex.from_text(text).line_for_char(max(start, end - 1)),
                    (f"Page {page_no}",),
                    atomic=False,
                    metadata={"page": page_no},
                )
            )
            _add_sentences(sentences, document.document_id, text, start, end)
        cursor = end + 2
    if not blocks and text.strip():
        blocks.append(
            _make_block(document.document_id, "paragraph", text, 0, len(text), 1, max(1, text.count("\n")), (document.title,), atomic=False)
        )
        _add_sentences(sentences, document.document_id, text, 0, len(text))
    return DocumentStructure(
        blocks=blocks,
        headings=[],
        sentences=sentences,
        functions=[],
        tables=[],
        lists=[],
        code=[],
        line_starts=starts,
    )


def parse_document(document: Document) -> DocumentStructure:
    if document.format == "markdown":
        return parse_markdown(document)
    if document.format == "python":
        return parse_python(document)
    if document.format == "pdf":
        return parse_pdf(document)
    return parse_text(document)
