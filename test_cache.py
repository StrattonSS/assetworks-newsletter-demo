"""Tests for the incremental content cache and the cache-first revision source text."""
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

import agent
import revise
from test_agent import base_fixtures, reply


class CacheTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.patches = [
            mock.patch.object(agent, 'CANDIDATES_CACHE', root / 'candidates.json'),
            mock.patch.object(agent, 'SOURCES_CACHE', root / 'sources.json'),
            mock.patch.object(agent, 'EVENTS_CACHE', root / 'events.json'),
            mock.patch.object(agent, 'PRODUCTS_CACHE', root / 'products.json'),
        ]
        for patch in self.patches:
            patch.start()
        agent.SOURCE_HEALTH.clear()
        agent.SOURCE_NEW.clear()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()


class BlogCacheTests(CacheTestBase):
    def test_older_listing_pages_are_skipped_when_page_one_is_fully_cached(self):
        agent.write_json(agent.CANDIDATES_CACHE, {'items': [
            {'id': '1', 'title': 'Old campus post about facilities',
             'url': 'https://www.goassetworks.com/blog/old-post', 'excerpt': 'Old excerpt', 'published': '2026-12-01'},
            {'id': '2', 'title': 'Second campus post about facilities',
             'url': 'https://www.goassetworks.com/blog/second-post', 'excerpt': 'Second excerpt', 'published': '2026-11-20'},
        ]})
        calls = []

        def fake_fetch(url, limit=800000):
            calls.append(url)
            if url == agent.BLOG_PAGES[0]:
                return ('<a href="/blog/old-post">Old campus post about facilities</a>'
                        '<a href="/blog/second-post">Second campus post about facilities</a>')
            raise AssertionError('older listing page should be skipped: ' + url)

        with mock.patch.object(agent, 'fetch', side_effect=fake_fetch):
            items = agent.candidates()
        self.assertEqual(calls, [agent.BLOG_PAGES[0]])
        self.assertEqual(len(items), 2)
        self.assertEqual(agent.SOURCE_NEW['blog'], 0)

    def test_only_new_posts_are_fetched_and_saved_posts_stay(self):
        agent.write_json(agent.CANDIDATES_CACHE, {'updated': 'old', 'items': [
            {'id': '1', 'title': 'Old campus post about facilities',
             'url': 'https://www.goassetworks.com/blog/old-post',
             'excerpt': 'Old excerpt', 'published': '2026-12-01', 'source': 'Blog', 'kind': 'Blog post'},
        ]})
        calls = []

        def fake_fetch(url, limit=800000):
            calls.append(url)
            if url == agent.BLOG_PAGES[0]:
                return ('<a href="/blog/old-post">Old campus post about facilities</a>'
                        '<a href="/blog/new-post">Brand new campus facilities story</a>')
            if url == 'https://www.goassetworks.com/blog/new-post':
                return 'Brand new campus facilities story. On December 20, 2026. New excerpt about maintenance.'
            if url in agent.BLOG_PAGES[1:]:
                return ''
            raise AssertionError('unexpected fetch ' + url)

        with mock.patch.object(agent, 'fetch', side_effect=fake_fetch):
            items = agent.candidates()

        self.assertIn('https://www.goassetworks.com/blog/new-post', calls)
        self.assertNotIn('https://www.goassetworks.com/blog/old-post', calls)
        urls = [i['url'] for i in items]
        self.assertEqual(len(items), 2)
        self.assertIn('https://www.goassetworks.com/blog/new-post', urls)
        old = next(i for i in items if i['url'].endswith('/old-post'))
        self.assertEqual(old['excerpt'], 'Old excerpt')
        new = next(i for i in items if i['url'].endswith('/new-post'))
        self.assertEqual(new['published'], '2026-12-20')
        self.assertEqual(agent.SOURCE_NEW['blog'], 1)
        saved = agent.read_json(agent.CANDIDATES_CACHE, {})
        self.assertEqual(len(saved['items']), 2)

    def test_saved_post_off_the_listing_is_kept(self):
        agent.write_json(agent.CANDIDATES_CACHE, {'updated': 'old', 'items': [
            {'id': '1', 'title': 'Saved older campus facilities post',
             'url': 'https://www.goassetworks.com/blog/saved-post',
             'excerpt': 'Saved excerpt', 'published': '2026-11-01', 'source': 'Blog', 'kind': 'Blog post'},
        ]})

        def fake_fetch(url, limit=800000):
            if url == agent.BLOG_PAGES[0]:
                return '<a href="/blog/other-post">Another campus facilities story</a>'
            if url == 'https://www.goassetworks.com/blog/other-post':
                return 'Another campus facilities story. On December 21, 2026. Fresh excerpt.'
            return ''

        with mock.patch.object(agent, 'fetch', side_effect=fake_fetch):
            items = agent.candidates()
        self.assertEqual(len(items), 2)
        self.assertEqual([i['published'] for i in items], ['2026-12-21', '2026-11-01'])


class MergeTests(unittest.TestCase):
    def test_merge_keeps_saved_excerpt_and_counts_new_urls(self):
        old = [{'url': 'u1', 'title': 'Old title', 'excerpt': 'Saved excerpt'}]
        live = [{'url': 'u1', 'title': 'Old title'}, {'url': 'u2', 'title': 'New title', 'excerpt': 'New'}]
        items, new_count = agent._merge_list(old, live, 10)
        self.assertEqual(new_count, 1)
        self.assertEqual([i['url'] for i in items], ['u1', 'u2'])
        self.assertEqual(items[0]['excerpt'], 'Saved excerpt')

    def test_products_keep_saved_items_and_add_new_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'products.json'
            agent.write_json(path, {'products': [
                {'name': 'Old product', 'description': 'Saved product description.', 'url': 'https://www.goassetworks.com/old-product'},
            ]})
            page = ''.join(
                '<div class="modal fade" id="sol-%d"><h5>Product %d</h5><p>Description for product %d on campus.</p><a href="/product-%d">x</a></div>' % (n, n, n, n)
                for n in (1, 2, 3)
            )
            with mock.patch.object(agent, 'PRODUCTS_CACHE', path):
                with mock.patch.object(agent, 'fetch', return_value=page):
                    agent.SOURCE_NEW.clear()
                    items = agent.products()
            self.assertEqual(len(items), 4)
            self.assertEqual(agent.SOURCE_NEW['products'], 3)
            self.assertIn('https://www.goassetworks.com/old-product', [i['url'] for i in items])


class ParallelResearchTests(CacheTestBase):
    def test_sources_are_checked_together_and_keep_their_order(self):
        names = ('candidates', 'case_studies', 'learning_resources', 'assetworld', 'ace_training', 'youtube_videos')
        patches = []
        for index, name in enumerate(names):
            def make(name=name, index=index):
                def fetcher():
                    time.sleep(0.15)
                    return [{'id': '', 'title': 'Item %d' % index, 'url': 'https://www.goassetworks.com/blog/item-%d' % index,
                             'excerpt': 'Facts', 'source': 'Blog', 'kind': 'Blog post'}]
                fetcher.__name__ = name
                return fetcher
            patches.append(mock.patch.object(agent, name, new=make()))
        for patch in patches:
            patch.start()
        try:
            with mock.patch.object(agent.progress, 'is_running', return_value=False):
                start = time.monotonic()
                items = agent.collect_content()
                elapsed = time.monotonic() - start
        finally:
            for patch in patches:
                patch.stop()
        self.assertLess(elapsed, 0.6)
        self.assertEqual([i['title'] for i in items], ['Item %d' % n for n in range(6)])
        self.assertEqual([i['id'] for i in items], [str(n) for n in range(1, 7)])


class ToolReadTests(CacheTestBase):
    def test_get_product_reads_cache_and_never_fetches(self):
        items, events_list, products_list = base_fixtures()
        url = products_list[0]['url']
        agent.write_json(agent.PRODUCTS_CACHE, {'products': [
            {'url': url, 'name': products_list[0]['name'], 'description': 'Saved product description from cache.'}]})
        first = {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'p1', 'type': 'function', 'function': {'name': 'get_product', 'arguments': json.dumps({'id': '1'})}}]}
        final = {'role': 'assistant', 'content': json.dumps(reply(['1', '2']))}
        queue = [first, final]
        tool_results = []

        def fake_model(messages, tools):
            message = queue.pop(0)
            if not queue:
                tool_results.extend(m for m in messages if m.get('role') == 'tool')
            return message

        with mock.patch.object(agent, 'model', side_effect=fake_model):
            with mock.patch.object(agent, 'fetch', side_effect=AssertionError('fetch should not run')):
                agent.agent(items, events_list, products_list, set(), [], [])
        data = json.loads(tool_results[0]['content'])
        self.assertEqual(data['description'], products_list[0]['description'])
        self.assertEqual(data['excerpt'], 'Saved product description from cache.')


class RevisionCacheTests(CacheTestBase):
    def test_revision_source_text_uses_the_cache_first(self):
        url = 'https://www.goassetworks.com/blog/cached-post'
        agent.write_json(agent.CANDIDATES_CACHE, {'items': [
            {'url': url, 'title': 'Cached post', 'excerpt': 'Cached excerpt about campus maintenance.'},
        ]})
        with mock.patch.object(revise, 'fetch', side_effect=AssertionError('fetch should not run')):
            text = revise.source_text(url)
        self.assertEqual(text, 'Cached excerpt about campus maintenance.')

    def test_revision_source_text_reads_cached_product_description(self):
        url = 'https://www.goassetworks.com/aim-iq'
        agent.write_json(agent.PRODUCTS_CACHE, {'products': [
            {'url': url, 'name': 'AiM IQ', 'description': 'Saved product description.'},
        ]})
        with mock.patch.object(revise, 'fetch', side_effect=AssertionError('fetch should not run')):
            self.assertEqual(revise.source_text(url), 'Saved product description.')


if __name__ == '__main__':
    unittest.main()
