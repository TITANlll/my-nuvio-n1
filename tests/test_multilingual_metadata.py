import unittest
from unittest.mock import Mock
from multilingual_metadata import build, image_path

class MultilingualMetadataTest(unittest.TestCase):
    def record(self):
        return {'id': 42, 'title': 'Example', 'original_title': 'Soy',
                'release_date': '2026-01-01', 'original_language': 'tr',
                'external_ids': {'imdb_id': 'tt123'}, 'credits': {}}

    def api(self, record=None):
        rec = self.record() if record is None else record
        def fetch(path, params=None):
            if path == '/movie/42/images':
                self.assertIsNone(params['language'])
                return {'posters': [{'file_path': '/turkish.jpg', 'iso_639_1': 'tr'}],
                        'backdrops': [{'file_path': '/neutral.jpg', 'iso_639_1': None}],
                        'logos': [{'file_path': '/turkish.png', 'iso_639_1': 'tr'}]}
            if path == '/movie/42' and params['language'] == 'tr':
                return {'overview': 'Original overview', 'videos': {'results': [
                    {'site': 'YouTube', 'type': 'Teaser', 'official': True, 'key': 'abcdefghijk'}]}}
            return rec
        return Mock(side_effect=fetch)

    def test_native_artwork_and_teaser_with_both_verified_ids(self):
        results = build('movie', 42, ('Soy',), '2026', self.api())
        self.assertEqual({x['id'] for x in results}, {'tt123', 'tmdb:42'})
        for detail in results:
            self.assertTrue(detail['poster'].endswith('/turkish.jpg'))
            self.assertTrue(detail['background'].endswith('/neutral.jpg'))
            self.assertTrue(detail['logo'].endswith('/turkish.png'))
            self.assertEqual(detail['trailerStreams'][0]['ytId'], 'abcdefghijk')
            self.assertEqual(detail['description'], 'Original overview')
            self.assertNotIn('imdbRating', detail)

    def test_existing_route_not_replaced(self):
        results = build('movie', 42, ('Soy',), '2026', self.api(), {'tt123'})
        self.assertEqual([x['id'] for x in results], ['tmdb:42'])

    def test_mismatch_rejected_before_more_requests(self):
        api = self.api()
        self.assertEqual(build('movie', 42, ('Other title',), '2026', api), [])
        self.assertEqual(api.call_count, 1)

    def test_preferred_artwork_wins_and_invalid_paths_are_ignored(self):
        self.assertEqual(image_path([
            {'file_path': '/native.jpg', 'iso_639_1': 'tr', 'vote_count': 100},
            {'file_path': '/preferred.jpg', 'iso_639_1': 'en'},
            {'file_path': 'https://bad.example/x', 'iso_639_1': 'en', 'vote_count': 200},
        ], 'en', 'tr'), '/preferred.jpg')

    def test_unmapped_imdb_uses_tmdb_only(self):
        rec = self.record()
        rec['external_ids'] = {}
        results = build('movie', 42, ('Soy',), '2026', self.api(rec))
        self.assertEqual([x['id'] for x in results], ['tmdb:42'])

if __name__ == '__main__':
    unittest.main()
