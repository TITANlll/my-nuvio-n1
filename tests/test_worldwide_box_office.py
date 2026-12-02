import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from PIL import Image
import worldwide_box_office as b

class BoxOfficeTests(unittest.TestCase):
    def test_rollover(self):
        self.assertEqual(b.start_date(date(2027,1,1)), date(2026,1,1))
        self.assertEqual(b.start_date(date(2028,2,29)), date(2027,2,28))

    def test_revenue_and_artwork(self):
        def tmdb(path, params=None):
            if path == '/discover/movie':
                self.assertEqual(params['sort_by'], 'revenue.desc')
                self.assertEqual(params['primary_release_date.gte'], '2026-01-03')
                return {'results': [{'id': i} for i in range(1,6)] if params['page']==1 else []}
            i = int(path.rsplit('/',1)[1])
            return dict(id=i, imdb_id=f'tt{i}', release_date='2025-12-01' if i==4 else '2026-12-01',
                        revenue=[0,20000000,90000000,50000000,999000000,800000000][i],
                        genres=[{'id':16}] if i==5 else [], original_language='ja' if i==5 else 'en',
                        poster_path='/p.jpg')
        def preview(kind, item, imdb_id):
            return dict(id=imdb_id, name='Title', type='movie', description='Plot')
        rows, _ = b.chart(date(2027,1,3), tmdb, preview)
        self.assertEqual([r['id'] for r in rows], ['tt2','tt3','tt1'])
        self.assertTrue(rows[0]['description'].startswith('#1 | Worldwide reported gross: $90,000,000 USD'))
        raw = BytesIO()
        Image.new('RGB',(500,750),'blue').save(raw,'JPEG')
        with TemporaryDirectory() as folder:
            b.style_posters(Path(folder), rows, 'https://example.org', lambda _: raw.getvalue())
            self.assertEqual(len(list((Path(folder)/'box-office-posters').glob('*.jpg'))),3)
            self.assertTrue(rows[0]['poster'].startswith('https://example.org/box-office-posters/'))
