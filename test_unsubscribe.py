"""Tests for the unsubscribe endpoint. No network calls."""
import importlib.util, pathlib, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parent
SPEC = importlib.util.spec_from_file_location('unsubscribe_api', ROOT / 'api' / 'unsubscribe.py')
unsubscribe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(unsubscribe)

TOKEN = '11d8f46965dafd66f0d9184c7044a039af855d98f107ec4e8b5ea9e7597c3091'


class UnsubscribeHandlerTests(unittest.TestCase):
    def call_get(self, token):
        handler = object.__new__(unsubscribe.handler)
        handler.path = '/api/unsubscribe?t=' + token
        sent = []
        handler._html = lambda code, title, message: sent.append((code, title, message))
        unsubscribe.handler.do_GET(handler)
        return sent

    def test_save_failure_shows_error(self):
        with mock.patch.object(unsubscribe, 'record_unsubscribe', side_effect=RuntimeError('GitHub write failed')):
            sent = self.call_get(TOKEN)
        self.assertEqual(len(sent), 1)
        code, title, _ = sent[0]
        self.assertEqual(code, 500)
        self.assertIn('not saved', title.lower())

    def test_save_success_shows_unsubscribed(self):
        with mock.patch.object(unsubscribe, 'record_unsubscribe', return_value={'hashes': [TOKEN]}):
            sent = self.call_get(TOKEN)
        self.assertEqual(sent[0][0], 200)
        self.assertIn('unsubscribed', sent[0][1].lower())


if __name__ == '__main__':
    unittest.main(verbosity=2)
