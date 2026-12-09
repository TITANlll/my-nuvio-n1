import unittest
from unittest.mock import patch
from ai_search import server as s

class SearchTests(unittest.TestCase):
    def test_search_only(self):
        status, manifest = s.route("/manifest.json")
        self.assertEqual(status, 200)
        self.assertEqual(manifest["resources"], ["catalog"])
        self.assertEqual(len(manifest["catalogs"]), 2)
        self.assertTrue(all(c["extra"] == [{"name":"search","isRequired":True}] and not c["showInHome"] for c in manifest["catalogs"]))
        self.assertEqual(s.route("/catalog/movie/n1-ai-search.json"), (200, {"metas":[]}))
        self.assertEqual(s.route("/stream/movie/tt12345.json")[0], 404)
    def test_encoded_search(self):
        with patch.object(s, "search", return_value=[]) as search:
            s.route("/catalog/movie/n1-ai-search/search=%D9%81%D9%8A%D9%84%D9%85%20%D9%81%D8%B6%D8%A7%D8%A1.json")
            search.assert_called_once_with("movie", "فيلم فضاء")
    def test_verified_ids_and_animation_filter(self):
        item = {"id":"tt1234567","type":"movie","name":"Space Journey","genres":["Sci-Fi"]}
        self.assertEqual(s.clean_meta(item,"movie")["id"],item["id"])
        self.assertIsNone(s.clean_meta(dict(item,genres=["Animation"]),"movie"))
        self.assertIsNone(s.clean_meta(dict(item,id="fake"),"movie"))
    def test_original_title_precedence(self):
        item = {"id":"tt1234567","type":"movie","name":"Interstellar"}
        other = {"id":"tt7654321","type":"movie","name":"Gravity"}
        with patch.object(s,"cached_semantic",return_value=(other,item)), patch.object(s,"direct_title",return_value=[item]):
            self.assertEqual(s.search("movie","Interstellar"),[item,other])
    def test_arabic_aliases(self):
        self.assertIn("space",s.expanded("فيلم عن الفضاء"))

if __name__ == "__main__":
    unittest.main()
