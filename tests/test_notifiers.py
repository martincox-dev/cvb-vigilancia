from __future__ import annotations

import os
import unittest

from cvb_vigilance.config import NotifierConfig, load_config
from cvb_vigilance.notifiers import TelegramNotifier, build_notifiers


class NotifierTests(unittest.TestCase):
    def test_build_telegram_notifier(self) -> None:
        notifiers = build_notifiers(
            [
                NotifierConfig(
                    type="telegram",
                    bot_token="token",
                    chat_id="-100123",
                )
            ]
        )
        self.assertEqual(len(notifiers), 1)
        self.assertIsInstance(notifiers[0], TelegramNotifier)

    def test_load_config_resolves_env_placeholders(self) -> None:
        old_token = os.environ.get("TELEGRAM_BOT_TOKEN")
        old_chat = os.environ.get("TELEGRAM_CHAT_ID")
        os.environ["TELEGRAM_BOT_TOKEN"] = "token-from-env"
        os.environ["TELEGRAM_CHAT_ID"] = "-100fromenv"
        try:
            config = load_config("config/system.bunny.json.example")
        finally:
            if old_token is None:
                os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            else:
                os.environ["TELEGRAM_BOT_TOKEN"] = old_token
            if old_chat is None:
                os.environ.pop("TELEGRAM_CHAT_ID", None)
            else:
                os.environ["TELEGRAM_CHAT_ID"] = old_chat
        self.assertEqual(config.notifiers[0].bot_token, "token-from-env")
        self.assertEqual(config.notifiers[0].chat_id, "-100fromenv")


if __name__ == "__main__":
    unittest.main()
