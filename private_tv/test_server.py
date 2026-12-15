import unittest
from private_tv.server import config, route, merge_existing
class PrivateTVTests(unittest.TestCase):
    def test_classic_movie_selector_is_independent(self):
        key = "x" * 40
        channels = [{"name": name, "url": "https://example.org/" + str(i) + ".m3u8"}
                    for i, name in enumerate(["SBC", "CBS News 24/7", "ATV", "MBC Masr"])]
        def read(endpoint):
            return route("/" + key + "/" + endpoint, key, channels, {}, "https://example.org")
        original = read("manifest.json")[1]
        classic = read("classic/manifest.json")[1]
        self.assertEqual(original["types"], ["tv"])
        self.assertNotEqual(original["id"], classic["id"])
        self.assertEqual(classic["types"], ["movie"])
        self.assertEqual(len(classic["catalogs"]), 1)
        item = read("classic/catalog/movie/classic-live.json")[1]["metas"]
        self.assertEqual(len(item), 1)
        self.assertEqual(item[0]["type"], "movie")
        self.assertEqual(read("classic/meta/movie/n1classic%3Atv.json")[1]["meta"], item[0])
        self.assertCountEqual(read("classic/stream/movie/n1classic%3Atv.json")[1]["streams"], channels[:2])
        self.assertCountEqual(read("stream/tv/n1private:tv.json")[1]["streams"], channels)
        self.assertEqual(route("/wrong/classic/manifest.json", key, channels)[0], 404)
        self.assertEqual(read("classic/catalog/tv/private-live.json")[0], 404)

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

    def test_saudi_collection_routes_and_adaptive_audio(self):
        from private_tv import hd_catalog
        self.assertEqual(len({hd_catalog.key(r["name"]) for r in hd_catalog.LINEUP}), 51)
        source = "https://example.org/live/index.m3u8"
        master = b'''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="ar",LANGUAGE="ar",NAME="Arabic",URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360,AUDIO="ar"
sd.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2200000,RESOLUTION=1280x720,AUDIO="ar"
hd.m3u8
'''
        def load(url, host, segment=False):
            if url == source:
                return master
            return b"\x47data" if segment else b"#EXTM3U\n#EXTINF:6,\nseg.ts"
        playlist = hd_catalog.hd_master(source, load)
        self.assertIn('URI="https://example.org/live/audio.m3u8"', playlist)
        self.assertIn("https://example.org/live/hd.m3u8", playlist)
        self.assertNotIn("sd.m3u8", playlist)
        hd = hd_catalog.build([{"name": "MBC 1", "url": source}], lambda u: playlist if u == source else None)
        token = "a" * 40
        base = "https://example.org"
        def read(endpoint):
            return route("/" + token + "/" + endpoint, token, [], hd, base)
        _, catalog = read("catalog/tv/saudi-arabia-hd.json")
        self.assertEqual([m["name"] for m in catalog["metas"]], ["MBC 1"])
        slug = catalog["metas"][0]["id"]
        self.assertEqual(read("meta/tv/" + slug + ".json")[1]["meta"], catalog["metas"][0])
        self.assertEqual(read("stream/tv/" + slug + ".json")[1]["streams"][0]["url"],
                         base + "/" + token + "/hd/" + slug + ".m3u8")

    def test_economy_catalog_isolated_and_deduplicated(self):
        from private_tv.server import build_economy, ECONOMY_CATALOG, ECONOMY_PREFIX, ECONOMY_SOURCES
        source = ECONOMY_SOURCES[0][1]
        economy = build_economy(lambda url: "verified" if url == source else None)
        self.assertEqual(len(economy), 1)
        identifier = next(iter(economy))
        self.assertTrue(identifier.startswith(ECONOMY_PREFIX))
        key = "x" * 40
        base = "https://example.org"
        original = {"name": "Existing", "title": "Existing", "url": "https://example.org/live.m3u8"}
        def read(endpoint, channels=None):
            return route("/" + key + "/" + endpoint, key, [original] if channels is None else channels, economy, base)
        self.assertEqual(read("catalog/tv/saudi-arabia-hd.json")[1]["metas"], [])
        self.assertEqual(read("catalog/tv/" + ECONOMY_CATALOG + ".json")[1]["metas"][0]["id"], identifier)
        self.assertEqual(read("meta/tv/" + identifier + ".json")[1]["meta"]["name"], "CNBC Arabia")
        options = read("stream/tv/" + identifier + ".json")[1]["streams"]
        self.assertEqual(options[0]["url"], source)
        self.assertEqual(options[1]["url"], base + "/" + key + "/hd/" + identifier + ".m3u8")
        yahoo_url = ECONOMY_SOURCES[-1][1]
        yahoo = build_economy(lambda url: url == yahoo_url)
        yahoo_id = next(iter(yahoo))
        self.assertEqual(route("/" + key + "/stream/tv/" + yahoo_id + ".json", key, [], yahoo, base)[1]["streams"][0]["url"],
                         base + "/" + key + "/hd/" + yahoo_id + ".m3u8")
        streams = read("stream/tv/n1private:tv.json")[1]["streams"]
        self.assertEqual(streams[1], original)
        self.assertEqual(len(streams), 2)
        self.assertEqual(streams[0]["url"], source)
        self.assertEqual(len(read("stream/tv/n1private:tv.json", [{"name": "CNBC Arabia", "url": source}])[1]["streams"]), 1)
        self.assertEqual(route("/wrong/catalog/tv/" + ECONOMY_CATALOG + ".json", key, [], economy)[0], 404)

    def test_aloula_discovery_and_isolation(self):
        from private_tv.server import build_aloula, ALOULA_CATALOG, ALOULA_PREFIX
        source = "https://live.kwikmotion.com/example/master.m3u8"
        def reader(path):
            if path == "v1/channels":
                return [{"id": 1, "title": "Live One", "has_live": True},
                        {"id": 2, "title": "Live Two", "has_live": True},
                        {"id": 3, "title": "VOD", "has_live": False},
                        {"id": 4, "title": "Unverified", "has_live": True}]
            return {"streams": {"hls": source if path.endswith("/1/player") or path.endswith("/2/player") else "https://example.org/invalid.m3u8"}}
        entries = build_aloula(reader, lambda url: url == source)
        self.assertEqual(len(entries), 2)
        token = "x" * 40
        base = "https://example.org"
        def read(endpoint):
            return route("/" + token + "/" + endpoint, token, [], entries, base)
        self.assertEqual(len(read("catalog/tv/" + ALOULA_CATALOG + ".json")[1]["metas"]), 2)
        self.assertEqual(read("catalog/tv/saudi-arabia-hd.json")[1]["metas"], [])
        self.assertEqual(read("catalog/tv/business-economy.json")[1]["metas"], [])
        self.assertCountEqual(
            [item["name"] for item in read("stream/tv/n1private:tv.json")[1]["streams"]],
            ["Live One", "Live Two"],
        )
        identifier = ALOULA_PREFIX + "1"
        self.assertEqual(read("meta/tv/" + identifier + ".json")[1]["meta"]["name"], "Live One")
        self.assertEqual(read("stream/tv/" + identifier + ".json")[1]["streams"][0]["url"],
                         base + "/" + token + "/hd/" + identifier + ".m3u8")
        self.assertEqual(route("/wrong/catalog/tv/" + ALOULA_CATALOG + ".json", token, [], entries)[0], 404)

    def test_uae_catalog_isolated_and_fallback(self):
        from private_tv.server import build_uae, UAE_CATALOG, UAE_PREFIX, UAE_SOURCES
        source = UAE_SOURCES[7][1]
        entries = build_uae(lambda url: url == source)
        self.assertEqual(len(entries), 1)
        identifier = UAE_PREFIX + "skynewsarabia"
        self.assertEqual(entries[identifier][1], source)
        key = "x" * 40
        base = "https://example.org"
        def read(endpoint):
            return route("/" + key + "/" + endpoint, key, [], entries, base)
        self.assertEqual(read("catalog/tv/" + UAE_CATALOG + ".json")[1]["metas"][0]["name"], "Sky News Arabia")
        self.assertEqual(read("catalog/tv/saudi-arabia-hd.json")[1]["metas"], [])
        self.assertEqual(read("catalog/tv/business-economy.json")[1]["metas"], [])
        self.assertEqual(read("catalog/tv/aloula-live.json")[1]["metas"], [])
        playback = read("stream/tv/" + identifier + ".json")[1]["streams"][0]
        self.assertEqual(playback["url"], base + "/" + key + "/hd/" + identifier + ".m3u8")
        self.assertEqual(read("stream/tv/n1private:tv.json")[1]["streams"], [playback])
        self.assertEqual(route("/wrong/catalog/tv/" + UAE_CATALOG + ".json", key, [], entries)[0], 404)

    def test_mbc_collection_reuses_existing_verified_ids(self):
        from private_tv.server import MBC_CATALOG
        from private_tv import hd_catalog
        source = "https://example.org/master.m3u8"
        mbc_id = hd_catalog.PREFIX + "mbc1"
        other_id = hd_catalog.PREFIX + "sbc"
        hd = {mbc_id: ({"id": mbc_id, "name": "MBC 1", "type": "tv", "genres": ["MBC Group"]}, source),
              other_id: ({"id": other_id, "name": "SBC", "type": "tv", "genres": ["Saudi"]}, source)}
        key = "x" * 40
        base = "https://example.org"
        def read(endpoint):
            return route("/" + key + "/" + endpoint, key, [], hd, base)
        self.assertEqual([m["id"] for m in read("catalog/tv/" + MBC_CATALOG + ".json")[1]["metas"]], [mbc_id])
        self.assertEqual(len(read("catalog/tv/saudi-arabia-hd.json")[1]["metas"]), 2)
        self.assertEqual(read("stream/tv/" + mbc_id + ".json")[1]["streams"][0]["url"],
                         base + "/" + key + "/hd/" + mbc_id + ".m3u8")
        self.assertEqual(route("/wrong/catalog/tv/" + MBC_CATALOG + ".json", key, [], hd)[0], 404)

    def test_asharq_bloomberg_direct_and_hd_backup(self):
        from private_tv.server import ECONOMY_SOURCES, build_economy
        source = dict(ECONOMY_SOURCES)["Asharq Bloomberg"]
        entries = build_economy(lambda url: url == source)
        identifier = "n1economy:asharqbloomberg"
        self.assertIn(identifier, entries)
        token = "x" * 40
        base = "https://example.org"
        status, data = route("/" + token + "/stream/tv/" + identifier + ".json", token, [], entries, base)
        self.assertEqual(status, 200)
        self.assertEqual(data["streams"][0]["url"], source)
        self.assertEqual(data["streams"][1]["url"], base + "/" + token + "/hd/" + identifier + ".m3u8")

    def test_international_catalog_validates_and_deduplicates(self):
        from private_tv.server import build_international, INTERNATIONAL_CATALOG, INTERNATIONAL_SOURCES, INTERNATIONAL_PREFIX
        self.assertEqual(len({name for name, _ in INTERNATIONAL_SOURCES}), 42)
        self.assertTrue({"ATV", "Kanal D", "Show Turk"}.issubset({name for name, _ in INTERNATIONAL_SOURCES}))
        self.assertFalse(any("TRT" in name for name, _ in INTERNATIONAL_SOURCES))
        self.assertEqual(build_international(lambda url: None), {})
        source = dict(INTERNATIONAL_SOURCES)["Bloomberg Originals"]
        entries = build_international(lambda url: url == source)
        identifier = next(iter(entries))
        self.assertTrue(identifier.startswith(INTERNATIONAL_PREFIX))
        key = "x" * 40
        base = "https://example.org"
        original = {"name": "Existing", "title": "Existing", "url": "https://example.org/live.m3u8"}
        def read(endpoint, channels=None):
            return route("/" + key + "/" + endpoint, key, [original] if channels is None else channels, entries, base)
        self.assertEqual(read("catalog/tv/" + INTERNATIONAL_CATALOG + ".json")[1]["metas"][0]["name"], "Bloomberg Originals")
        self.assertEqual(read("stream/tv/" + identifier + ".json")[1]["streams"][0]["url"], source)
        self.assertEqual(read("catalog/tv/saudi-arabia-hd.json")[1]["metas"], [])
        self.assertEqual(read("stream/tv/n1private:tv.json")[1]["streams"][1], original)
        self.assertEqual(len(read("stream/tv/n1private:tv.json")[1]["streams"]), 2)
        self.assertEqual(len(read("stream/tv/n1private:tv.json", [{"name": "Bloomberg Originals", "url": source}])[1]["streams"]), 1)
        self.assertEqual(route("/wrong/catalog/tv/" + INTERNATIONAL_CATALOG + ".json", key, [], entries)[0], 404)

    def test_sports_catalog_al_kass_validation(self):
        from private_tv.server import build_sports, SPORTS_SOURCES, SPORTS_CATALOG, SPORTS_PREFIX
        self.assertEqual(len(SPORTS_SOURCES), 4)
        self.assertEqual(build_sports(lambda url: None), {})
        source = SPORTS_SOURCES[0][1]
        entries = build_sports(lambda url: url == source)
        identifier = SPORTS_PREFIX + "alkass1"
        self.assertIn(identifier, entries)
        token = "x" * 40
        base = "https://example.org"
        def read(endpoint, channels=None):
            return route("/" + token + "/" + endpoint, token, channels or [], entries, base)
        self.assertEqual(read("catalog/tv/" + SPORTS_CATALOG + ".json")[1]["metas"][0]["name"], "Al Kass 1")
        self.assertEqual(read("stream/tv/" + identifier + ".json")[1]["streams"][0]["url"], source)
        self.assertEqual(read("catalog/tv/international-hd.json")[1]["metas"], [])
        self.assertEqual(len(read("stream/tv/n1private:tv.json")[1]["streams"]), 1)
        self.assertEqual(len(read("stream/tv/n1private:tv.json", [{"name": "Al Kass 1", "url": source}])[1]["streams"]), 1)

    def test_live_artwork_news_and_rotana(self):
        import struct
        from private_tv.server import INTERNATIONAL_SOURCES, build_international, NEWS_CATALOG
        from private_tv import hd_catalog
        key = "x" * 40
        base = "https://example.org"
        status, png = route("/artwork/live-tv-v1.png", "", [])
        self.assertEqual(status, 200)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", png[16:24]), (1920, 1080))
        meta = route("/" + key + "/meta/tv/n1private:tv.json", key, [], base=base)[1]["meta"]
        self.assertEqual(meta["poster"], base + "/artwork/live-tv-v1.png")
        source = dict(INTERNATIONAL_SOURCES)["France 24 English"]
        entries = build_international(lambda url: url == source)
        self.assertEqual(route("/" + key + "/catalog/tv/" + NEWS_CATALOG + ".json", key, [], entries, base)[1]["metas"][0]["name"], "France 24 English")
        broken = {"name": "Rotana Khalijia", "url": "https://example.org/old.m3u8"}
        good = {"name": "Existing", "url": "https://example.org/live.m3u8"}
        self.assertEqual(route("/" + key + "/stream/tv/n1private:tv.json", key, [broken, good])[1]["streams"], [good])
        identifier = hd_catalog.PREFIX + "rotanakhalijia"
        hd = {identifier: ({"id": identifier, "name": "Rotana Khalijia", "type": "tv"}, "https://example.org/verified.m3u8")}
        self.assertEqual(route("/" + key + "/stream/tv/n1private:tv.json", key, [broken, good], hd)[1]["streams"][0]["url"], "https://example.org/verified.m3u8")

    def test_quran_hd_alternative_preserves_existing_route(self):
        from private_tv import hd_catalog
        key = "x" * 40
        base = "https://example.org"
        channels = [{"name": "Quran TV", "title": "Quran TV", "url": "https://example.org/quran.m3u8"}]
        path = "/" + key + "/stream/tv/n1private:tv.json"
        status, payload = route(path, key, channels, base=base)
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["streams"]), 1)
        self.assertEqual(payload["streams"][0]["url"], base + "/" + key + "/aloula/qurantv.m3u8")
        identifier = hd_catalog.PREFIX + "qurantv"
        hd = {identifier: ({"id": identifier, "name": "Quran TV", "type": "tv"}, "https://example.org/hd.m3u8")}
        streams = route(path, key, channels, hd, base)[1]["streams"]
        self.assertEqual(len(streams), 2)
        self.assertEqual(streams[0]["url"], "https://example.org/hd.m3u8")
        self.assertEqual(streams[1], payload["streams"][0])

    def test_kids_language_catalog_only_verified_streams(self):
        from private_tv.server import build_kids, KIDS_SOURCES, KIDS_PREFIX, KIDS_CATALOG
        key = "x" * 40
        base = "https://example.org"
        path = "/" + key + "/"
        source = dict(KIDS_SOURCES)["Gulli (French)"]
        entries = build_kids(lambda url: url == source)
        self.assertEqual(len(entries), 1)
        identifier = next(iter(entries))
        self.assertTrue(identifier.startswith(KIDS_PREFIX))
        status, catalog = route(path + "catalog/tv/" + KIDS_CATALOG + ".json", key, [], entries, base)
        self.assertEqual(status, 200)
        self.assertEqual([m["name"] for m in catalog["metas"]], ["Gulli (French)"])
        self.assertEqual(route(path + "stream/tv/" + identifier + ".json", key, [], entries, base)[1]["streams"][0]["url"], source)
        good = {"name": "Existing", "url": "https://example.org/old.m3u8"}
        streams = route(path + "stream/tv/n1private:tv.json", key, [good], entries, base)[1]["streams"]
        self.assertEqual(streams[1], good)
        self.assertEqual(streams[0]["url"], source)
        self.assertEqual(build_kids(lambda url: False), {})

    def test_selector_group_order_preserves_urls_and_backup(self):
        from private_tv.server import selector_order
        names = ["Clan (Spanish)", "Unknown", "CNBC Arabia", "MBC Drama",
                 "Al Jazeera English", "Quran TV", "Saudi TV (Globecast 360p)",
                 "Saudi TV", "Gulli (French)", "Quran TV (HD)", "Al Kass 1",
                 "Sharjah TV", "Roya", "Bahrain TV", "Asharq Discovery"]
        streams = [{"name": name, "url": "https://example.org/" + str(i)} for i, name in enumerate(names)]
        ordered = selector_order(streams)
        self.assertEqual([s["name"] for s in ordered], [
            "Saudi TV", "Saudi TV (Globecast 360p)", "Quran TV (HD)", "Quran TV",
            "MBC Drama", "Al Jazeera English", "CNBC Arabia", "Asharq Discovery",
            "Sharjah TV", "Bahrain TV", "Roya", "Al Kass 1", "Gulli (French)",
            "Clan (Spanish)", "Unknown"])
        self.assertCountEqual([s["url"] for s in ordered], [s["url"] for s in streams])

    def test_cbs_news_only_visible_when_validated(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, NEWS_CATALOG
        sources = [url for name, url in INTERNATIONAL_SOURCES if name == "CBS News 24/7"]
        self.assertEqual(len(sources), 2)
        entries = build_international(lambda url: url == sources[0])
        key = "x" * 40
        path = "/" + key + "/"
        self.assertEqual([m["name"] for m in route(path + "catalog/tv/" + NEWS_CATALOG + ".json", key, [], entries)[1]["metas"]], ["CBS News 24/7"])
        self.assertEqual(route(path + "stream/tv/n1private:tv.json", key, [], entries)[1]["streams"][0]["url"], sources[0])
        self.assertEqual(route(path + "catalog/tv/" + NEWS_CATALOG + ".json", key, [], {})[1]["metas"], [])

    def test_cheddar_news_only_visible_when_validated(self):
        from private_tv.server import build_economy, ECONOMY_SOURCES, ECONOMY_CATALOG
        source = dict(ECONOMY_SOURCES)["Cheddar News"]
        self.assertEqual(source, "https://hls.livecdn.io/cheddar.com/cheddar/playlist.m3u8")
        entries = build_economy(lambda url: url == source)
        key = "x" * 40
        path = "/" + key + "/"
        self.assertEqual([m["name"] for m in route(path + "catalog/tv/" + ECONOMY_CATALOG + ".json", key, [], entries)[1]["metas"]], ["Cheddar News"])
        self.assertEqual(route(path + "stream/tv/n1private:tv.json", key, [], entries)[1]["streams"][0]["url"], source)
        self.assertEqual(route(path + "catalog/tv/" + ECONOMY_CATALOG + ".json", key, [], {})[1]["metas"], [])

    def test_drama_catalog_filters_verified_requested_channels(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, DRAMA_CATALOG
        urls = dict(INTERNATIONAL_SOURCES)
        accepted = {urls["TF1 Series Films"], urls["Kanal D"], urls["DW English"]}
        entries = build_international(lambda url: url in accepted)
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + DRAMA_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, {"TF1 Series Films", "Kanal D"})
        self.assertEqual(route(path, key, [], {})[1]["metas"], [])

    def test_french_and_spanish_news_only_visible_when_validated(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, NEWS_CATALOG
        selected = {url for name, url in INTERNATIONAL_SOURCES if name in {"BFMTV", "Canal 24 Horas"}}
        entries = build_international(lambda url: url in selected)
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + NEWS_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, {"BFMTV", "Canal 24 Horas"})
        self.assertEqual(route(path, key, [], {})[1]["metas"], [])

    def test_culture_channels_only_visible_when_validated(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, INTERNATIONAL_CATALOG
        selected = {url for name, url in INTERNATIONAL_SOURCES if name in {"France 3", "Canal Sur Andalucia"}}
        self.assertEqual(len(selected), 2)
        entries = build_international(lambda url: url in selected)
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + INTERNATIONAL_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, {"France 3", "Canal Sur Andalucia"})
        self.assertEqual(route(path, key, [], {})[1]["metas"], [])

    def test_world_life_catalog_only_includes_validated_matching_channels(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, WORLD_LIFE_CATALOG
        urls = {url for name, url in INTERNATIONAL_SOURCES if name in {"Travelxp France", "NHK World Japan", "CBS News 24/7"}}
        entries = build_international(lambda url: url in urls)
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + WORLD_LIFE_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, {"Travelxp France", "NHK World Japan"})
        self.assertEqual(route(path, key, [], {})[1]["metas"], [])

    def test_world_life_expansion_filters_verified_sources(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, WORLD_LIFE_CATALOG
        requested = {"JOURNY TV", "PBS Travel", "Xplore", "K Food by CJ ENM", "Localish", "Maldives TV"}
        sources = dict(INTERNATIONAL_SOURCES)
        self.assertTrue(requested.issubset(sources))
        accepted = {sources[name] for name in requested - {"Xplore"}}
        entries = build_international(lambda url: url in accepted)
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + WORLD_LIFE_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, requested - {"Xplore"})

    def test_us_lifestyle_catalog_requires_validation(self):
        from private_tv.server import build_international, INTERNATIONAL_SOURCES, WORLD_LIFE_CATALOG
        requested = {"Home.Made.Nation", "Homeful", "Tastemade Home", "Tastemade Travel", "The Design Network", "The Martha Stewart Channel", "This Old House Makers"}
        sources = dict(INTERNATIONAL_SOURCES)
        self.assertTrue(requested.issubset(sources))
        approved = requested - {"Homeful"}
        entries = build_international(lambda url: url in {sources[name] for name in approved})
        key = "x" * 40
        path = "/" + key + "/catalog/tv/" + WORLD_LIFE_CATALOG + ".json"
        status, result = route(path, key, [], entries)
        self.assertEqual(status, 200)
        self.assertEqual({m["name"] for m in result["metas"]}, approved)

    def test_topic_catalogs_preserve_selector_and_existing_ids(self):
        from private_tv.server import CATALOG, CHANNEL_PREFIX, INTERNATIONAL_PREFIX
        token = "x" * 40
        base = "https://example.org"
        original = {"name": "Bahrain TV", "title": "Bahrain TV", "url": base + "/bahrain.m3u8"}
        cooking = {"name": "TV5MONDE Chefs", "url": base + "/chefs.m3u8"}
        identifier = INTERNATIONAL_PREFIX + "tv5mondechefs"
        hd = {identifier: ({"id": identifier, "type": "tv", "name": "TV5MONDE Chefs"}, cooking["url"])}
        def read(endpoint):
            return route("/" + token + "/" + endpoint, token, [original, cooking], hd, base)
        manifest = read("manifest.json")[1]
        self.assertEqual([catalog["id"] for catalog in manifest["catalogs"]], [CATALOG])
        self.assertIn(CHANNEL_PREFIX, manifest["resources"][1]["idPrefixes"])
        self.assertEqual(read("catalog/tv/gulf-middle-east.json")[1]["metas"][0]["id"], CHANNEL_PREFIX + "bahraintv")
        self.assertEqual(read("stream/tv/" + CHANNEL_PREFIX + "bahraintv.json")[1]["streams"], [original])
        self.assertEqual(read("meta/tv/" + CHANNEL_PREFIX + "bahraintv.json")[1]["meta"]["name"], "Bahrain TV")
        self.assertEqual(read("catalog/tv/food-cooking.json")[1]["metas"], [hd[identifier][0]])
        self.assertEqual(read("catalog/tv/nature-wildlife.json")[1]["metas"], [])
        self.assertCountEqual(read("stream/tv/n1private:tv.json")[1]["streams"], [original, cooking])
        self.assertEqual(route("/wrong/catalog/tv/gulf-middle-east.json", token, [original], hd)[0], 404)
        self.assertEqual(read("stream/tv/" + CHANNEL_PREFIX + "unknown.json")[0], 404)

    def test_compact_channel_artwork(self):
        import struct
        import zlib
        from unittest.mock import patch
        from private_tv.live_artwork import chunk
        from private_tv.channel_artwork import normalize, decode_png
        from private_tv.server import CHANNEL_LOGOS, COMPACT_ARTWORK
        from private_tv import hd_catalog
        raw = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(b"\x00" + bytes([255, 0, 0, 255])*2)) + chunk(b"IEND", b""))
        png = normalize(raw)
        w, h, rgba = decode_png(png)
        self.assertEqual((w, h), (640, 360))
        self.assertEqual(rgba[3], 0)
        self.assertEqual(rgba[(180*w+320)*4:(180*w+320)*4+4], bytes([255,0,0,255]))
        self.assertEqual(sum(a > 0 for a in rgba[3::4]), 384*192)
        token = "x"*40
        base = "https://example.org"
        slug = hd_catalog.PREFIX + "mbc1"
        source = base + "/live.m3u8"
        original = {"id": slug, "name": "MBC 1", "type": "tv", "genres": ["MBC Group"]}
        hd = {slug: (original, source)}
        status, data = route("/"+token+"/catalog/tv/mbc-hd.json",token,[],hd,base)
        url = base + COMPACT_ARTWORK + "mbc1.png"
        self.assertEqual(status, 200)
        self.assertEqual(data["metas"][0]["poster"], url)
        self.assertEqual(data["metas"][0]["logo"], url)
        self.assertNotIn("poster", original)
        self.assertEqual(route("/"+token+"/meta/tv/"+slug+".json",token,[],hd,base)[1]["meta"],data["metas"][0])
        with patch("private_tv.server.compact_logo", return_value=png):
            self.assertEqual(route(COMPACT_ARTWORK+"mbc1.png","",[]), (200,png))
        with patch("private_tv.server.compact_logo", side_effect=ValueError("Unavailable")):
            self.assertEqual(route(COMPACT_ARTWORK+"mbc1.png","",[]), (302,{"location":CHANNEL_LOGOS["mbc1"]}))
        self.assertEqual(route(COMPACT_ARTWORK+"unknown.png","",[])[0],404)

    def test_clean_tv_layout_preserves_single_selector_and_channel_routes(self):
        from private_tv.server import MBC_CATALOG, ITEM, INTERNATIONAL_PREFIX
        from private_tv import hd_catalog
        token = "x"*40
        base = "https://example.org"
        mbc = {"name": "MBC 1", "title": "MBC 1", "url": base+"/mbc.m3u8"}
        news = {"name": "CBS News 24/7", "title": "CBS News 24/7", "url": base+"/news.m3u8"}
        mbc_id = hd_catalog.PREFIX+"mbc1"
        news_id = INTERNATIONAL_PREFIX+"cbsnews247"
        hd = {mbc_id: ({"id":mbc_id,"name":"MBC 1","type":"tv","genres":["MBC Group"]},mbc["url"]),
              news_id: ({"id":news_id,"name":news["name"],"type":"tv"},news["url"])}
        def read(endpoint):
            return route("/"+token+"/"+endpoint,token,[mbc,news],hd,base)
        cards = read("catalog/tv/private-live.json")[1]["metas"]
        self.assertEqual([m["id"] for m in cards],[ITEM])
        self.assertEqual([m["id"] for m in read("catalog/tv/"+MBC_CATALOG+".json")[1]["metas"]],[mbc_id])
        self.assertCountEqual(read("stream/tv/"+ITEM+".json")[1]["streams"],[mbc,news])
        self.assertEqual(len(read("stream/tv/"+news_id+".json")[1]["streams"]),1)
        self.assertEqual(read("stream/tv/"+ITEM+":switch:"+MBC_CATALOG+".json")[0],404)
