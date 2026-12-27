"""Отправка сводки через Telegram Bot API. Только стандартная библиотека."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class TelegramError(RuntimeError):
    pass


def send_message(token: str, chat_id: str, text: str, opener=urllib.request.urlopen) -> int:
    """Возвращает message_id. Токен в тексты ошибок не попадает."""
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener(request, timeout=15) as response:
            body = json.load(response)
    except urllib.error.HTTPError as e:
        try:
            description = json.load(e).get("description", "")
        except ValueError:
            description = ""
        raise TelegramError(f"Telegram отклонил сообщение: {e.code} {description}".strip()) from None
    except urllib.error.URLError as e:
        raise TelegramError(f"нет связи с Telegram: {e.reason}") from None
    if not body.get("ok"):
        raise TelegramError(f"Telegram отклонил сообщение: {body.get('description', 'без описания')}")
    return body["result"]["message_id"]
