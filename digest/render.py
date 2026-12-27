"""Шаблонная сводка без LLM: режим mock и запасной вариант, если текст модели не прошёл проверку."""
from __future__ import annotations

from .signals import BLOCK_TITLES, Report


def header(report: Report) -> str:
    return (f"Сводка за {report.day_ru} · товаров {len(report.items)}, "
            f"требуют внимания {len(report.attention)}")


def footer(report: Report) -> str:
    return f"✅ Без замечаний: {len(report.ok)}"


def render_template(report: Report) -> str:
    if not report.attention:
        return f"Сводка за {report.day_ru} · товаров {len(report.items)}. Сигналов нет, всё в норме."
    lines = [header(report)]
    for severity, title in BLOCK_TITLES.items():
        block = [i for i in report.attention if i.severity == severity]
        if not block:
            continue
        lines += ["", title]
        for item in block:
            what = "; ".join(s.text for s in item.signals)
            todo = " ".join(dict.fromkeys(s.action for s in item.signals))
            lines.append(f"• {item.sku}: {what} → {todo}")
    lines += ["", footer(report)]
    return "\n".join(lines)
