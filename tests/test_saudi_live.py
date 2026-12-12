import unittest
import tempfile
import json
from pathlib import Path
from saudi_live import verify_hls, hd_rendition, build, CHANNELS, published_channels, preserve_published, RETAINED_STATE, HD_REQUIRED, verify_dash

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

    def test_hd_gate_prefers_reachable_hd(self):
        master = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=600000,RESOLUTION=640x360\nsd.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080\nhd.m3u8\n"
        def load(url, *args):
            if url.endswith("master.m3u8"):
                return master, url
            if url.endswith(".ts"):
                return b"\x47data", url
            return b"#EXTM3U\n#EXTINF:6,\nseg.ts\n", url
        self.assertEqual(hd_rendition("https://live.alarabiya.net/master.m3u8", load), 1080)

    def test_hd_gate_holds_unknown_or_sd(self):
        for manifest in (b"#EXTM3U\n#EXTINF:6,\nseg.ts\n", b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360\nsd.m3u8\n"):
            self.assertEqual(hd_rendition("https://live.alarabiya.net/master.m3u8", lambda url: (manifest, url)), 0)

    def test_published_baseline_retained(self):
        legacy = [ch for ch in CHANNELS if ch[0] not in HD_REQUIRED][:30] + [ch for ch in CHANNELS if ch[0] in HD_REQUIRED][:9]
        previous = published_channels(lambda url: {"streams": [{"url": ch[2]} for ch in legacy]})
        self.assertEqual(len(previous), 39)
        new = next(ch for ch in CHANNELS if ch[0] in HD_REQUIRED and ch[0] not in previous)
        rows = preserve_published([(legacy[0], "held_TimeoutError"), (new, "held_hd_not_confirmed")], previous)
        self.assertEqual(rows[0][1], RETAINED_STATE)
        self.assertEqual(rows[1][1], "held_hd_not_confirmed")

    def test_incomplete_baseline_blocks_release(self):
        with self.assertRaises(RuntimeError):
            published_channels(lambda url: {"streams": []})

    def test_clear_dash_segment_list(self):
        mpd = b'<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="dynamic"><Period><AdaptationSet mimeType="video/mp4"><Representation id="hd" height="1080"><SegmentList><SegmentURL media="seg.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'
        def load(url, *args):
            return (mpd if url.endswith(".mpd") else b"\x00\x00\x00\x18stypdata"), url
        self.assertEqual(verify_dash("https://live.alarabiya.net/test.mpd", load), 1080)

    def test_clear_dash_timeline(self):
        mpd = b'<MPD type="dynamic"><Period><AdaptationSet contentType="video"><SegmentTemplate media="$RepresentationID$-$Number%05d$-$Time$.m4s" startNumber="10"><SegmentTimeline><S t="100" d="10" r="2"/></SegmentTimeline></SegmentTemplate><Representation id="hd" height="1080"/></AdaptationSet></Period></MPD>'
        def load(url, *args):
            if url.endswith(".mpd"):
                return mpd, url
            self.assertTrue(url.endswith("hd-00012-120.m4s"))
            return b"\x00\x00\x00\x18stypdata", url
        self.assertEqual(verify_dash("https://live.alarabiya.net/test.mpd", load), 1080)

    def test_dash_protected_or_static_held(self):
        for mpd in (b'<MPD type="dynamic"><ContentProtection/></MPD>', b'<MPD type="static"/>', b'<!DOCTYPE MPD [<!ENTITY a "x">]><MPD type="dynamic"/>'):
            self.assertEqual(verify_dash("https://live.alarabiya.net/test.mpd", lambda url: (mpd, url)), 0)

    def test_dash_sd_only_if_allowed(self):
        mpd = b'<MPD type="dynamic"><Period><AdaptationSet contentType="video"><Representation height="360"><SegmentList><SegmentURL media="seg.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'
        def load(url, *args):
            return (mpd if url.endswith(".mpd") else b"\x00\x00\x00\x18stypdata"), url
        self.assertEqual(verify_dash("https://live.alarabiya.net/test.mpd", load), 0)
        self.assertEqual(verify_dash("https://live.alarabiya.net/test.mpd", load, min_height=1), 360)

    def test_selector_sort_numbering_and_original_urls(self):
        from saudi_live import format_selector
        entries = [
            ("trt1", {"title": "TRT 1", "url": "https://example.org/trt.m3u8"}),
            ("arabiya", {"title": "Al Arabiya | العربية", "url": "https://example.org/arab.m3u8"}),
            ("saudi-tv", {"title": "Saudi TV | السعودية", "url": "https://example.org/saudi.m3u8"}),
            ("atv", {"title": "ATV Türkiye | Official YouTube (Test)", "ytId": "test"}),
        ]
        result = format_selector(entries)
        self.assertEqual([s["name"] for s in result], ["01 | Saudi TV", "02 | Al Arabiya", "03 | ATV Türkiye (Test)", "04 | TRT 1"])
        self.assertEqual({s["url"] for s in result if "url" in s}, {s["url"] for _, s in entries if "url" in s})
        self.assertEqual(result[2]["ytId"], "test")
