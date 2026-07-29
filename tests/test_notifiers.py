from __future__ import annotations

import unittest

from cvb_vigilance.config import NotifierConfig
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


if __name__ == "__main__":
    unittest.main()
