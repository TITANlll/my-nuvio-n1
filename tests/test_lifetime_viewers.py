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
    def test_aggregated_counts_and_anime_exclusion(self):
        def tmdb(path):
            i = int(path.split('/')[-1])
            return {'id': i, 'release_date':'1980-01-01', 'poster_path':'/p.jpg', 'genres':[{'id':16}] if i==2 else [], 'original_language':'ja' if i==2 else 'en'}
        def preview(kind, item, verified_note):
            return {'id':'tt'+str(item['id']), 'poster':'poster', 'description':verified_note}
        with patch('global_views.rank_candidates', return_value=[(1,{'Netflix':500,'KOFIC Korean tickets':400}),(2,{'Netflix':800}),(3,{'Netflix':300})]), patch.object(l, 'LIMIT', 2):
            rows, _ = l.chart(l.DEFINITIONS[0], 'test', None, tmdb, preview)
        self.assertEqual([r['id'] for r in rows], ['tt1','tt3'])
        self.assertEqual([r['_lifetime_count'] for r in rows], [900,300])
        self.assertIn('not worldwide totals', rows[0]['description'])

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
