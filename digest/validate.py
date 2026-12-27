"""Проверка текста сводки против посчитанных сигналов.

Что ловит: чужой или выдуманный SKU, пропущенный срочный товар, число,
которого нет в данных этого товара. Чего не ловит: неудачный тон и плохой совет
при верных цифрах, поэтому действия (action) тоже задаёт код, а не модель.
"""
from __future__ import annotations

import re

from .signals import TODAY, Report

MAX_CHARS = 1500
SKU_LIKE = re.compile(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+(?![A-Za-z0-9-])")
NUMBER = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")
SPACES = re.compile(r"[ \u00a0\u202f]")


def _parse(token: str) -> tuple[float, int]:
    clean = SPACES.sub("", token).replace(",", ".")
    decimals = len(clean.split(".")[1]) if "." in clean else 0
    return float(clean), decimals


def _allowed(token: str, allowed: list[float]) -> bool:
    value, decimals = _parse(token)
    return any(abs(round(a, decimals) - value) < 1e-9 for a in allowed)


def _number_ok(token: str, allowed: list[float]) -> bool:
    if _allowed(token, allowed):
        return True
    # "8 350" может быть и 8350, и двумя числами подряд
    parts = SPACES.split(token)
    return len(parts) > 1 and all(_allowed(p, allowed) for p in parts)


def _global_numbers(report: Report) -> list[float]:
    values = [len(report.items), len(report.attention), len(report.ok), report.days]
    values += [report.count(s) for s in (1, 2, 3)]
    for section in report.rules.values():
        values += [v for v in section.values() if isinstance(v, (int, float))]
    return [float(v) for v in values]


def validate(text: str, report: Report) -> list[str]:
    """Возвращает список ошибок; пустой список значит, что текст можно отправлять."""
    errors: list[str] = []
    if not text.strip():
        return ["пустой текст"]
    if len(text) > MAX_CHARS:
        errors.append(f"текст длиннее {MAX_CHARS} знаков: {len(text)}")

    flagged = {i.sku: i for i in report.attention}
    known = {i.sku for i in report.items}
    global_numbers = _global_numbers(report)
    y, m, d = report.day.split("-")
    dates = (f"{d}.{m}.{y}", report.day, f"{d}.{m}")
    mentioned: set[str] = set()

    for line in text.splitlines():
        found = set(SKU_LIKE.findall(line)) | {s for s in known if _has_sku(line, s)}
        line_skus = []
        for sku in sorted(found):
            if sku not in known:
                errors.append(f"SKU {sku} нет в таблице")
            elif sku not in flagged:
                errors.append(f"{sku} упомянут, хотя сигналов по нему нет")
            else:
                line_skus.append(sku)
        mentioned.update(line_skus)

        allowed = list(global_numbers)
        for sku in line_skus:
            allowed += flagged[sku].numbers()

        rest = line
        for sku in sorted(found, key=len, reverse=True):
            rest = rest.replace(sku, " ")
        for stamp in dates:
            rest = rest.replace(stamp, " ")
        for token in NUMBER.findall(rest):
            if not _number_ok(token, allowed):
                where = ", ".join(line_skus) or "строка без SKU"
                errors.append(f"число {token} не найдено в данных ({where})")

    for sku, item in flagged.items():
        if item.severity <= TODAY and sku not in mentioned:
            errors.append(f"пропущен товар {sku} с сигналом")
    return errors


def _has_sku(line: str, sku: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9-]){re.escape(sku)}(?![A-Za-z0-9-])", line) is not None
