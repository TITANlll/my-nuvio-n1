import json
import tempfile
import unittest
from pathlib import Path

import generate as g
import lifetime_viewers
import weekly_trakt
import worldwide_box_office

class HomeTrailerTests(unittest.TestCase):
    def test_only_requested_catalogs_strip_trailers(self):
        self.assertEqual(g.TRAILER_FREE_HOME_IDS, {'n1_lifetime_movies','n1_lifetime_series','n1_worldwide_box_office'})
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
                if spec['id'] in g.TRAILER_FREE_HOME_IDS:
                    self.assertEqual(actual['poster'],original['poster'])
                    self.assertFalse(any(k in actual for k in g.TRAILER_FIELDS))
                else:
                    self.assertEqual(actual['trailers'],original['trailers'])
                    self.assertEqual(actual['trailerStreams'],original['trailerStreams'])
                self.assertEqual(row['trailers'], original['trailers'])
