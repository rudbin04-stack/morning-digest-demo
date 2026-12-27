import pytest

from digest.data import DataError, load_rows
from digest.signals import TODAY, URGENT, WATCH


def codes(report, sku="TEST-SKU"):
    item = next(i for i in report.items if i.sku == sku)
    return {s.code: s.severity for s in item.signals}


# --- тестовая таблица: все заложенные ситуации найдены, лишнего нет ---

def test_sample_table_attention_list(report):
    found = {i.sku: i.severity for i in report.attention}
    assert found == {
        "SVECHA-AROMA": URGENT,      # остатка на 1,6 дня
        "ZERKALO-STOL": URGENT,      # закончился, реклама идёт
        "ORGANIZER-BOX": URGENT,     # реклама 40% выручки
        "POLOTENCE-NABOR": TODAY,    # остатка на 4,9 дня
        "KOVRIK-VANNA": TODAY,       # заказы упали на 59%
        "DOZATOR-MYLO": TODAY,       # реклама 29% и день без заказов
        "KORZINA-BELIE": WATCH,      # пограничный: 14,6% при пороге 15%
    }
    assert len(report.ok) == 5


def test_sample_table_numbers(report):
    by_sku = {i.sku: i.metrics for i in report.items}
    assert by_sku["SVECHA-AROMA"]["cover_days"] == 1.6
    assert by_sku["ORGANIZER-BOX"]["ad_share_pct"] == 40.3
    assert by_sku["KORZINA-BELIE"]["ad_share_pct"] == 14.6
    assert codes(report, "KOVRIK-VANNA") == {"ORDERS_DROP": TODAY}
    assert codes(report, "DOZATOR-MYLO") == {"AD_SHARE_HIGH": TODAY, "AD_NO_ORDERS": TODAY}


def test_order_urgent_first_then_by_revenue(report):
    skus = [i.sku for i in report.attention]
    assert skus[:3] == ["SVECHA-AROMA", "ZERKALO-STOL", "ORGANIZER-BOX"]
    assert skus[-1] == "KORZINA-BELIE"


# --- правила по отдельности ---

def test_healthy_item_has_no_signals(make_report):
    assert codes(make_report([(10, 10000, 1000, 300)] * 3)) == {}


@pytest.mark.parametrize("ad, expected", [
    (1300, {}),                               # 13%: норма
    (1400, {"AD_SHARE_NEAR": WATCH}),         # 14%: рядом с порогом
    (1500, {"AD_SHARE_NEAR": WATCH}),         # ровно 15%: порог не превышен
    (1600, {"AD_SHARE_HIGH": TODAY}),         # 16%
    (3100, {"AD_SHARE_HIGH": URGENT}),        # 31%
])
def test_ad_share_thresholds(make_report, ad, expected):
    assert codes(make_report([(10, 10000, ad, 300)] * 3)) == expected


@pytest.mark.parametrize("stock, expected", [
    (100, {}),                                # на 10 дней
    (75, {"STOCK_NEAR": WATCH}),              # на 7,5 дня
    (60, {"STOCK_LOW": TODAY}),               # на 6 дней
    (20, {"STOCK_LOW": URGENT}),              # на 2 дня
    (0, {"OUT_OF_STOCK": URGENT}),
])
def test_stock_thresholds(make_report, stock, expected):
    assert codes(make_report([(10, 10000, 0, stock)] * 3)) == expected


def test_low_stock_with_ads_advises_to_slow_ads(make_report):
    report = make_report([(10, 10000, 500, 20)] * 3)
    assert "Рекламу (500 ₽ в день) притормозить" in report.items[0].signals[0].action


def test_orders_drop(make_report):
    report = make_report([(20, 20000, 0, 500), (20, 20000, 0, 500), (10, 10000, 0, 500)])
    assert codes(report) == {"ORDERS_DROP": TODAY}
    assert report.items[0].signals[0].facts["drop_pct"] == 50.0


def test_small_drop_is_not_a_signal(make_report):
    assert codes(make_report([(20, 20000, 0, 500), (20, 20000, 0, 500), (14, 14000, 0, 500)])) == {}


def test_drop_on_tiny_volumes_is_noise(make_report):
    # 3 -> 1 заказ: падение 67%, но на таких объёмах это случайность
    assert codes(make_report([(3, 3000, 0, 500), (3, 3000, 0, 500), (1, 1000, 0, 500)])) == {}


def test_zero_orders_without_ads_is_a_drop(make_report):
    assert codes(make_report([(10, 10000, 0, 500), (10, 10000, 0, 500), (0, 0, 0, 500)])) == {"ORDERS_DROP": TODAY}


def test_out_of_stock_does_not_duplicate_no_orders(make_report):
    report = make_report([(10, 10000, 300, 10), (10, 10000, 300, 0), (0, 0, 300, 0)])
    assert codes(report) == {"OUT_OF_STOCK": URGENT}
    assert "Выключить рекламу" in report.items[0].signals[0].action


def test_single_day_table_works(make_report):
    assert codes(make_report([(10, 10000, 2000, 300)])) == {"AD_SHARE_HIGH": TODAY}


# --- чтение таблицы ---

def write_csv(tmp_path, text):
    path = tmp_path / "t.csv"
    path.write_text(text, encoding="utf-8-sig")
    return str(path)


def test_csv_with_bom_and_decimal_comma(tmp_path):
    rows = load_rows(write_csv(tmp_path, 'DATE,SKU,ЗАКАЗЫ,ВЫРУЧКА,РЕКЛАМА,ОСТАТОК\n2026-01-01,A-B,2,"1500,50",0,7\n'))
    assert rows[0].revenue == 1500.5 and rows[0].stock == 7


@pytest.mark.parametrize("text, message", [
    ("DATE,SKU,ЗАКАЗЫ,ВЫРУЧКА\n2026-01-01,A-B,1,1\n", "нет колонок"),
    ("DATE,SKU,ЗАКАЗЫ,ВЫРУЧКА,РЕКЛАМА,ОСТАТОК\n01.01.2026,A-B,1,1,1,1\n", "дата"),
    ("DATE,SKU,ЗАКАЗЫ,ВЫРУЧКА,РЕКЛАМА,ОСТАТОК\n2026-01-01,A-B,много,1,1,1\n", "не число"),
    ("DATE,SKU,ЗАКАЗЫ,ВЫРУЧКА,РЕКЛАМА,ОСТАТОК\n2026-01-01,A-B,1,1,1,1\n2026-01-01,A-B,1,1,1,1\n", "повтор"),
])
def test_bad_table_is_rejected(tmp_path, text, message):
    with pytest.raises(DataError, match=message):
        load_rows(write_csv(tmp_path, text))
