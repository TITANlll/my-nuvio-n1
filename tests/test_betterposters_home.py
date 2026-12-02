import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import generate as g

class BetterPostersHomeTests(unittest.TestCase):
    def test_weekly_uses_betterposters_and_box_office_keeps_own_art(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(g, 'BETTERPOSTERS_PATTERN', ''):
            stage = Path(tmp)
            weekly = g.weekly_trakt.DEFINITIONS[0]
            item = {'id':'tt1234567','type':'movie','name':'Sample','poster':'https://example.org/old.jpg'}
            g.publish_catalog(stage, weekly, [item])
            self.assertEqual(item['poster'], 'https://btttr.cc/poster/imdb/poster-default/tt1234567.jpg')
            box = g.worldwide_box_office.SPEC
            item['poster'] = 'https://example.org/box-office-posters/sample.jpg'
            g.publish_catalog(stage, box, [item])
            self.assertEqual(item['poster'], 'https://example.org/box-office-posters/sample.jpg')
