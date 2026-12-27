"""Чтение таблицы продаж. Формат: DATE, SKU, ЗАКАЗЫ, ВЫРУЧКА, РЕКЛАМА, ОСТАТОК."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date

COLUMNS = ("DATE", "SKU", "ЗАКАЗЫ", "ВЫРУЧКА", "РЕКЛАМА", "ОСТАТОК")


class DataError(ValueError):
    """Таблица не того формата: лучше упасть, чем прислать сводку по мусору."""


@dataclass(frozen=True)
class Row:
    day: date
    sku: str
    orders: int
    revenue: float
    ad: float
    stock: int


def _number(raw: str, column: str, line: int) -> float:
    try:
        value = float(raw.replace(" ", "").replace(",", "."))
    except (ValueError, AttributeError):
        raise DataError(f"строка {line}: в колонке {column} не число: {raw!r}") from None
    if value < 0:
        raise DataError(f"строка {line}: в колонке {column} отрицательное число: {raw!r}")
    return value


def load_rows(path: str) -> list[Row]:
    # utf-8-sig: Excel при сохранении CSV добавляет BOM
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            raise DataError(f"в таблице нет колонок: {', '.join(missing)}")
        rows: list[Row] = []
        seen: set[tuple[date, str]] = set()
        for line, raw in enumerate(reader, start=2):
            raw = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
            if not any(raw.values()):
                continue
            try:
                day = date.fromisoformat(raw["DATE"])
            except ValueError:
                raise DataError(f"строка {line}: дата не в формате ГГГГ-ММ-ДД: {raw['DATE']!r}") from None
            sku = raw["SKU"]
            if not sku:
                raise DataError(f"строка {line}: пустой SKU")
            if (day, sku) in seen:
                raise DataError(f"строка {line}: повтор {sku} за {day}")
            seen.add((day, sku))
            rows.append(Row(
                day=day,
                sku=sku,
                orders=int(_number(raw["ЗАКАЗЫ"], "ЗАКАЗЫ", line)),
                revenue=_number(raw["ВЫРУЧКА"], "ВЫРУЧКА", line),
                ad=_number(raw["РЕКЛАМА"], "РЕКЛАМА", line),
                stock=int(_number(raw["ОСТАТОК"], "ОСТАТОК", line)),
            ))
    if not rows:
        raise DataError("в таблице нет строк с данными")
    return rows
