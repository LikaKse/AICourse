"""Загрузчики документов."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class DocumentLoadError(RuntimeError):
    pass


@dataclass
class LoadedDocument:
    text: str
    format: str
    metadata: dict = field(default_factory=dict)


def load_markdown(path: Path) -> LoadedDocument:
    return LoadedDocument(text=path.read_text(encoding="utf-8"), format="markdown")


def load_python(path: Path) -> LoadedDocument:
    text = path.read_text(encoding="utf-8")
    return LoadedDocument(text=text, format="python", metadata={"suffix": path.suffix})


def load_text(path: Path) -> LoadedDocument:
    return LoadedDocument(text=path.read_text(encoding="utf-8"), format="text")


def load_pdf(path: Path) -> LoadedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - зависимость обязательна
        raise DocumentLoadError("Для PDF нужен pypdf.") from exc
    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise DocumentLoadError(f"Не удалось прочитать PDF {path.name}: {exc}") from exc
    text = "\n\n".join(pages).strip()
    if not text:
        raise DocumentLoadError(
            f"PDF {path.name} не содержит текстового слоя; OCR не поддерживается."
        )
    return LoadedDocument(
        text=text,
        format="pdf",
        metadata={"pages": pages, "page_count": len(pages)},
    )
