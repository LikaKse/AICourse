"""Список исходных файлов корпуса Дня 21."""

from __future__ import annotations

# (исходный путь в репозитории, путь внутри corpus/, формат)
CORPUS_SOURCES: list[tuple[str, str, str]] = [
    ("gemini-task12/README.md", "docs/README-task12.md", "markdown"),
    (
        "gemini-task12/results/personalization/report.md",
        "docs/report-personalization.md",
        "markdown",
    ),
    ("gemini-task20/README.md", "docs/README-task20.md", "markdown"),
    ("gemini-task17/README.md", "docs/README-task17.md", "markdown"),
    ("gemini-task20/DEMO.md", "docs/DEMO-task20.md", "markdown"),
    ("gemini-task18/DEMO.md", "docs/DEMO-task18.md", "markdown"),
    ("gemini-task20/flow_agent.py", "code/flow_agent.py", "python"),
    ("gemini-task17/mcp_client.py", "code/mcp_client.py", "python"),
    ("gemini-task18/storage.py", "code/storage.py", "python"),
    ("gemini-task20/workspace/context.txt", "text/context.txt", "text"),
]

SAFE_REPLACEMENTS: list[tuple[str, str, str]] = [
    ("gemini-task9/README.md", "docs/README-task9.md", "markdown"),
    ("gemini-task10/README.md", "docs/README-task10.md", "markdown"),
]
