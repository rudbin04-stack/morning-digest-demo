"""Утренняя сводка: таблица продаж -> сигналы -> текст -> Telegram.

    python run.py --dry-run      напечатать сводку, ничего не отправлять
    python run.py                отправить в Telegram
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from digest import store
from digest.data import DataError, load_rows
from digest.llm import LLMError, anthropic_writer, write_digest
from digest.signals import analyze, load_rules
from digest.telegram import TelegramError, send_message

ROOT = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    """Подхватывает .env рядом со скриптом. Уже заданные переменные не трогает."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            if value.strip():
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Утренняя сводка по магазину")
    parser.add_argument("--data", default=str(ROOT / "data" / "sales.csv"))
    parser.add_argument("--rules", default=str(ROOT / "rules.toml"))
    parser.add_argument("--out", default=str(ROOT / "output"))
    parser.add_argument("--mode", choices=("auto", "mock", "llm"), default="auto",
                        help="auto: LLM, если задан ANTHROPIC_API_KEY, иначе шаблон")
    parser.add_argument("--dry-run", action="store_true", help="не отправлять в Telegram")
    parser.add_argument("--force", action="store_true", help="отправить, даже если за эту дату уже отправляли")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    load_env(ROOT / ".env")

    try:
        report = analyze(load_rows(args.data), load_rules(args.rules))
    except (DataError, OSError) as e:
        print(f"Не удалось разобрать таблицу: {e}", file=sys.stderr)
        return 2

    use_llm = args.mode == "llm" or (args.mode == "auto" and bool(os.environ.get("ANTHROPIC_API_KEY")))
    writer = None
    if use_llm:
        try:
            writer = anthropic_writer()
        except LLMError as e:
            print(f"LLM не подключена ({e}), будет шаблонная сводка", file=sys.stderr)
    result = write_digest(report, writer)

    sent_at = store.already_sent(args.out, report.day)
    status = "dry-run, в Telegram не отправлено"
    code = 0
    if not args.dry_run:
        token, chat_id = os.environ.get("BOT_TOKEN"), os.environ.get("CHAT_ID")
        if sent_at and not args.force:
            status = f"за {report.day_ru} уже отправлено ({sent_at}), повтор только с --force"
        elif not token or not chat_id:
            status, code = "не заданы BOT_TOKEN и CHAT_ID, отправка пропущена", 1
        else:
            try:
                send_message(token, chat_id, result.text)
                sent_at = datetime.now().isoformat(timespec="seconds")
                status = "отправлено в Telegram"
            except TelegramError as e:
                status, code = str(e), 1

    folder = store.save(args.out, report, result, "llm" if writer else "mock", sent_at)

    print(result.text)
    print("\n---")
    source = "модель, проверка пройдена" if result.source == "llm" else f"шаблон ({result.fallback_reason})"
    print(f"Текст: {source}")
    for n, attempt in enumerate(result.attempts, 1):
        if attempt["errors"]:
            print(f"Попытка {n} отклонена: " + "; ".join(attempt["errors"]))
    print(f"Сохранено: {folder}")
    print(f"Telegram: {status}")
    return code


if __name__ == "__main__":
    sys.exit(main())
