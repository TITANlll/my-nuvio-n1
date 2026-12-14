import json
import tempfile
import unittest
from pathlib import Path

import favorite_actors as f
import publish_favorite_actors as p

class MockBuilder:
    ids = set(range(67))
    def row(self, spec, limit):
        row = {'id': 'tt12345', 'type': spec['type'], 'name': 'Example', '_internal': 1}
        return ([row, row] if spec['sort'] != 'coming' else []), 'test'

class IndependentFavoriteTests(unittest.TestCase):
    def test_publish_preserves_separate_catalog_id_and_hides_empty(self):
        with tempfile.TemporaryDirectory() as t:
            status = p.build(t, MockBuilder())
            manifest = json.loads((Path(t) / 'manifest.json').read_text())
            self.assertEqual(manifest['id'], 'com.mynuvio.favoriteactors')
            self.assertEqual(len(manifest['catalogs']), 3)
            self.assertEqual(len(status), 5)
            for spec in manifest['catalogs']:
                self.assertTrue(spec['showInHome'])
                rows = json.loads((Path(t) / 'catalog' / spec['type'] / (spec['id'] + '.json')).read_text())['metas']
                self.assertEqual(len(rows), 1)
                self.assertNotIn('_internal', rows[0])
    def test_refuses_empty_released_rows(self):
        class Empty(MockBuilder):
            def row(self, spec, limit):
                return [], 'test'
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError, 'No eligible released titles'):
                p.build(t, Empty())
            self.assertFalse((Path(t) / 'manifest.json').exists())

    def test_default_limit_is_one_hundred_for_every_row(self):
        class Recording(MockBuilder):
            calls = []
            def row(self, spec, limit):
                self.calls.append(limit)
                return super().row(spec, limit)
        with tempfile.TemporaryDirectory() as t:
            builder = Recording()
            p.build(t, builder)
            self.assertEqual(builder.calls, [100] * len(f.DEFINITIONS))
