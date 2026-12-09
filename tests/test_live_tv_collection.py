import json
import tempfile
import unittest
from pathlib import Path
from live_tv_collection import install, validate, ITEM, UPSTREAM, PRESETS, ADDON_ID, PRIVATE_ADDON_ID, PRIVATE_CATALOG, PRIVATE_CATALOGS

class LiveTVCollectionTests(unittest.TestCase):
    def documents(self):
        meta = {"id": ITEM, "type": "tv", "name": "TV", "poster": UPSTREAM + "/logos/tv.png"}
        streams = [{"name": str(i), "title": str(i), "url": f"https://example.org/{i}.m3u8"} for i in range(39)]
        streams.append({"name": "ATV (Test)", "title": "ATV (Test)", "ytId": "tUjC5Z1X96Q"})
        return {"metas": [meta]}, {"meta": meta}, {"streams": streams}

    def test_mirror_preserves_streams_and_collection_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            manifest = {"id": ADDON_ID, "description": "Test", "types": ["movie", "series"], "resources": ["catalog"], "catalogs": [{"id": "existing", "type": "movie"}]}
            (root / "manifest.json").write_text(json.dumps(manifest))
            (root / "status.json").write_text("{}")
            source = {"addonId": "com.n1.saudi-live", "type": "tv", "catalogId": "saudi-live"}
            for f in PRESETS:
                (root / f).write_text(json.dumps([{"folders": [{"title": "TV", "catalogSources": [source], "sources": [source]}]}]))
            catalog, detail, streams = self.documents()
            install(root, lambda p: {"catalog": catalog, "meta": detail, "stream": streams}[p.split("/")[0]])
            self.assertEqual(json.loads((root / "stream/tv/n1live:tv.json").read_text()), streams)
            new = json.loads((root / "manifest.json").read_text())
            self.assertEqual(new["catalogs"][0], manifest["catalogs"][0])
            self.assertFalse(new["catalogs"][-1]["showInHome"])
            for f in PRESETS:
                folder = json.loads((root / f).read_text())[0]["folders"][0]
                self.assertEqual(folder["title"], "LIVE")
                self.assertTrue(folder["coverImageUrl"].endswith("/covers/live.png"))
                for field in ("sources", "catalogSources"):
                    self.assertEqual(folder[field][0]["addonId"], PRIVATE_ADDON_ID)
                    self.assertEqual(folder[field][0]["catalogId"], PRIVATE_CATALOG)
                    self.assertEqual(tuple(s["catalogId"] for s in folder[field]), PRIVATE_CATALOGS)
                    self.assertTrue(all(s["addonId"] == PRIVATE_ADDON_ID for s in folder[field]))

            from PIL import Image
            with Image.open(root / "covers/live.png") as cover:
                self.assertEqual(cover.size, (1280, 720))

    def test_incomplete_snapshot_rejected(self):
        catalog, detail, streams = self.documents()
        streams["streams"].pop(0)
        with self.assertRaises(ValueError):
            validate(catalog, detail, streams)
