import unittest
import json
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

    def test_mojo_only_revenue(self):
        def fetch(url, **kwargs):
            self.assertEqual(kwargs['headers']['x-api-key'], 'test')
            self.assertIn('area=world', url)
            year = 2027 if 'year=2027' in url else 2026
            items = [{'rank':1,'release_group':'B','worldwide':90000000}] if year==2027 else [
                {'rank':1,'release_group':'Old','worldwide':999000000},
                {'rank':2,'release_group':'A','worldwide':20000000}]
            return json.dumps(dict(year=year, area='world', url=f'https://www.boxofficemojo.com/year/world/{year}/', items=items)).encode()
        def tmdb(path, params=None):
            titles = {'A':1,'B':2,'Old':3}
            if path == '/search/movie':
                t = params['query']
                return {'results':[dict(id=titles[t],title=t,release_date='2027-01-02' if t=='B' else '2026-01-04')]}
            i = int(path.rsplit('/',1)[1])
            return dict(id=i, imdb_id=f'tt{i}', release_date=['','2026-01-04','2027-01-02','2025-01-01'][i],
                        revenue=999999999, genres=[], original_language='en', poster_path='/p.jpg')
        def preview(kind, item, imdb_id):
            return dict(id=imdb_id, name='Title', type='movie', description='Plot')
        rows,_=b.chart(date(2027,1,3),'test',fetch,tmdb,preview)
        self.assertEqual([r['id'] for r in rows],['tt2','tt1'])
        self.assertIn('$90,000,000 USD | Box Office Mojo',rows[0]['description'])
        self.assertEqual(rows[1]['_box_gross'],20000000)
        raw=BytesIO()
        Image.new('RGB',(500,750),'blue').save(raw,'JPEG')
        with TemporaryDirectory() as folder:
            b.style_posters(Path(folder), rows,'https://example.org',lambda _:raw.getvalue())
            self.assertEqual(len(list((Path(folder)/'box-office-posters').glob('*.jpg'))),2)

    def test_wrong_source_rejected(self):
        with self.assertRaises(ValueError):
            b.source_chart(2026,'test',lambda *a,**kw:b'{"area":"domestic","year":2026}')
