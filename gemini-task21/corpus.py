"""Загрузка корпуса и manifest."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from loaders import load_document
from models import Document, stable_hash
from normalize import normalize_text
from structure import parse_document

import config


class CorpusError(RuntimeError):
    pass


def load_manifest(path: Path = config.CORPUS_MANIFEST) -> dict:
    if not path.is_file():
        raise CorpusError(f"Нет manifest корпуса: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("documents"):
        raise CorpusError("manifest не содержит документов")
    return data


def corpus_hash(manifest: dict) -> str:
    payload = [
        [doc["origin"], doc["sha256"], doc["format"]]
        for doc in sorted(manifest["documents"], key=lambda item: item["origin"])
    ]
    return stable_hash(payload)


def load_documents(manifest: dict | None = None, limit: int | None = None) -> list[Document]:
    manifest = manifest or load_manifest()
    documents: list[Document] = []
    for item in manifest["documents"][:limit] if limit else manifest["documents"]:
        path = config.CORPUS_DIR / item["corpus_path"]
        if not path.is_file():
            raise CorpusError(f"Нет файла корпуса: {path}")
        loaded = load_document(path, item["format"])
        raw = loaded.text
        text = normalize_text(raw)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        document_id = "doc_" + hashlib.sha256(
            f"{item['origin']}\0{digest}".encode("utf-8")
        ).hexdigest()[:16]
        document = Document(
            document_id=document_id,
            source=item["origin"],
            corpus_path=item["corpus_path"],
            title=item["title"],
            format=item["format"],
            text=text,
            raw_text=raw,
            sha256=digest,
            char_count=len(text),
            word_count=len(text.split()),
            nonblank_lines=sum(1 for line in text.splitlines() if line.strip()),
            metadata={"manifest_sha256": item["sha256"], **loaded.metadata},
        )
        document.structure = parse_document(document)
        documents.append(document)
    return documents
