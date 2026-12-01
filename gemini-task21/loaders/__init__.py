from loaders.base import (
    DocumentLoadError,
    LoadedDocument,
    load_markdown,
    load_pdf,
    load_python,
    load_text,
)

__all__ = [
    "DocumentLoadError",
    "LoadedDocument",
    "load_markdown",
    "load_pdf",
    "load_python",
    "load_text",
    "load_document",
]


def load_document(path, fmt: str) -> LoadedDocument:
    if fmt == "markdown":
        return load_markdown(path)
    if fmt == "python":
        return load_python(path)
    if fmt == "text":
        return load_text(path)
    if fmt == "pdf":
        return load_pdf(path)
    raise DocumentLoadError(f"Неподдерживаемый формат: {fmt}")
