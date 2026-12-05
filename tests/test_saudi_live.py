import unittest
import tempfile
import json
from pathlib import Path
from saudi_live import verify_hls, build, CHANNELS

class TestSaudiLive(unittest.TestCase):
    def test_valid_live(self):
        def load(url, *args):
            return (b"\x47data" if url.endswith(".ts") else b"#EXTM3U\n#EXTINF:6,\nseg.ts\n", url)
        self.assertTrue(verify_hls("https://live.alarabiya.net/test.m3u8", load))
    def test_vod_rejected(self):
        self.assertFalse(verify_hls("https://live.alarabiya.net/test.m3u8", lambda url: (b"#EXTM3U\n#EXTINF:6,\nseg.ts\n#EXT-X-ENDLIST\n", url)))
    def test_isolated_build(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "manifest.json").write_text("unchanged")
            build(root / "saudi-live", lambda c: (c, "playlist_and_segment_reachable" if c == CHANNELS[0] else "held"))
            self.assertEqual((root / "manifest.json").read_text(), "unchanged")
            self.assertEqual(json.loads((root / "saudi-live/status.json").read_text())["active"], 1)
