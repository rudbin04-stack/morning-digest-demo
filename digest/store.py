"""Результат дня лежит в output/<дата>/. Повторный запуск за ту же дату перезаписывает
файлы и помнит, что сводка уже ушла в Telegram, чтобы команда не получила её дважды."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .llm import PROMPT_VERSION, DigestResult
from .signals import Report


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def already_sent(out_dir: str, day: str) -> str | None:
    run = Path(out_dir) / day / "run.json"
    if not run.exists():
        return None
    return json.loads(run.read_text(encoding="utf-8")).get("sent_at")


def save(out_dir: str, report: Report, result: DigestResult, mode: str, sent_at: str | None) -> Path:
    folder = Path(out_dir) / report.day
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "digest.txt").write_text(result.text, encoding="utf-8")
    _write_json(folder / "signals.json", report.to_dict())
    _write_json(folder / "run.json", {
        "date": report.day,
        "mode": mode,
        "source": result.source,
        "fallback_reason": result.fallback_reason,
        "prompt_version": PROMPT_VERSION,
        "attempts": result.attempts,
        "sent_at": sent_at,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    })
    return folder
