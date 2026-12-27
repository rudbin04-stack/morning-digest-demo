"""Ступень 2: модель формулирует сводку по готовым сигналам, код проверяет результат.

Схема: запрос -> валидатор -> при ошибках один повтор с их списком -> если снова
ошибки или API недоступен, уходит шаблонная сводка. Менеджер получает сообщение в любом случае.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .render import render_template
from .signals import BLOCK_TITLES, Report
from .validate import validate

PROMPT_VERSION = "v1"
DEFAULT_MODEL = "claude-haiku-5-5"
PROMPTS = Path(__file__).resolve().parent.parent / "prompts"

Writer = Callable[[str, str], str]  # (system, user) -> текст сводки


class LLMError(RuntimeError):
    pass


@dataclass
class DigestResult:
    text: str
    source: str                      # "llm" или "template"
    attempts: list[dict] = field(default_factory=list)
    fallback_reason: str | None = None


def _prompt(name: str) -> str:
    return (PROMPTS / f"{name}.{PROMPT_VERSION}.md").read_text(encoding="utf-8").strip()


def build_payload(report: Report) -> str:
    blocks = []
    for severity, title in BLOCK_TITLES.items():
        items = [
            {
                "sku": i.sku,
                "problems": [{"what": s.text, "action": s.action, "facts": s.facts} for s in i.signals],
            }
            for i in report.attention if i.severity == severity
        ]
        if items:
            blocks.append({"title": title, "items": items})
    payload = {
        "date": report.day_ru,
        "period_days": report.days,
        "total": len(report.items),
        "attention": len(report.attention),
        "ok": len(report.ok),
        "blocks": blocks,
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def anthropic_writer(model: str | None = None) -> Writer:
    """Клиент Anthropic. Ключ SDK берёт из окружения сам (ANTHROPIC_API_KEY)."""
    try:
        import anthropic
    except ImportError:
        raise LLMError("не установлен пакет anthropic: pip install -r requirements.txt") from None
    client = anthropic.Anthropic()
    model = model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL

    def write(system: str, user: str) -> str:
        try:
            response = client.messages.create(
                model=model,
                max_tokens=4000,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.AuthenticationError:
            raise LLMError("ключ ANTHROPIC_API_KEY не принят") from None
        except anthropic.NotFoundError:
            raise LLMError(f"модель {model} не найдена, проверьте ANTHROPIC_MODEL") from None
        except anthropic.RateLimitError:
            raise LLMError("лимит запросов к API исчерпан") from None
        except anthropic.APIStatusError as e:
            raise LLMError(f"API вернул ошибку {e.status_code}") from None
        except anthropic.APIConnectionError:
            raise LLMError("нет связи с API") from None
        if response.stop_reason != "end_turn":
            raise LLMError(f"модель не закончила ответ: {response.stop_reason}")
        return "".join(b.text for b in response.content if b.type == "text").strip()

    return write


def write_digest(report: Report, writer: Writer | None) -> DigestResult:
    """writer=None: режим mock, сразу шаблон."""
    template = render_template(report)
    if writer is None:
        return DigestResult(template, "template", fallback_reason="режим mock")
    if not report.attention:
        return DigestResult(template, "template", fallback_reason="сигналов нет, писать нечего")

    system = _prompt("digest_system")
    payload = build_payload(report)
    user = _prompt("digest_user").replace("{payload}", payload)
    attempts: list[dict] = []
    for _ in range(2):
        try:
            text = writer(system, user)
        except LLMError as e:
            return DigestResult(template, "template", attempts, f"LLM недоступна: {e}")
        errors = validate(text, report)
        attempts.append({"text": text, "errors": errors})
        if not errors:
            return DigestResult(text, "llm", attempts)
        user = (_prompt("digest_retry")
                .replace("{payload}", payload)
                .replace("{previous}", text)
                .replace("{errors}", "\n".join(f"- {e}" for e in errors)))
    return DigestResult(template, "template", attempts, "текст модели дважды не прошёл проверку")
