"""Smoke-test окружения и реального CPU-эмбеддинга E5."""

from __future__ import annotations

import argparse
import platform
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from embeddings import E5Embedder, validate_vectors  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test Дня 21")
    parser.add_argument("--offline", action="store_true", help="не обращаться к сети")
    parser.add_argument("--embed-sample", action="store_true", default=True)
    parser.add_argument("--no-embed", action="store_true")
    args = parser.parse_args(argv)
    if args.no_embed:
        args.embed_sample = False

    print(f"python={platform.python_version()} machine={platform.machine()}")
    if sys.version_info[:2] != (3, 12):
        print("ERROR: нужен Python 3.12")
        return 1
    if platform.machine() != "x86_64":
        print("ERROR: ожидается x86_64")
        return 1

    import torch
    import numpy
    import transformers
    import sentence_transformers
    import tokenizers
    import huggingface_hub
    import scipy
    import sklearn

    print(f"torch={torch.__version__}")
    print(f"numpy={numpy.__version__}")
    print(f"transformers={transformers.__version__}")
    print(f"sentence-transformers={sentence_transformers.__version__}")
    print(f"tokenizers={tokenizers.__version__}")
    print(f"huggingface-hub={huggingface_hub.__version__}")
    print(f"scipy={scipy.__version__}")
    print(f"scikit-learn={sklearn.__version__}")

    bridge = torch.tensor([1.0, 2.0]).numpy()
    print(f"torch->numpy={bridge.tolist()}")
    if bridge.tolist() != [1.0, 2.0]:
        print("ERROR: torch->numpy bridge")
        return 1

    if not args.embed_sample:
        print("PASS (без реального embedding)")
        return 0

    try:
        embedder = E5Embedder(local_files_only=args.offline)
    except Exception as exc:
        print(f"ERROR: модель не загрузилась: {exc}")
        return 1

    texts = ["passage: Проверка русского текста.", "passage: A short English smoke test."]
    manual = embedder.embed_texts(texts)
    validate_vectors(manual, expected_dim=384)
    print(f"manual shape={manual.shape} norms={np.linalg.norm(manual, axis=1).round(6).tolist()}")

    encoded = embedder.tokenizer(
        texts,
        add_special_tokens=True,
        truncation=False,
        max_length=None,
        padding=True,
        return_tensors="pt",
    )
    lengths = encoded["attention_mask"].sum(dim=1).tolist()
    for text, length in zip(texts, lengths):
        checked = embedder.count_tokens(text)
        print(f"token_count={checked} attention_mask.sum={int(length)}")
        if checked != int(length):
            print("ERROR: token_count != attention_mask.sum()")
            return 1

    try:
        from sentence_transformers import SentenceTransformer

        st = SentenceTransformer(
            config.MODEL_NAME,
            revision=config.MODEL_REVISION,
            cache_folder=str(config.CACHE_DIR),
            local_files_only=args.offline,
            device="cpu",
        )
        ref = st.encode(
            texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        for idx in range(len(texts)):
            cosine = float(np.dot(manual[idx], ref[idx]))
            print(f"sbert cosine[{idx}]={cosine:.8f}")
            if cosine < 0.999:
                print("ERROR: manual path и SentenceTransformer расходятся")
                return 1
    except Exception as exc:
        print(f"ERROR: cross-check SentenceTransformer не выполнен: {exc}")
        return 1

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
