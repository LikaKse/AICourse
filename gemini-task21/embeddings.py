"""Локальные эмбеддинги E5: tokenizer + AutoModel + mean pooling."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

import config


class EmbeddingError(RuntimeError):
    pass


class EmbeddingModelUnavailable(EmbeddingError):
    pass


class EmbeddingTokenOverflow(EmbeddingError):
    pass


class EmbeddingTokenMismatch(EmbeddingError):
    pass


class EmbeddingValidationError(EmbeddingError):
    pass


class Embedder(Protocol):
    dim: int

    def count_tokens(self, text: str) -> int: ...

    def embed_texts(self, texts: list[str]) -> np.ndarray: ...


class E5Embedder:
    """Production-путь без SentenceTransformer.encode()."""

    def __init__(
        self,
        model_name: str = config.MODEL_NAME,
        revision: str = config.MODEL_REVISION,
        *,
        cache_dir: Path | str | None = config.CACHE_DIR,
        local_files_only: bool = False,
        batch_size: int = config.BATCH_SIZE,
        token_budget: int = config.TOKEN_BUDGET,
        device: str = "cpu",
    ) -> None:
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except ImportError as exc:  # pragma: no cover
            raise EmbeddingModelUnavailable(
                "Нужны torch и transformers. Установите requirements.lock."
            ) from exc
        self.torch = torch
        self.model_name = model_name
        self.revision = revision
        self.batch_size = batch_size
        self.token_budget = token_budget
        self.device = device
        cache = str(cache_dir) if cache_dir else None
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                model_name,
                revision=revision,
                cache_dir=cache,
                local_files_only=local_files_only,
            )
            # Отдельный tokenizer только для подсчёта: model_max_length не 512,
            # чтобы HF не печатал warning на промежуточных кандидатах >512.
            # Совпадение с forward-tokenizer проверяется в _encode_batch.
            self.count_tokenizer = AutoTokenizer.from_pretrained(
                model_name,
                revision=revision,
                cache_dir=cache,
                local_files_only=local_files_only,
            )
            self.count_tokenizer.model_max_length = 10**9
            self.model = AutoModel.from_pretrained(
                model_name,
                revision=revision,
                cache_dir=cache,
                local_files_only=local_files_only,
            )
        except Exception as exc:
            raise EmbeddingModelUnavailable(
                f"Не удалось загрузить {model_name}@{revision}: {exc}. "
                f"Кэш: {cache or 'стандартный Hugging Face cache'}"
            ) from exc
        self.model.eval()
        self.model.to(device)
        if hasattr(self.tokenizer, "model_max_length"):
            self.tokenizer.model_max_length = min(int(self.tokenizer.model_max_length), 512)
        self.dim = int(getattr(self.model.config, "hidden_size", config.EMBEDDING_DIM))
        if self.dim != config.EMBEDDING_DIM:
            raise EmbeddingValidationError(
                f"Ожидалась размерность {config.EMBEDDING_DIM}, получена {self.dim}"
            )

    def count_tokens(self, text: str) -> int:
        encoded = self.count_tokenizer(
            text,
            add_special_tokens=True,
            truncation=False,
            max_length=None,
            padding=False,
            return_attention_mask=False,
        )
        return len(encoded["input_ids"])

    def _forward_token_count(self, text: str) -> int:
        encoded = self.tokenizer(
            text,
            add_special_tokens=True,
            truncation=False,
            max_length=None,
            padding=False,
            return_attention_mask=False,
        )
        return len(encoded["input_ids"])

    def _encode_batch(self, texts: list[str]) -> np.ndarray:
        for text in texts:
            count = self.count_tokens(text)
            if count > self.token_budget:
                raise EmbeddingTokenOverflow(
                    f"embedding_text содержит {count} токенов > {self.token_budget}"
                )
            if self._forward_token_count(text) != count:
                raise EmbeddingTokenMismatch(
                    "count tokenizer и forward tokenizer дают разное число токенов"
                )
        encoded = self.tokenizer(
            texts,
            add_special_tokens=True,
            truncation=False,
            max_length=None,
            padding=True,
            return_tensors="pt",
        )
        lengths = encoded["attention_mask"].sum(dim=1).tolist()
        if int(encoded["input_ids"].shape[1]) > self.token_budget:
            raise EmbeddingTokenOverflow("Padded batch превышает token budget")
        for text, length in zip(texts, lengths):
            if int(length) != self.count_tokens(text):
                raise EmbeddingTokenMismatch(
                    "token_count не совпадает с attention_mask.sum() на пути forward"
                )
        encoded = {key: value.to(self.device) for key, value in encoded.items()}
        with self.torch.inference_mode():
            output = self.model(**encoded)
        hidden = output.last_hidden_state
        mask = encoded["attention_mask"].unsqueeze(-1).float()
        pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
        vectors = self.torch.nn.functional.normalize(pooled, p=2, dim=1)
        return vectors.detach().cpu().numpy().astype(np.float32)

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        batches: list[np.ndarray] = []
        for start in range(0, len(texts), self.batch_size):
            batches.append(self._encode_batch(texts[start:start + self.batch_size]))
        vectors = np.vstack(batches).astype(np.float32)
        validate_vectors(vectors, expected_dim=self.dim)
        return vectors

    def embed_query(self, query: str) -> np.ndarray:
        return self.embed_texts([config.QUERY_PREFIX + query])[0]


def validate_vectors(vectors: np.ndarray, *, expected_dim: int = config.EMBEDDING_DIM) -> None:
    array = np.asarray(vectors)
    if array.ndim != 2:
        raise EmbeddingValidationError(f"Ожидался 2D-массив, получено {array.shape}")
    if array.shape[1] != expected_dim:
        raise EmbeddingValidationError(
            f"Ожидалась размерность {expected_dim}, получено {array.shape[1]}"
        )
    if not np.isfinite(array).all():
        raise EmbeddingValidationError("Эмбеддинги содержат NaN/Inf")
    norms = np.linalg.norm(array, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise EmbeddingValidationError(
            f"Нормы эмбеддингов не близки к 1: min={norms.min():.6f}, max={norms.max():.6f}"
        )
    if np.any(norms < 1e-6):
        raise EmbeddingValidationError("Найден нулевой эмбеддинг")
