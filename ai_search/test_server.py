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
        item = {"id":"tt1234567","type":"movie","name":"Interstellar","poster":"https://example.org/interstellar.jpg"}
        other = {"id":"tt7654321","type":"movie","name":"Gravity","poster":"https://example.org/gravity.jpg"}
        with patch.object(s,"cached_semantic",return_value=(other,item)), patch.object(s,"direct_title",return_value=[item]):
            self.assertEqual(s.search("movie","Interstellar"),[item,other])
    def test_arabic_aliases(self):
        self.assertIn("space",s.expanded("فيلم عن الفضاء"))

    def test_tmdb_structured_query(self):
        from ai_search import tmdb
        filters = tmdb.intent("Saudi comedy series 2026", "series")
        self.assertEqual(filters["country"], "SA")
        self.assertEqual(filters["genres"], [35])
        self.assertEqual(filters["year"], "2026")
        arabic = tmdb.intent("مسلسل تركي كوميدي", "series")
        self.assertEqual(arabic["original_language"], "tr")
        self.assertEqual(arabic["language"], "ar-SA")
        self.assertEqual(arabic["genres"], [35])

    def test_tmdb_preview_uses_imdb_id_and_blocks_animation(self):
        from ai_search import tmdb
        raw = {"id":123,"title":"Space Film","genre_ids":[878],"release_date":"2025-01-01",
               "poster_path":"/space.jpg","overview":"A space mission"}
        with patch.object(tmdb,"external_id",return_value="tt1234567"):
            item=tmdb.preview("movie",raw)
            self.assertEqual(item["id"],"tt1234567")
            self.assertEqual(item["releaseInfo"],"2025")
            self.assertEqual(item["poster"],"https://image.tmdb.org/t/p/w500/space.jpg")
            self.assertIsNone(tmdb.preview("movie",dict(raw,genre_ids=[16])))
            self.assertIsNone(tmdb.preview("movie",dict(raw,adult=True)))
        with patch.object(tmdb,"external_id",return_value=None):
            self.assertIsNone(tmdb.preview("movie",raw))

    def test_live_discovery_priority_and_duplicate_removal(self):
        from ai_search import tmdb
        live = {"id":"tt1234567","type":"series","name":"Saudi Comedy","releaseInfo":"2026","poster":"https://example.org/saudi.jpg"}
        other = {"id":"tt7654321","type":"series","name":"Other","releaseInfo":"2026","poster":"https://example.org/other.jpg"}
        with patch.object(tmdb,"enabled",return_value=True), patch.object(tmdb,"search",return_value=(live,)), patch.object(s,"cached_semantic",return_value=(other,live)), patch.object(s,"direct_title",return_value=[]):
            self.assertEqual(s.search("series","Saudi comedy series 2026"),[live,other])

    def test_voice_search_fallback_before_index_ready(self):
        item = {"id":"tt1234567","type":"movie","name":"Cat Movie","poster":"https://example.org/cat.jpg"}
        self.assertEqual(s.title_query("I need the cat movie"),"cat")
        with patch.object(s,"cached_semantic",return_value=()), patch.object(s,"direct_title",return_value=[item]) as direct:
            self.assertEqual(s.search("movie","I need the cat movie"),[item])
            direct.assert_called_once_with("movie","cat")

    def test_encoded_separator(self):
        with patch.object(s,"search",return_value=[]) as search:
            s.route("/catalog/movie/n1-ai-search/search%3DI%20need%20the%20cat%20movie.json")
            search.assert_called_once_with("movie","I need the cat movie")

    def test_cat_title_priority_with_semantic_fallback(self):
        cat={"id":"tt1234567","type":"movie","name":"A Cat Movie","poster":"https://example.org/cat.jpg"}
        other={"id":"tt7654321","type":"movie","name":"Other Movie","poster":"https://example.org/other.jpg"}
        with patch.object(s,"cached_semantic",return_value=(other,)),patch.object(s,"direct_title",return_value=[cat]):
            self.assertEqual(s.search("movie","I need the cat movie"),[cat])

    def test_subject_relevance_and_movie_only(self):
        cat={"id":"tt1234567","type":"movie","name":"The Adventure","description":"A kitten is lost in the city.","poster":"https://example.org/a.jpg"}
        catch={"id":"tt7654321","type":"movie","name":"Catch Me If You Can","description":"A con artist evades the FBI.","poster":"https://example.org/b.jpg"}
        catching={"id":"tt1234568","type":"movie","name":"Catching Fire","description":"A rebellion begins.","poster":"https://example.org/c.jpg"}
        self.assertEqual(s.subject_intent("movies about cats"),"cat")
        self.assertEqual(s.subject_intent("فيلم عن القطط"),"cat")
        self.assertEqual(s.subject_intent("Catwoman"),None)
        with patch.object(s,"cached_semantic",return_value=(catch,cat)),patch.object(s,"direct_title",return_value=[catch,catching]):
            self.assertEqual(s.search("movie","I need the cat movie"),[cat])
            self.assertEqual(s.search("series","I need the cat movie"),[])

    def test_search_only_animation_and_garfield_coverage(self):
        garfield={"id":"tt5779228","type":"movie","name":"The Garfield Movie","genres":["Animation","Family"],"poster":"https://example.org/garfield.jpg"}
        unknown=dict(garfield,id="tt1234567",name="Other")
        self.assertIsNotNone(s.clean_meta(garfield,"movie"))
        self.assertIsNone(s.clean_meta(unknown,"movie"))
        self.assertIsNotNone(s.clean_meta(unknown,"movie",trusted_animation=True))
        self.assertIsNone(s.clean_meta(dict(unknown,genres=["Anime"]),"movie",trusted_animation=True))
        self.assertGreater(s.subject_evidence(garfield,"cat"),0)
        with patch.object(s,"get_json",return_value={"meta":garfield}):
            self.assertEqual(s.verified_movie(garfield["id"])["id"],garfield["id"])
        with patch.object(s,"cached_semantic",return_value=(garfield,)),patch.object(s,"direct_title",return_value=[]):
            self.assertEqual(s.search("movie","I need the cat movie"),[garfield])

if __name__ == "__main__":
    unittest.main()
