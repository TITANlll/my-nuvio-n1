import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import lifetime_viewers as lv


class LifetimeRecoveryTests(unittest.TestCase):
    base = 'https://titanlll.github.io/my-nuvio-n1'
    spec = lv.DEFINITIONS[0]

    def fixture(self):
        rows = []
        for n in range(1, 101):
            ident = 'tt' + str(n)
            rows.append({'id': ident, 'type': 'movie', 'name': str(n),
                         'poster': self.base + '/lifetime-posters/' + ident + '-0123456789abcdef.jpg',
                         'description': f'#{n} · {101-n:,} covered viewings (partial coverage; not worldwide totals) · Netflix: {101-n}'})
        rows[0]['trailers'] = [{'source': 'abcdefghijk', 'type': 'Trailer'}]
        return rows

    def test_restore_exact_chart_and_artwork(self):
        rows = self.fixture()
        image = BytesIO()
        Image.new('RGB', (400, 600)).save(image, 'JPEG')
        def fetch(url, **kwargs):
            if url.endswith('/status.json'):
                return json.dumps({'built_utc': '2026-12-04T00:00:00Z', 'catalogs': [
                    dict(self.spec, status='active', entries=100, source_built_utc='2026-12-03T00:00:00Z')]}).encode()
            if url.endswith('.json'):
                return json.dumps({'metas': rows}).encode()
            return image.getvalue()
        with tempfile.TemporaryDirectory() as tmp:
            restored, stamp = lv.restore_previous(Path(tmp), self.spec, self.base, fetch)
            self.assertEqual(restored, rows)
            self.assertEqual(stamp, '2026-12-03T00:00:00Z')
            self.assertEqual(len(list((Path(tmp) / 'lifetime-posters').glob('*.jpg'))), 100)

    def test_incomplete_snapshot_is_rejected(self):
        def fetch(url, **kwargs):
            if url.endswith('/status.json'):
                return json.dumps({'built_utc': '2026-12-04T00:00:00Z', 'catalogs': [
                    dict(self.spec, status='active', entries=100)]}).encode()
            return json.dumps({'metas': self.fixture()[:-1]}).encode()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                lv.restore_previous(Path(tmp), self.spec, self.base, fetch)
