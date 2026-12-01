import os
import threading
import unittest
import urllib.request
import urllib.error
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer

from cvb_vigilance.server import create_handler

class ServerAuthTests(unittest.TestCase):
    def setUp(self):
        self.service = Mock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(self.service))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, method="GET", token=None):
        headers = {"X-Admin-Token": token} if token is not None else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, method=method, headers=headers)) as r:
                return r.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    @patch.dict(os.environ, {"CVB_ADMIN_TOKEN": "test-secret"})
    def test_actions_reject_missing_and_wrong_credentials(self):
        for path, method in [("/sync/paj", "GET"), ("/dashboard/refresh", "POST"), ("/dashboard/test-telegram", "POST"), ("/ingest/email", "POST"), ("/admin/purge-device", "POST")]:
            for token in [None, "wrong"]:
                self.assertEqual(self.request(path, method, token), 401)
        self.assertFalse(self.service.test_notifiers.called)
        self.assertFalse(self.service.process_raw_email.called)
        self.assertEqual(self.request("/health"), 200)

    @patch.dict(os.environ, {"CVB_ADMIN_TOKEN": ""})
    def test_missing_server_secret_fails_closed(self):
        self.assertEqual(self.request("/dashboard/test-telegram", "POST", "anything"), 401)

    @patch.dict(os.environ, {"CVB_ADMIN_TOKEN": "test-secret"})
    def test_authorized_action(self):
        self.service.test_notifiers.return_value = {"status": "ok"}
        self.assertEqual(self.request("/dashboard/test-telegram", "POST", "test-secret"), 200)
        self.service.test_notifiers.assert_called_once()
