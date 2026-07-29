from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlencode

from .config import NotifierConfig


class Notifier:
    def send(self, text: str) -> None:
        raise NotImplementedError


class StdoutNotifier(Notifier):
    def send(self, text: str) -> None:
        print(text)


@dataclass(slots=True)
class WebhookNotifier(Notifier):
    url: str
    timeout_seconds: int = 5

    def send(self, text: str) -> None:
        payload = json.dumps({"message": text}).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds):
            return


@dataclass(slots=True)
class TelegramNotifier(Notifier):
    bot_token: str
    chat_id: str
    timeout_seconds: int = 5
    parse_mode: str | None = None
    disable_notification: bool = False

    def send(self, text: str) -> None:
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_notification": self.disable_notification,
        }
        if self.parse_mode:
            payload["parse_mode"] = self.parse_mode
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
            data=urlencode(payload).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds):
            return


def build_notifiers(items: list[NotifierConfig]) -> list[Notifier]:
    result: list[Notifier] = []
    for item in items:
        if item.type == "stdout":
            result.append(StdoutNotifier())
        elif item.type == "telegram" and item.bot_token and item.chat_id:
            result.append(
                TelegramNotifier(
                    bot_token=item.bot_token,
                    chat_id=item.chat_id,
                    timeout_seconds=item.timeout_seconds,
                    parse_mode=item.parse_mode,
                    disable_notification=item.disable_notification,
                )
            )
        elif item.type == "webhook" and item.url:
            result.append(WebhookNotifier(url=item.url, timeout_seconds=item.timeout_seconds))
        else:
            raise ValueError(f"Unsupported notifier config: {item}")
    return result
