import unittest
from private_tv.server import config, route, merge_existing
class PrivateTVTests(unittest.TestCase):
    def test_fail_closed(self):
        self.assertEqual(config({}), ("", []))
        self.assertEqual(route("/manifest.json", "", [])[0], 404)
        self.assertEqual(route("/anything/stream/tv/n1private:tv.json", "", [])[0], 404)
    def test_auth_and_stream(self):
        token = "x" * 40
        key, channels = config({"N1_ACCESS_KEY": token, "N1_CHANNELS_JSON": '[{"name":"Test","url":"https://example.org/live.m3u8"}]'})
        self.assertEqual(route("/wrong/stream/tv/n1private:tv.json", key, channels)[0], 404)
        self.assertEqual(route("/" + key + "/manifest.json", key, channels)[1]["id"], "com.n1.private.live")
        self.assertEqual(route("/" + key + "/stream/tv/n1private:tv.json", key, channels)[1]["streams"], channels)
        self.assertNotIn("url", route("/" + key + "/catalog/tv/private-live.json", key, channels)[1]["metas"][0])
        self.assertEqual(route("/health", key, channels)[1], {"ok": True})
    def test_reject_unsafe_config(self):
        with self.assertRaises(ValueError):
            config({"N1_ACCESS_KEY":"x"*40,"N1_CHANNELS_JSON":'[{"name":"Bad","url":"http://example.org/live"}]'})

    def test_nuvio_encoded_metadata_and_stream_id(self):
        key = "x" * 40
        channels = [{"name": "Test", "url": "https://example.org/live.m3u8"}]
        for encoded in ("n1private%3Atv", "n1private%3atv", "n1private:tv"):
            status, result = route("/" + key + "/meta/tv/" + encoded + ".json", key, channels)
            self.assertEqual(status, 200)
            self.assertEqual(result["meta"]["id"], "n1private:tv")
            self.assertEqual(route("/" + key + "/stream/tv/" + encoded + ".json", key, channels), (200, {"streams": channels}))
            self.assertEqual(route("/wrong/meta/tv/" + encoded + ".json", key, channels)[0], 404)
        self.assertEqual(route("/" + key + "/meta/tv/n1private%253Atv.json", key, channels)[0], 404)

    def test_merge_existing_dedup_and_country_exclusions(self):
        private = [{"name": "Private", "title": "Private", "url": "https://example.org/private.m3u8"},
                   {"name": "Original", "title": "Original", "url": "https://example.org/0.m3u8"}]
        streams = [{"title": f"{i+1:02d} | Channel {i}", "url": f"https://example.org/{i}.m3u8"} for i in range(39)]
        streams[1]["title"] = "02 | TRT 1"
        streams[2]["title"] = "03 | Egypt TV"
        streams.append({"title": "ATV", "ytId": "example"})
        merged = merge_existing(private, {"streams": streams})
        self.assertEqual(len(merged), 38)
        self.assertEqual(merged[:2], private)
        self.assertEqual(merged[2]["name"], "Channel 3")
        self.assertNotIn("TRT 1", [s["name"] for s in merged])
        self.assertEqual(route("/" + "x"*40 + "/manifest.json", "x"*40, merged)[1]["name"], "TV-P")
        self.assertEqual(route("/" + "x"*40 + "/meta/tv/n1private%3Atv.json", "x"*40, merged)[1]["meta"]["name"], "TV-P")
        with self.assertRaises(ValueError):
            merge_existing(private, {"streams": streams[:10]})


    def test_saudi_hd_requires_clear_live_segment(self):
        from private_tv.saudi_hd import hd_height
        master = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000,RESOLUTION=1920x1080\nhd.m3u8\n"
        media = b"#EXTM3U\n#EXTINF:6,\nsegment.ts\n"
        def load(url, host, segment=False):
            self.assertEqual(host, "example.org")
            return b"\x47data" if segment else media if url.endswith("hd.m3u8") else master
        self.assertEqual(hd_height("https://example.org/master.m3u8", load), 1080)
        self.assertEqual(hd_height("https://example.org/master.m3u8", lambda *a: master.replace(b"1920x1080", b"640x360")), 0)
        def protected(url, host, segment=False):
            return media.replace(b"#EXTINF", b"#EXT-X-KEY:METHOD=AES-128,URI=\"key\"\n#EXTINF") if url.endswith("hd.m3u8") else master
        self.assertEqual(hd_height("https://example.org/master.m3u8", protected), 0)

    def test_saudi_hd_preserves_explicit_sources(self):
        from private_tv.saudi_hd import expand
        private = [{"name":"SBC","title":"SBC","url":"https://example.org/private.m3u8"}]
        inherited = {"name":"Saudi TV","title":"Saudi TV","url":"https://example.org/sd.m3u8"}
        def checker(url):
            return 1080 if "bitmovin-saudi-tv" in url or "bitmovin-sbc" in url else 0
        result = expand(private, private+[inherited], checker)
        self.assertEqual(result[0], private[0])
        self.assertEqual(len(result), 2)
        self.assertIn("1080p", result[1]["description"])
