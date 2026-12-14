import unittest
from datetime import date
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import favorite_actors as f
import generate as g

TODAY = date(2026, 12, 14)

def title(ident, kind='movie', day='2025-01-01', rating=7, genres=(18,), order=0, imdb=None, votes=1000, runtime=100):
    return {'id': ident, 'media_type': kind, 'title': str(ident), 'name': str(ident),
            'release_date' if kind == 'movie' else 'first_air_date': day,
            'vote_average': rating, 'vote_count': votes, 'genre_ids': list(genres), 'runtime': runtime,
            'credits': {'cast': [{'id': 1, 'order': order}]},
            'external_ids': {'imdb_id': imdb or 'tt' + str(ident)}}

class FavoriteActorsTests(unittest.TestCase):
    def test_config_and_home_routes(self):
        self.assertEqual(len(f.CONFIG['actors']), 67)
        self.assertEqual(len(set(map(f.normalized, f.CONFIG['actors']))), 67)
        self.assertEqual(len(f.IDS), 5)
        self.assertTrue(f.IDS <= {s['id'] for s in g.catalog_plan()})
        with TemporaryDirectory() as temp:
            for spec in f.DEFINITIONS:
                card = {'id': 'tt1', 'type': spec['type'], 'name': 'Example'}
                self.assertTrue(g.publish_catalog(Path(temp), spec, [card])['showInHome'])

    def test_strict_identity_and_ambiguity(self):
        with self.assertRaises(ValueError):
            f.resolve_people(lambda *a: {'results': [
                {'id': 1, 'name': 'Brad Pitt', 'known_for_department': 'Acting'},
                {'id': 2, 'name': 'Brad Pitt', 'known_for_department': 'Acting'}]}, ['Brad Pitt'])
        self.assertEqual(f.resolve_people(lambda *a: {'results': [
            {'id': 1, 'name': 'Penélope Cruz', 'known_for_department': 'Acting'},
            {'id': 2, 'name': 'Other', 'known_for_department': 'Acting'}]}, ['Penelope Cruz']), {1})

    def test_filters_sort_and_dedup(self):
        records = [title(1, day='2026-10-01'), title(2, day='2026-11-01', order=5),
                   title(3, rating=5.9), title(4, genres=(16,)), title(5, day='2026-09-01', imdb='tt1'),
                   title(6, day='2027-01-01', rating=0, votes=0),
                   title(7, day='2027-02-01', rating=5.9),
                   title(8, kind='tv', day='2026-05-01'), title(9, day='2025-01-01', rating=9)]
        def api(path, params=None):
            if path == '/search/person':
                return {'results': [{'id': 1, 'name': 'Brad Pitt', 'known_for_department': 'Acting'}]}
            if path == '/person/1/combined_credits':
                return {'cast': records + [records[0]], 'crew': [title(99)]}
            return next(r for r in records if r['id'] == int(path.rsplit('/', 1)[-1]))
        def preview(kind, item, imdb_id):
            return {'id': imdb_id, 'type': 'movie' if kind == 'movie' else 'series', 'name': item['name']}
        b = f.CatalogBuilder(api, preview, TODAY, ['Brad Pitt'])
        results = [[card['id'] for card in b.row(spec, 30)[0]] for spec in f.DEFINITIONS]
        self.assertEqual(results, [['tt1', 'tt9'], ['tt9', 'tt1'], ['tt8'], ['tt6'], []])
        self.assertEqual(len(b.pool), 9)

    def test_no_unknown_dates_or_unrated_released(self):
        self.assertFalse(f.eligible('movie', title(1, day=''), TODAY, 'coming', 6))
        self.assertFalse(f.eligible('movie', title(1, rating=0, votes=0), TODAY, 'new', 6))
        self.assertTrue(f.top_cast({'cast': [{'id': 1, 'order': 4}]}, {1}, 5))
        self.assertFalse(f.top_cast({'cast': [{'id': 1, 'order': 5}]}, {1}, 5))
        self.assertFalse(f.top_cast({'cast': [{'id': 1}]}, {1}, 5))

    def test_external_identity_pin_and_wrong_name_rejected(self):
        def api(path, params=None):
            if path == '/find/nm0000093':
                return {'person_results': [{'id': 287, 'name': 'Brad Pitt'}]}
            raise AssertionError(path)
        self.assertEqual(f.resolve_people(api, ['Brad Pitt'], use_external_ids=True), {287})
        def wrong(path, params=None):
            if path.startswith('/find/'):
                return {'person_results': [{'id': 1, 'name': 'Wrong Actor'}]}
            return {'results': []}
        with self.assertRaises(ValueError):
            f.resolve_people(wrong, ['Brad Pitt'], use_external_ids=True)

    def test_best_excludes_documentaries_low_vote_titles_and_shorts(self):
        self.assertFalse(f.eligible('movie', title(1, genres=(99,), rating=10), TODAY, 'best', 6))
        self.assertFalse(f.eligible('movie', title(2, genres=(18, 99), rating=10), TODAY, 'best', 6))
        self.assertFalse(f.eligible('movie', title(3, rating=10, votes=499), TODAY, 'best', 6))
        self.assertFalse(f.eligible('movie', title(4, rating=10, runtime=20), TODAY, 'best', 6))
        self.assertTrue(f.eligible('movie', title(5, rating=8, votes=500, runtime=60), TODAY, 'best', 6))
        self.assertTrue(f.eligible('movie', title(6, genres=(99,), rating=8), TODAY, 'new', 6))
