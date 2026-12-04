"""Тестовый worker, который завершается до ответа."""

import sys


def main() -> int:
    sys.stdin.readline()
    return 7


if __name__ == "__main__":
    raise SystemExit(main())
