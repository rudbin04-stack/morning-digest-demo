"""Ступень 1: сигналы считает код. LLM сюда не заходит.

Каждый сигнал несёт три вещи: что не так (text), что сделать (action)
и числа, на которых он основан (facts). По facts потом проверяется текст сводки.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field

from .data import Row

URGENT, TODAY, WATCH = 1, 2, 3
BLOCK_TITLES = {URGENT: "🔴 Срочно", TODAY: "🟡 Сегодня", WATCH: "👀 Присмотреть"}


def load_rules(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def num(value: float) -> str:
    """32 -> '32', 1.6 -> '1,6', 59.0 -> '59'."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}".replace(".", ",")


def _r1(value: float) -> float:
    return round(value, 1)


@dataclass
class Signal:
    code: str
    severity: int
    text: str
    action: str
    facts: dict = field(default_factory=dict)


@dataclass
class Item:
    sku: str
    metrics: dict
    signals: list[Signal] = field(default_factory=list)

    @property
    def severity(self) -> int | None:
        return min((s.severity for s in self.signals), default=None)

    def numbers(self) -> list[float]:
        """Все числа, которые про этот товар можно называть в сводке."""
        values = list(self.metrics.values())
        for s in self.signals:
            values.extend(s.facts.values())
        return [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]


@dataclass
class Report:
    day: str          # ISO-дата последнего дня в таблице
    days: int         # сколько дней в таблице
    items: list[Item]
    rules: dict

    @property
    def attention(self) -> list[Item]:
        flagged = [i for i in self.items if i.signals]
        return sorted(flagged, key=lambda i: (i.severity, -i.metrics["revenue_period"], i.sku))

    @property
    def ok(self) -> list[Item]:
        return [i for i in self.items if not i.signals]

    @property
    def day_ru(self) -> str:
        y, m, d = self.day.split("-")
        return f"{d}.{m}.{y}"

    def count(self, severity: int) -> int:
        return sum(1 for i in self.attention if i.severity == severity)

    def to_dict(self) -> dict:
        return {
            "date": self.day,
            "period_days": self.days,
            "rules": self.rules,
            "total": len(self.items),
            "attention": [
                {
                    "sku": i.sku,
                    "severity": i.severity,
                    "metrics": i.metrics,
                    "signals": [vars(s) for s in i.signals],
                }
                for i in self.attention
            ],
            "ok": [{"sku": i.sku, "metrics": i.metrics} for i in self.ok],
        }


def _metrics(rows: list[Row]) -> dict:
    last, prev = rows[-1], rows[:-1]
    orders_period = sum(r.orders for r in rows)
    revenue_period = sum(r.revenue for r in rows)
    ad_period = sum(r.ad for r in rows)
    avg = orders_period / len(rows)
    return {
        "orders_last": last.orders,
        "orders_avg": _r1(avg),
        "orders_prev_avg": _r1(sum(r.orders for r in prev) / len(prev)) if prev else None,
        "revenue_last": last.revenue,
        "revenue_period": revenue_period,
        "ad_last": last.ad,
        "ad_period": ad_period,
        "ad_share_pct": _r1(100 * ad_period / revenue_period) if revenue_period > 0 else None,
        "stock": last.stock,
        "cover_days": _r1(last.stock / avg) if avg > 0 else None,
    }


def _signals(m: dict, days: int, rules: dict) -> list[Signal]:
    out: list[Signal] = []
    ad, stock, drop, near = rules["ad_share"], rules["stock"], rules["orders_drop"], rules["near"]
    margin = near["margin_pct"] / 100
    ad_running = m["ad_last"] > 0

    # --- остатки ---
    if m["stock"] == 0:
        text = "товар закончился, остаток 0"
        action = "Поставить в ближайшую поставку."
        if ad_running:
            text += f", а реклама тратит {num(m['ad_last'])} ₽ в день"
            action = "Выключить рекламу и поставить товар в ближайшую поставку."
        out.append(Signal("OUT_OF_STOCK", URGENT, text, action,
                          {"stock": 0, "ad_last": m["ad_last"]}))
    elif m["cover_days"] is not None and m["cover_days"] < stock["warn_days"]:
        severity = URGENT if m["cover_days"] < stock["critical_days"] else TODAY
        action = "Заказать поставку сегодня."
        if ad_running:
            action += f" Рекламу ({num(m['ad_last'])} ₽ в день) притормозить, пока товар не приедет."
        out.append(Signal(
            "STOCK_LOW", severity,
            f"остаток {m['stock']} шт., при {num(m['orders_avg'])} зак. в день хватит на {num(m['cover_days'])} дн.",
            action,
            {"stock": m["stock"], "orders_avg": m["orders_avg"], "cover_days": m["cover_days"],
             "warn_days": stock["warn_days"]},
        ))
    elif m["cover_days"] is not None and m["cover_days"] <= stock["warn_days"] * (1 + margin):
        out.append(Signal(
            "STOCK_NEAR", WATCH,
            f"остатка хватит на {num(m['cover_days'])} дн., порог {num(stock['warn_days'])}",
            "Заложить в следующую поставку.",
            {"cover_days": m["cover_days"], "warn_days": stock["warn_days"]},
        ))

    # --- реклама ---
    share = m["ad_share_pct"]
    if share is not None and share > ad["warn_pct"]:
        critical = share > ad["critical_pct"]
        out.append(Signal(
            "AD_SHARE_HIGH", URGENT if critical else TODAY,
            f"реклама съедает {num(share)}% выручки за {days} дн. "
            f"({num(m['ad_period'])} ₽ из {num(m['revenue_period'])} ₽), порог {num(ad['warn_pct'])}%",
            "Остановить кампанию и пересобрать: ставки, фразы, цена." if critical
            else "Снизить ставки и отключить фразы без заказов.",
            {"ad_share_pct": share, "ad_period": m["ad_period"], "revenue_period": m["revenue_period"],
             "warn_pct": ad["warn_pct"]},
        ))
    elif share is not None and share >= ad["warn_pct"] * (1 - margin):
        out.append(Signal(
            "AD_SHARE_NEAR", WATCH,
            f"реклама {num(share)}% выручки, порог {num(ad['warn_pct'])}%",
            "Пока не трогать, посмотреть завтра.",
            {"ad_share_pct": share, "warn_pct": ad["warn_pct"]},
        ))

    # Нулевые заказы при пустом складе объясняет OUT_OF_STOCK, второй сигнал был бы шумом.
    if ad_running and m["orders_last"] == 0 and m["stock"] > 0:
        out.append(Signal(
            "AD_NO_ORDERS", TODAY,
            f"за день на рекламу ушло {num(m['ad_last'])} ₽, заказов 0",
            "Проверить карточку: цена, наличие, позиция в поиске. Рекламу на паузу, пока причина не ясна.",
            {"ad_last": m["ad_last"], "orders_last": 0},
        ))

    # --- просадка заказов ---
    base = m["orders_prev_avg"]
    no_orders_flagged = any(s.code == "AD_NO_ORDERS" for s in out)
    if base is not None and base >= drop["min_base_orders"] and m["stock"] > 0 and not no_orders_flagged:
        fall = _r1(100 * (base - m["orders_last"]) / base)
        if fall >= drop["drop_pct"]:
            out.append(Signal(
                "ORDERS_DROP", TODAY,
                f"заказы упали до {m['orders_last']} с обычных {num(base)} в день (−{num(fall)}%)",
                "Проверить цену, позицию в поиске, новые отзывы и цены конкурентов.",
                {"orders_last": m["orders_last"], "orders_prev_avg": base, "drop_pct": fall},
            ))
    return out


def analyze(rows: list[Row], rules: dict) -> Report:
    days = sorted({r.day for r in rows})
    last_day = days[-1]
    by_sku: dict[str, list[Row]] = {}
    for r in sorted(rows, key=lambda r: r.day):
        by_sku.setdefault(r.sku, []).append(r)
    items = []
    for sku, sku_rows in by_sku.items():
        if sku_rows[-1].day != last_day:
            continue  # товара нет в свежем дне: по старым цифрам сигналить нельзя
        metrics = _metrics(sku_rows)
        items.append(Item(sku, metrics, _signals(metrics, len(sku_rows), rules)))
    return Report(day=last_day.isoformat(), days=len(days), items=items, rules=rules)
