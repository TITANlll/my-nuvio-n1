import json
import tempfile
import unittest
from pathlib import Path

import generate as g
import lifetime_viewers
import weekly_trakt
import worldwide_box_office

class HomeTrailerTests(unittest.TestCase):
    def test_home_catalogs_keep_supplied_trailers(self):
        original = {'id':'tt123','poster':'https://example.com/poster.jpg','background':'https://example.com/background.jpg','trailers':[{'source':'test'}],'trailerStreams':[{'url':'test'}],'trailerUrl':'test','_trailer_language':'ar-SA'}
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            for spec in lifetime_viewers.DEFINITIONS + [worldwide_box_office.SPEC] + weekly_trakt.DEFINITIONS:
                row = original.copy()
                entry = g.publish_catalog(stage, spec, [row])
                actual = json.loads((stage / 'catalog' / spec['type'] / (spec['id']+'.json')).read_text())['metas'][0]
                self.assertTrue(entry['showInHome'])
                self.assertEqual(actual['background'],original['background'])
                self.assertTrue(actual['poster'])
                self.assertEqual(actual['trailers'],original['trailers'])
                self.assertEqual(actual['trailerStreams'],original['trailerStreams'])
                self.assertEqual(row['trailers'], original['trailers'])
