import unittest
from unittest.mock import patch
import generate

from shahid_public import card, load


class ShahidPublicTests(unittest.TestCase):
    def test_channel_uses_official_link_and_stable_id(self):
        item = {'id': 123, 'title': 'قناة', 'productSubType': 'LIVE_CHANNEL',
                'productUrl': {'url': 'https://shahid.mbc.net/ar/livestream/قناة/livechannel-123'}}
        channel = card(item, 'tv', False)
        self.assertEqual(channel['behaviorHints']['defaultVideoId'], 'n1shahid-123')
        self.assertIn('%D9', channel['_official_url'])
        item['productUrl']['url'] = 'https://example.com/ar/livestream/x/livechannel-123'
        self.assertIsNone(card(item, 'tv', False))

    def test_generic_vip_is_insufficient_for_exclusivity(self):
        item = {'id': 44, 'title': 'عمل', 'dialect': {'title': 'مصري'},
                'productUrl': {'url': 'https://shahid.mbc.net/ar/series/show/series-44'},
                'channels': [{'title': 'Shahid'}]}
        self.assertIsNone(card(item, 'series', False))
        item['channels'][0]['title'] = 'Shahid Originals'
        self.assertIsNotNone(card(item, 'series', False))
        item['dialect']['title'] = 'مدبلج إلى السورية'
        self.assertIsNone(card(item, 'series', True))

    def test_empty_page_cannot_replace_active_collection(self):
        with self.assertRaises(ValueError):
            load(lambda *args, **kwargs: b'{"carousels":[]}')

    def test_editorial_rows_allow_arabic_licensed_titles_only(self):
        item = {'id': 44, 'title': 'عمل', 'dialect': {'title': 'مصري'},
                'productUrl': {'url': 'https://shahid.mbc.net/ar/series/show/series-44'},
                'channels': [{'title': 'Shahid'}]}
        self.assertIsNotNone(card(item, 'series', False, editorial=True))
        self.assertIsNone(card(item, 'series', False))
        item['dialect']['title'] = 'مدبلج إلى السورية'
        self.assertIsNone(card(item, 'series', False, editorial=True))

    def test_enrichment_does_not_require_trailer_or_replace_shahid_art(self):
        item = {'id': 'tt123', 'name': 'عمل', 'type': 'movie',
                'poster': 'https://example.org/shahid.jpg', 'description': 'وصف شاهد'}
        record = {'external_ids': {'imdb_id': 'tt123'}, 'release_date': '2025-01-01',
                  'backdrop_path': '/art.jpg', 'poster_path': '/other.jpg',
                  'credits': {'cast': [{'name': 'Actor'}], 'crew': []},
                  'videos': {'results': []}}
        with patch.object(generate, 'tmdb', return_value=record), patch.object(generate, 'netflix_trailer', return_value=None):
            detail = generate.shahid_enrich(item, 1)
        self.assertEqual(detail['cast'], ['Actor'])
        self.assertEqual(detail['poster'], 'https://example.org/shahid.jpg')
        self.assertEqual(detail['description'], 'وصف شاهد')
        self.assertEqual(detail['trailerStreams'], [])
        self.assertEqual(detail['releaseInfo'], '2025')
        self.assertTrue(detail['background'].endswith('/art.jpg'))

    def test_mismatched_imdb_never_enriches(self):
        item = {'id': 'tt123', 'type': 'movie', 'name': 'عمل'}
        with patch.object(generate, 'tmdb', return_value={'external_ids': {'imdb_id': 'tt999'}}):
            self.assertIsNone(generate.shahid_enrich(item, 1))
        self.assertNotIn('cast', item)

    def test_mirror_retains_original_chart_even_when_language_differs(self):
        item = {'id': 44, 'title': 'عمل', 'dialect': {'title': 'مدبلج إلى السورية'},
                'productUrl': {'url': 'https://shahid.mbc.net/ar/series/show/series-44'}}
        self.assertIsNotNone(card(item, 'series', False, mirror=True))
        self.assertIsNone(card(item, 'series', False))

    def test_tmdb_only_identity_is_not_discarded(self):
        record = {'id': 307825, 'name': 'عنبر الموت', 'original_name': 'عنبر الموت',
                  'first_air_date': '2026-01-01'}
        with patch.object(generate, 'tmdb', return_value={'results': [record]}), patch.object(generate, 'external_id', return_value=None):
            self.assertEqual(generate.shahid_match({'type': 'series', 'name': 'عنبر الموت'}, '2026'),
                             (307825, 'tmdb:307825'))

    def test_ambiguous_matches_never_guess(self):
        record = {'id': 1, 'name': 'عمل', 'original_name': 'عمل',
                  'first_air_date': '2026-01-01'}
        with patch.object(generate, 'tmdb', return_value={'results': [record, dict(record, id=2)]}):
            self.assertIsNone(generate.shahid_match({'type': 'series', 'name': 'عمل'}, '2026'))

    def test_tmdb_only_movie_details(self):
        item = {'id': 'tmdb:123', 'type': 'movie', 'name': 'عمل'}
        record = {'id': 123, 'external_ids': {}, 'overview': 'Summary',
                  'credits': {'cast': [{'name': 'Actor'}]}, 'videos': {'results': []}}
        with patch.object(generate, 'tmdb', return_value=record), patch.object(generate, 'netflix_trailer', return_value=None):
            detail = generate.shahid_enrich(item, 123)
        self.assertEqual(detail['id'], 'tmdb:123')
        self.assertEqual(detail['cast'], ['Actor'])
        self.assertEqual(detail['tmdbId'], 123)

    def test_live_rows_are_not_requested(self):
        from shahid_public import SOURCES
        self.assertTrue(all(kind in ('movie', 'series') for _, kind in SOURCES.values()))
