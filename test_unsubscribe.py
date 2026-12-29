"""Tests for the unsubscribe endpoint. No network calls."""
import importlib.util, json, pathlib, tempfile, unittest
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
        handler._html = lambda code, title, message, extra='': sent.append((code, title, message, extra))
        unsubscribe.handler.do_GET(handler)
        return sent

    def call_post(self, token):
        handler = object.__new__(unsubscribe.handler)
        handler.path = '/api/unsubscribe?t=' + token
        handler.headers = {'Content-Length': '0'}
        sent = []
        handler._html = lambda code, title, message, extra='': sent.append((code, title, message, extra))
        unsubscribe.handler.do_POST(handler)
        return sent

    def test_save_failure_shows_error(self):
        with mock.patch.object(unsubscribe, 'record_unsubscribe', side_effect=RuntimeError('GitHub write failed')):
            sent = self.call_get(TOKEN)
        self.assertEqual(len(sent), 1)
        code, title, _ = sent[0][:3]
        self.assertEqual(code, 500)
        self.assertIn('not saved', title.lower())

    def test_save_success_shows_unsubscribed_with_resubscribe_form(self):
        with mock.patch.object(unsubscribe, 'record_unsubscribe', return_value={'hashes': [TOKEN]}):
            sent = self.call_get(TOKEN)
        self.assertEqual(sent[0][0], 200)
        self.assertIn('unsubscribed', sent[0][1].lower())
        self.assertIn('method="post"', sent[0][3])
        self.assertIn('Resubscribe', sent[0][3])

    def test_resubscribe_success_shows_subscribed_again(self):
        with mock.patch.object(unsubscribe, 'record_resubscribe', return_value={'hashes': []}):
            sent = self.call_post(TOKEN)
        self.assertEqual(sent[0][0], 200)
        self.assertIn('subscribed again', sent[0][1].lower())

    def test_resubscribe_failure_shows_error(self):
        with mock.patch.object(unsubscribe, 'record_resubscribe', side_effect=RuntimeError('GitHub write failed')):
            sent = self.call_post(TOKEN)
        self.assertEqual(sent[0][0], 500)
        self.assertIn('not saved', sent[0][1].lower())

    def test_update_suppression_doc_remove(self):
        doc = unsubscribe.update_suppression_doc({'hashes': [TOKEN, 'b' * 64]}, TOKEN, remove=True)
        self.assertEqual(doc, {'hashes': ['b' * 64]})

    def test_local_resubscribe_removes_hash_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'suppressions.json'
            path.write_text(json.dumps({'hashes': [TOKEN, 'b' * 64]}), encoding='utf8')
            token = unsubscribe.handle_local_resubscribe(TOKEN, tmp)
            self.assertEqual(token, TOKEN)
            doc = json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(doc['hashes'], ['b' * 64])


if __name__ == '__main__':
    unittest.main(verbosity=2)
