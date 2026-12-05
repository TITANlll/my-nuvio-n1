import unittest
from unittest.mock import patch
import generate as g


class WatchlyArtworkTests(unittest.TestCase):
    def setUp(self):
        g.watchly_style_logo.cache_clear()
        self.addCleanup(g.watchly_style_logo.cache_clear)

    def test_logo_exact_language_then_neutral(self):
        assets = {'logos': [
            {'file_path': '/foreign.png', 'iso_639_1': 'fr', 'vote_average': 10},
            {'file_path': '/neutral.png', 'iso_639_1': None, 'vote_average': 9},
            {'file_path': '/english.png', 'iso_639_1': 'en', 'vote_average': 2},
            {'file_path': '/vector.svg', 'iso_639_1': 'en', 'vote_average': 10},
        ]}
        with patch.object(g, 'tmdb', return_value=assets):
            self.assertEqual(g.watchly_style_logo('movie', 1, 'en'),
                             'https://image.tmdb.org/t/p/w500/english.png')
            self.assertEqual(g.watchly_style_logo('movie', 1, 'tr'),
                             'https://image.tmdb.org/t/p/w500/neutral.png')

    def test_failure_is_optional(self):
        with patch.object(g, 'tmdb', side_effect=OSError):
            self.assertIsNone(g.watchly_style_logo('tv', 2, 'en'))

    def test_plain_catalog_bounded_enrichment(self):
        rows = [{'id': 'tt' + str(i), 'type': 'movie', '_tmdb_id': i,
                 'poster': 'decorated', '_direct_tmdb_poster': 'plain'}
                for i in range(1, 21)]
        with patch.object(g, 'watchly_style_logo', return_value='logo') as logo:
            g.apply_watchly_artwork({'id': 'browse_genre_action_movie', 'group': 'Genres'}, rows)
        self.assertEqual(logo.call_count, 15)
        self.assertTrue(all(r['poster'] == 'plain' for r in rows))
        self.assertTrue(all('_direct_tmdb_poster' not in r for r in rows))
        self.assertNotIn('logo', rows[-1])

    def test_protected_catalogs_unchanged(self):
        for spec in ({'id': 'netflix_sa_top_movies'}, {'id': 'shahid_home_gulf_series'},
                     {'id': 'box', 'mode': 'box_office'},
                     {'id': next(iter(g.weekly_trakt.IDS))}):
            row = {'poster': 'decorated', '_direct_tmdb_poster': 'plain', '_tmdb_id': 1}
            with patch.object(g, 'watchly_style_logo') as logo:
                g.apply_watchly_artwork(spec, [row])
                logo.assert_not_called()
            self.assertEqual(row['poster'], 'decorated')
            self.assertNotIn('_direct_tmdb_poster', row)
