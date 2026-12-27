"""Валидатор проверяется на сводках, испорченных руками: по одной ошибке на тест."""
from digest.render import render_template
from digest.validate import MAX_CHARS, validate

GOOD = """Сводка за 25.12.2026 · товаров 12, требуют внимания 7

🔴 Срочно
• SVECHA-AROMA: осталось 32 шт., это на 1,6 дня → заказать поставку сегодня, рекламу притормозить
• ZERKALO-STOL: товара нет, а реклама тратит 250 ₽ в день → выключить рекламу, поставить в поставку
• ORGANIZER-BOX: реклама съедает 40,3% выручки → остановить кампанию и пересобрать

🟡 Сегодня
• POLOTENCE-NABOR: остатка на 4,9 дня → заказать поставку
• KOVRIK-VANNA: заказы упали до 8 с 19,5 в день → проверить цену и позицию в поиске
• DOZATOR-MYLO: 350 ₽ на рекламу и 0 заказов → рекламу на паузу, проверить карточку

👀 Присмотреть
• KORZINA-BELIE: реклама 14,6% при пороге 15% → посмотреть завтра

✅ Без замечаний: 5"""


def test_template_always_passes(report):
    assert validate(render_template(report), report) == []


def test_good_llm_style_text_passes(report):
    assert validate(GOOD, report) == []


def test_wrong_number(report):
    errors = validate(GOOD.replace("на 1,6 дня", "на 2,5 дня"), report)
    assert errors == ["число 2,5 не найдено в данных (SVECHA-AROMA)"]


def test_number_taken_from_another_product(report):
    # 40,3% это реклама ORGANIZER-BOX; у KORZINA-BELIE такой цифры нет
    errors = validate(GOOD.replace("реклама 14,6%", "реклама 40,3%"), report)
    assert errors == ["число 40,3 не найдено в данных (KORZINA-BELIE)"]


def test_invented_number_in_advice(report):
    errors = validate(GOOD.replace("заказать поставку сегодня", "заказать 500 шт. сегодня"), report)
    assert errors == ["число 500 не найдено в данных (SVECHA-AROMA)"]


def test_unknown_sku(report):
    errors = validate(GOOD + "\n• PODUSHKA-ORTO: остаток 32 шт.", report)
    assert "SKU PODUSHKA-ORTO нет в таблице" in errors


def test_healthy_product_reported_as_problem(report):
    errors = validate(GOOD + "\n• PLED-FLIS: остаток 282 шт.", report)
    assert "PLED-FLIS упомянут, хотя сигналов по нему нет" in errors


def test_missing_urgent_product(report):
    text = "\n".join(line for line in GOOD.splitlines() if "ZERKALO-STOL" not in line)
    assert validate(text, report) == ["пропущен товар ZERKALO-STOL с сигналом"]


def test_watch_item_may_be_skipped(report):
    text = "\n".join(line for line in GOOD.splitlines() if "KORZINA-BELIE" not in line)
    assert validate(text, report) == []


def test_wrong_totals_in_header(report):
    errors = validate(GOOD.replace("требуют внимания 7", "требуют внимания 9"), report)
    assert errors == ["число 9 не найдено в данных (строка без SKU)"]


def test_rounded_and_grouped_numbers_are_accepted(report):
    text = GOOD.replace("40,3% выручки", "40% выручки (4 800 ₽ из 11 900 ₽)")
    assert validate(text, report) == []


def test_too_long_and_empty(report):
    assert validate("", report) == ["пустой текст"]
    assert any("длиннее" in e for e in validate(GOOD + "\n" + "а" * MAX_CHARS, report))
