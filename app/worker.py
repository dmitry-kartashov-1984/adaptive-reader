"""CLI-воркер очереди уведомлений (transactional outbox).

Запуск:
    python -m app.worker --once            # один проход (по умолчанию)
    python -m app.worker --loop            # постоянный опрос
    python -m app.worker --once --limit 10 # ограничить размер пакета
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from typing import Any

from .database import get_engine, get_session_factory
from .services.observability import prune_sli_buckets
from .services.outbox import process_queue, queue_stats

logger = logging.getLogger(__name__)


def run_once(limit: int | None = None, *, prune: bool = True) -> dict[str, Any]:
    """Один проход воркера: обработка пакета событий и очистка старых SLI-бакетов."""

    summary: dict[str, Any]
    with get_session_factory()() as session:
        summary = dict(process_queue(session, limit=limit))
        if prune:
            summary["pruned_buckets"] = prune_sli_buckets(session)
        summary["queue"] = queue_stats(session)
    return summary


def run_loop(interval: float, limit: int | None = None, max_iterations: int | None = None) -> None:
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        summary = run_once(limit=limit)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        iterations += 1
        if max_iterations is not None and iterations >= max_iterations:
            break
        time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Воркер очереди уведомлений Adaptive Reader")
    parser.add_argument("--once", action="store_true", help="Один проход и выход (по умолчанию)")
    parser.add_argument("--loop", action="store_true", help="Работать в цикле")
    parser.add_argument("--interval", type=float, default=5.0, help="Пауза между проходами, сек")
    parser.add_argument("--limit", type=int, default=None, help="Размер пакета событий")
    parser.add_argument(
        "--max-iterations", type=int, default=None, help="Остановиться после N проходов"
    )
    parser.add_argument("--no-prune", action="store_true", help="Не чистить старые SLI-бакеты")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    get_engine()

    if args.loop:
        run_loop(args.interval, limit=args.limit, max_iterations=args.max_iterations)
    else:
        summary = run_once(limit=args.limit, prune=not args.no_prune)
        print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
