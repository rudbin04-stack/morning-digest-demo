import io
import json
import urllib.error

import pytest

import run
from digest import store
from digest.llm import LLMError, build_payload, write_digest
from digest.render import render_template
from digest.telegram import TelegramError, send_message
from tests.test_validate import GOOD

BAD = GOOD.replace("на 1,6 дня", "на 2,5 дня")


class FakeWriter:
    """Подменяет модель: отдаёт заранее заданные ответы по очереди."""
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, system, user):
        self.prompts.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


# --- формат шаблонной сводки ---

def test_template_format(report):
    text = render_template(report)
    lines = text.splitlines()
    assert lines[0] == "Сводка за 25.12.2026 · товаров 12, требуют внимания 7"
    assert lines[-1] == "✅ Без замечаний: 5"
    assert text.index("🔴 Срочно") < text.index("🟡 Сегодня") < text.index("👀 Присмотреть")
    assert sum(1 for line in lines if line.startswith("• ")) == 7
    assert all("→" in line for line in lines if line.startswith("• "))
    assert len(text) < 1500
    assert "PLED-FLIS" not in text


def test_template_without_signals(make_report):
    text = render_template(make_report([(10, 10000, 1000, 300)] * 3))
    assert "Сигналов нет" in text


# --- модель + проверка ---

def test_mock_mode_uses_template(report):
    result = write_digest(report, None)
    assert result.source == "template" and result.text == render_template(report)


def test_valid_llm_text_is_used(report):
    result = write_digest(report, FakeWriter(GOOD))
    assert result.source == "llm" and result.text == GOOD and len(result.attempts) == 1


def test_one_retry_with_errors_in_prompt(report):
    writer = FakeWriter(BAD, GOOD)
    result = write_digest(report, writer)
    assert result.source == "llm" and result.text == GOOD
    assert result.attempts[0]["errors"] == ["число 2,5 не найдено в данных (SVECHA-AROMA)"]
    assert "число 2,5 не найдено" in writer.prompts[1]


def test_two_failures_fall_back_to_template(report):
    writer = FakeWriter(BAD, BAD, GOOD)
    result = write_digest(report, writer)
    assert result.source == "template" and result.text == render_template(report)
    assert len(result.attempts) == 2 and len(writer.answers) == 1  # третьего запроса нет


def test_api_failure_falls_back_to_template(report):
    result = write_digest(report, FakeWriter(LLMError("нет связи с API")))
    assert result.source == "template" and "нет связи" in result.fallback_reason


def test_payload_has_only_flagged_products(report):
    payload = json.loads(build_payload(report))
    skus = [i["sku"] for b in payload["blocks"] for i in b["items"]]
    assert len(skus) == 7 and "PLED-FLIS" not in skus
    assert [b["title"] for b in payload["blocks"]] == ["🔴 Срочно", "🟡 Сегодня", "👀 Присмотреть"]


# --- хранение ---

def test_store_is_idempotent(report, tmp_path):
    result = write_digest(report, None)
    folder = store.save(str(tmp_path), report, result, "mock", None)
    first = (folder / "signals.json").read_text(encoding="utf-8")
    store.save(str(tmp_path), report, result, "mock", None)
    assert (folder / "signals.json").read_text(encoding="utf-8") == first
    assert sorted(p.name for p in folder.iterdir()) == ["digest.txt", "run.json", "signals.json"]
    assert folder.name == "2026-12-25"


def test_store_remembers_sending(report, tmp_path):
    result = write_digest(report, None)
    assert store.already_sent(str(tmp_path), report.day) is None
    store.save(str(tmp_path), report, result, "mock", "2026-12-26T08:00:00")
    assert store.already_sent(str(tmp_path), report.day) == "2026-12-26T08:00:00"


# --- Telegram (без сети) ---

class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_send_message_request():
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data)
        return FakeResponse(json.dumps({"ok": True, "result": {"message_id": 42}}).encode())

    assert send_message("TOKEN", "-100", "текст", opener=opener) == 42
    assert seen["url"] == "https://api.telegram.org/botTOKEN/sendMessage"
    assert seen["body"] == {"chat_id": "-100", "text": "текст"}


def test_send_message_error_hides_token():
    def opener(request, timeout):
        body = io.BytesIO(json.dumps({"ok": False, "description": "chat not found"}).encode())
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, body)

    with pytest.raises(TelegramError) as error:
        send_message("SECRET-TOKEN", "-100", "текст", opener=opener)
    assert "chat not found" in str(error.value) and "SECRET-TOKEN" not in str(error.value)


# --- запуск целиком ---

def test_dry_run_end_to_end(tmp_path, capsys, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("в dry-run сети быть не должно")

    monkeypatch.setattr("digest.telegram.urllib.request.urlopen", no_network)
    code = run.main(["--dry-run", "--mode", "mock", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Сводка за 25.12.2026" in out and "dry-run" in out
    assert (tmp_path / "2026-12-25" / "digest.txt").exists()


def test_second_send_same_day_is_skipped(tmp_path, capsys, monkeypatch):
    calls = []
    monkeypatch.setenv("BOT_TOKEN", "T")
    monkeypatch.setenv("CHAT_ID", "1")
    monkeypatch.setattr(run, "send_message", lambda token, chat, text: calls.append(text) or 1)
    args = ["--mode", "mock", "--out", str(tmp_path)]
    assert run.main(args) == 0
    assert run.main(args) == 0
    assert len(calls) == 1
    assert "уже отправлено" in capsys.readouterr().out
    assert run.main(args + ["--force"]) == 0
    assert len(calls) == 2
