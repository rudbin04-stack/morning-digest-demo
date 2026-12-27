from datetime import date, timedelta
from pathlib import Path

import pytest

from digest.data import Row, load_rows
from digest.signals import analyze, load_rules

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def rules():
    return load_rules(str(ROOT / "rules.toml"))


@pytest.fixture(scope="session")
def report(rules):
    """Отчёт по тестовой таблице из репозитория."""
    return analyze(load_rows(str(ROOT / "data" / "sales.csv")), rules)


@pytest.fixture
def make_report(rules):
    """Отчёт по одному товару: days = [(заказы, выручка, реклама, остаток), ...]."""
    def build(days, sku="TEST-SKU"):
        start = date(2026, 1, 1)
        rows = [Row(start + timedelta(days=n), sku, o, r, a, s) for n, (o, r, a, s) in enumerate(days)]
        return analyze(rows, rules)
    return build
