import unittest
from datetime import date
from unittest.mock import patch
import generate as g
import netflix_coming as c


class ComingTests(unittest.TestCase):
    def test_calendar_future_only_and_deduplication(self):
        html = '<h1>New on Netflix in December 2026</h1><h2>December 9</h2><h3>Old</h3><h2>December 11</h2><h3>Future</h3><h3>Future</h3><h2>Coming soon</h2><h3>Unknown</h3>'
        self.assertEqual(c.parse_calendar(html, date(2026, 12, 9)),
                         [(date(2026, 12, 11), 'Future')])

    def test_matching_future_movie_and_preserving_announcement(self):
        spec = c.definitions()[0]
        with patch.object(g, 'netflix_coming_calendar', return_value=[(date(2026, 12, 11), 'Film')]), \
                patch.object(g, 'match_netflix_chart_title', side_effect=lambda kind, title: {'id': 1} if kind == 'movie' else None), \
                patch.object(g, 'preview', side_effect=lambda kind, match, **kw: {'id':'tt1234567', 'poster':'https://example.org/p.jpg', 'description':kw['verified_note']}):
            rows, note = g.fetch_netflix_coming(spec)
        self.assertEqual(note, '')
        self.assertIn('2026-12-11', rows[0]['description'])
        self.assertIn('Saudi availability not independently confirmed', rows[0]['description'])
        self.assertEqual(g.top_today_poster_url(1, 'movie', tag='none').split('tag=')[1].split('&')[0], 'none')
