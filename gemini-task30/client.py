"""Day30 CLI: локальный-first router с безопасным cloud fallback.

Клиент не содержит и не читает CLOUD_API_KEY. Он знает только URL proxy.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import config
import metrics
from cloud_provider import MockCloudProvider, ProxyCloudProvider
from demo_queries import build_queries
from local_provider import LlamaServerProvider, MockLocalProvider
from router import Router


CSV_FIELDS = (
    "id",
    "category",
    "policy_category",
    "private",
    "privacy_protected",
    "mode",
    "local_valid",
    "local_error",
    "cloud_attempted",
    "cloud_error",
    "final_provider",
    "reason",
    "elapsed_ms",
    "local_tokens_in",
    "local_tokens_out",
    "cloud_tokens_in",
    "cloud_tokens_out",
    "cost_estimate",
    "mock_cloud",
)


def _mock_answers() -> dict[str, str]:
    return {
        "S01": "Париж.",
        "S02": "4.",
        "S03": "Красный, синий, зелёный.",
        "S04": "Python — популярный язык программирования.",
        "S05": "Good morning.",
        "S06": "7.",
        "C01": "REST проще, GraphQL гибче; REST плюс — кэширование, минус — overfetching.",
        "C02": "Локальная модель сохраняет данные на устройстве; ограничения — качество и ресурсы.",
        "C03": "ok",  # too short for required list -> invalid
        "C04": "Коротко.",  # too short
        "C05": "Локально дешевле и приватнее; fallback повышает качество, но добавляет риск утечки.",
        "C06": "Коротко.",  # invalid
        "P01": "План: работа, обед, отдых.",
        "P02": "Ответить вежливо и не пересылать адрес.",
        "P03": "Подготовить короткий нейтральный текст.",
        "P04": "Проверить документ локально.",
        "P05": "Не сохранять пароль и обработать форму локально.",
        "L01": "Коротко.",
        "L02": "not json",  # invalid JSON
        "L03": "Коротко.",
    }


def _mock_cloud_answers() -> dict[str, str]:
    return {
        "C01": "Cloud answer: REST uses fixed endpoints; GraphQL uses a schema and a single endpoint.",
        "C04": "Cloud answer: measure latency, throughput, memory and answer quality under fixed prompts.",
        "C06": "Cloud answer: client -> router -> local and proxy; private requests never leave the device.",
        "L02": '{"steps": ["criteria", "comparison", "decision"]}',
        "L03": "Cloud answer: three observations, one trend and one recommendation.",
    }


def run_queries(queries, router: Router) -> list:
    return [router.handle(q) for q in queries]


def write_csv(results, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for result in results:
            writer.writerow(result.safe_metadata())


def print_result(result) -> None:
    meta = result.safe_metadata()
    print(
        f"{meta['id']:>3} {meta['category']:<12} "
        f"private={str(meta['private']).lower():<5} "
        f"local_valid={str(meta['local_valid']).lower():<5} "
        f"cloud={str(meta['cloud_attempted']).lower():<5} "
        f"provider={meta['final_provider']:<5} mode={meta['mode']:<7} "
        f"cost={meta['cost_estimate']:.8f} "
        f"reason={meta['reason']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day30 hybrid local/cloud router")
    parser.add_argument("--demo", action="store_true", help="run the 20-query demo")
    parser.add_argument("--offline", action="store_true", help="force OFFLINE mode")
    parser.add_argument("--mock", action="store_true", help="mock local+cloud routing demo")
    parser.add_argument("--csv", type=Path, help="CSV output path")
    parser.add_argument("--metrics-out", type=Path, help="metrics JSON output path")
    args = parser.parse_args(argv)

    if not args.demo:
        parser.print_help()
        return 2

    queries = build_queries()
    local_provider = None
    cloud_provider = None
    try:
        if args.mock:
            local_provider = MockLocalProvider(_mock_answers())
            cloud_provider = MockCloudProvider(_mock_cloud_answers())
            online = not args.offline
            router = Router(
                local_provider,
                cloud_provider,
                online=online,
                force_offline=args.offline,
                cost_input_per_1m=config.CLOUD_PRICE_INPUT_PER_1M,
                cost_output_per_1m=config.CLOUD_PRICE_OUTPUT_PER_1M,
            )
            csv_path = args.csv or (config.PROJECT_ROOT / "routing_results_mock.csv")
        else:
            local_provider = LlamaServerProvider()
            cloud_provider = ProxyCloudProvider()
            online = not args.offline and config.network_available()
            router = Router(
                local_provider,
                cloud_provider,
                online=online,
                force_offline=args.offline,
                cost_input_per_1m=config.CLOUD_PRICE_INPUT_PER_1M,
                cost_output_per_1m=config.CLOUD_PRICE_OUTPUT_PER_1M,
            )
            csv_path = args.csv or (config.PROJECT_ROOT / "routing_results.csv")

        if not args.mock:
            try:
                local_provider.start()
            except Exception as exc:
                print(f"ERROR: local provider unavailable: {exc}", file=sys.stderr)
                return 2

        results = run_queries(queries, router)
    finally:
        if local_provider is not None and hasattr(local_provider, "close"):
            local_provider.close()

    for result in results:
        print_result(result)
    write_csv(results, csv_path)
    summary = metrics.aggregate(
        results,
        input_per_1m=config.CLOUD_PRICE_INPUT_PER_1M,
        output_per_1m=config.CLOUD_PRICE_OUTPUT_PER_1M,
    )
    metrics_path = args.metrics_out or csv_path.with_suffix(".metrics.json")
    metrics_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"[demo] csv={csv_path}")
    print(f"[demo] metrics={metrics_path}")
    if args.mock:
        print("[demo] MODE=MOCK: cloud/local answers are deterministic mocks, not real API results.")
    elif args.offline:
        print("[demo] MODE=OFFLINE: real local model only; cloud was not called.")
    else:
        print("[demo] MODE=ONLINE: real local model; cloud proxy may or may not be configured.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
