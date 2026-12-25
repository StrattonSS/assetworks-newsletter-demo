"""Tests for the free deliverability domain check. No network calls."""
import json
import unittest

import deliverability


def fake_fetcher(url):
    if 'name=_dmarc.' in url:
        return 200, json.dumps({'Answer': [{'data': '"v=DMARC1; p=none"'}]})
    if 'brevo._domainkey' in url:
        return 200, json.dumps({'Answer': [{'data': '"v=DKIM1; k=rsa; p=abc"'}]})
    if 'type=TXT' in url:
        return 200, json.dumps({'Answer': [{'data': '"v=spf1 include:spf.brevo.com ~all"'}]})
    return 200, json.dumps({'Answer': []})


class DeliverabilityTests(unittest.TestCase):
    def test_all_records_present(self):
        report = deliverability.check_domain('example.com', dkim_selector='brevo', fetcher=fake_fetcher)
        self.assertTrue(report['ok'])
        self.assertEqual([c['id'] for c in report['checks']], ['spf', 'dmarc', 'dkim'])

    def test_missing_records_fail(self):
        def empty(url):
            return 200, json.dumps({'Answer': []})

        report = deliverability.check_domain('example.com', fetcher=empty)
        self.assertFalse(report['ok'])
        self.assertEqual([c['ok'] for c in report['checks']], [False, False])

    def test_bad_domain_raises(self):
        with self.assertRaises(ValueError):
            deliverability.check_domain('localhost')


if __name__ == '__main__':
    unittest.main(verbosity=2)
