import unittest
import json
from datetime import date
import weekly_trakt as w

class WeeklyTraktTests(unittest.TestCase):
    def test_recent_movies_ranked_by_unique_viewers(self):
        def fetch(url, headers):
            self.assertIn('/movies/watched/weekly?', url)
            self.assertEqual(headers['trakt-api-key'], 'test')
            page = 'page=1&' in url
            return json.dumps([{'watcher_count': n, 'movie': {'ids': {'tmdb': i, 'imdb': f'tt{i}'}}} for i,n in [(1, 30),(2, 20),(3, 40),(4, 10)]] if page else []).encode()
        def tmdb(path):
            i = int(path.rsplit('/',1)[1])
            return {'id': i, 'release_date': '2026-11-01' if i != 3 else '2001-01-01', 'genres': [{'id':16}] if i == 4 else [], 'vote_average':8, 'vote_count':500}
        def preview(kind, item, verified_note, imdb_id):
            return {'id':imdb_id,'poster':'poster','description':verified_note}
        rows, _ = w.chart(w.DEFINITIONS[0], date(2026,12,2), 'test', fetch, tmdb, preview)
        self.assertEqual([r['id'] for r in rows], ['tt1','tt2'])
        self.assertIn('30 Trakt viewers', rows[0]['description'])
