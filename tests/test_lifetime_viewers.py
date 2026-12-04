import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import lifetime_viewers as l
import generate as g

class LifetimeTests(unittest.TestCase):
    def test_all_time_source_unique_counts_and_no_recent_filter(self):
        def fetch(url, headers):
            self.assertIn('/movies/watched/all?', url)
            return json.dumps([
                {'watcher_count': 500, 'play_count': 9999, 'movie': {'ids': {'tmdb': 1, 'imdb': 'tt1'}}},
                {'watcher_count': 400, 'movie': {'ids': {'tmdb': 2, 'imdb': 'tt2'}}},
                {'watcher_count': 300, 'movie': {'ids': {'tmdb': 3, 'imdb': 'tt3'}}},
            ]).encode()
        def tmdb(path):
            i = int(path.split('/')[-1])
            return {'id': i, 'release_date':'1980-01-01', 'poster_path':'/p.jpg', 'genres':[{'id':16}] if i==2 else []}
        def preview(kind, item, verified_note, imdb_id):
            return {'id':imdb_id, 'poster':'poster', 'description':verified_note}
        with patch.object(l, 'LIMIT', 2):
            rows, _ = l.chart(l.DEFINITIONS[0], 'test', fetch, tmdb, preview)
        self.assertEqual([r['id'] for r in rows], ['tt1','tt3'])
        self.assertEqual([r['_lifetime_count'] for r in rows], [500,300])
        self.assertIn('not worldwide views', rows[0]['description'])

    def test_poster_and_home(self):
        buf = BytesIO()
        Image.new('RGB',(400,600)).save(buf, 'JPEG')
        row = {'id':'tt1','type':'movie','name':'Sample','poster':'source','_lifetime_rank':1,'_lifetime_count':5000,'_lifetime_fallback':'https://image.tmdb.org/t/p/w500/p.jpg'}
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            l.style_posters(stage,[row],'https://example.org',lambda *a, **k: buf.getvalue())
            self.assertTrue((stage/'lifetime-posters'/row['poster'].split('/')[-1]).is_file())
            entry = g.publish_catalog(stage,l.DEFINITIONS[0],[row])
            self.assertTrue(entry['showInHome'])
            self.assertTrue(row['poster'].startswith('https://example.org/lifetime-posters/'))
            self.assertFalse(any(k.startswith('_lifetime') for k in row))
