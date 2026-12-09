import contextlib
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import generate as g
from netflix_everything import (rank_label, safe_tmdb_image_url,
                                score_label, status_label, style_netflix_catalog)
from netflix_home_rows import build_netflix_release_rows
from netflix_public_rows import build_public_netflix_rows
from netflix_sources import NetflixTitle, parse_saudi_genre_rows


class NetflixEverythingTests(unittest.TestCase):
    def test_real_public_page_rows_have_documented_sources_and_distinct_ids(self):
        rows = build_public_netflix_rows()
        self.assertEqual(len(rows), 13)
        self.assertEqual(len({r["id"] for r in rows}), 13)
        self.assertTrue(all(r["mode"] == "netflix_public" for r in rows))
        self.assertTrue(all(r["group"] == "Netflix Saudi" for r in rows))
        self.assertTrue(all(r["snapshot_date"] == "2026-11-16" for r in rows))
        self.assertTrue(all(r["source_url"].startswith("https://www.netflix.com/sa-en/")
                            for r in rows))
        self.assertTrue(all(len(r["titles"]) >= 10 for r in rows if r['minimum_items'] == 5))
        self.assertTrue(all(r['snapshot_max_age'] == 7 for r in rows
                            if r['source_row'] == 'New on Netflix'))

    def test_public_page_resolution_keeps_source_order_and_skips_ambiguity(self):
        spec = build_public_netflix_rows()[0]
        ids = {title: number for number, title in enumerate(spec["titles"], start=1)}
        def find(kind, title, **kw):
            if title == spec["titles"][2]:
                return None
            return {"id": ids[title], "name": title, "vote_average": 7.1}
        def preview(kind, item, **kw):
            return {"id": "tt" + str(item["id"]).zfill(7), "type": "series",
                    "name": item["name"], "description": "A plot synopsis."}
        with patch.object(g, "netflix_genre_rows", return_value={}), \
                patch.object(g, "match_netflix_chart_title", side_effect=find), \
                patch.object(g, "preview", side_effect=preview):
            items, note = g.fetch_public_netflix(spec)
        self.assertEqual(note, "")
        self.assertEqual(items[0]["name"], spec["titles"][0])
        self.assertNotIn(spec["titles"][2], [p["name"] for p in items])
        self.assertEqual(items[0]["description"], "A plot synopsis.")
        self.assertNotIn("Original chart position #", items[0]["description"])
        self.assertLessEqual(len(items), g.NETFLIX_LIMIT)

    def test_family_rows_expand_all_public_sections_without_global_cap(self):
        for spec in build_public_netflix_rows():
            if spec['id'] not in g.NETFLIX_FAMILY_IDS:
                continue
            titles = [NetflixTitle(f'Family {n}', n, kind=spec['type'])
                      for n in range(1, 102)]
            sections = {'Your Next Watch': titles[:55],
                        'More to Explore': titles[50:]}
            def resolve(kind, title):
                return {'id': f'tt{title.netflix_id:07}',
                        '_genre_ids': [16],
                        '_original_language': 'ja' if title.netflix_id == 1 else 'en'}
            with patch.object(g, 'netflix_genre_rows', return_value=sections), \
                    patch.object(g, 'resolve_netflix_title', side_effect=resolve) as match:
                rows, reason = g.fetch_public_netflix(spec)
            self.assertEqual(reason, '')
            self.assertEqual(len(rows), 100)
            self.assertEqual(match.call_count, 101)
            self.assertEqual(rows[0]['id'], 'tt0000002')
            self.assertEqual(rows[-1]['id'], 'tt0000101')
            self.assertTrue(g.animation_allowed(spec, rows[0]))
            self.assertFalse(g.animation_allowed({'id': 'unrelated'}, rows[0]))

    def test_no_fabricated_public_titles_when_tmdb_cannot_match(self):
        spec = build_public_netflix_rows()[1]
        with patch.object(g, "netflix_genre_rows", return_value={}), \
                patch.object(g, "match_netflix_chart_title", return_value=None):
            items, reason = g.fetch_public_netflix(spec)
        self.assertEqual(items, [])
        self.assertIn("Fewer than 5", reason)

    def test_public_page_extracts_only_saudi_titles_in_page_order(self):
        title = 'https://occ-0-4249-2164.1.nflxso.net/dnm/api/v6/example.jpg?r=079'
        page = f'''<div data-uia="locp-collections-title-row"><h2>Kids &amp; Family</h2>
          <li><a href="https://www.netflix.com/sa-en/title/123" aria-label="Go to First">
              <span style="background-image:url({title})"></span></a></li>
          <li><a href="/us-en/title/456" aria-label="Go to Other country">Other country</a></li>
          <li><a href="/sa-en/title/789" aria-label="Go to Second">Second</a></li></div>'''
        rows = parse_saudi_genre_rows(page)
        self.assertEqual(rows['Kids & Family'], [NetflixTitle('First', 123, poster=title),
                                                 NetflixTitle('Second', 789)])

    def test_new_on_netflix_only_uses_first_party_matching_media_types(self):
        spec = next(row for row in build_public_netflix_rows()
                    if row['id'] == 'netflix_sa_public_arab_new_movies')
        rows = [NetflixTitle('Newest TV', 10, kind='series'),
                NetflixTitle('Unknown media type', 11),
                NetflixTitle('Newest Movie', 12, kind='movie')]
        with patch.object(g, 'netflix_genre_rows', return_value={'New on Netflix': rows}), \
                patch.object(g, 'enrich_from_imdb', return_value=None), \
                patch.object(g, 'match_netflix_chart_title', return_value={'id': 12}) as resolve, \
                patch.object(g, 'preview', return_value={'id': 'tt1234567'}):
            self.assertEqual(g.fetch_public_netflix(spec), ([{'id': 'tt1234567'}], ''))
        self.assertEqual(resolve.call_args.args, ('movie', rows[2].name))

    def test_recent_editorial_fallback_expires_when_live_row_is_missing(self):
        spec = next(row for row in build_public_netflix_rows()
                    if row['id'] == 'netflix_sa_public_arab_new_movies')
        with patch.object(g, 'netflix_genre_rows', return_value={}), \
                patch.object(g, 'tmdb', return_value={'results': []}), \
                patch.object(g, 'TODAY', date(2026, 11, 16)):
            rows, reason = g.fetch_public_netflix(spec)
        self.assertEqual(reason, '')
        self.assertEqual([row['id'] for row in rows], ['tt43738050'])
        self.assertNotIn('snapshot', rows[0]['description'])
        with patch.object(g, 'netflix_genre_rows', return_value={}), \
                patch.object(g, 'tmdb') as tmdb, \
                patch.object(g, 'TODAY', date(2026, 11, 24)):
            rows, reason = g.fetch_public_netflix(spec)
        self.assertEqual(rows, [])
        self.assertIn('expired', reason)
        tmdb.assert_not_called()

    def test_unlocalized_link_requires_saudi_market_on_genre_page(self):
        row = '''<div data-uia="locp-collections-title-row"><h2>New on Netflix</h2>
          <a href="/title/123" aria-label="Go to New Film">New Film</a></div>'''
        for price in ('SAR 35', 'USD 9'):
            data = {'data': {
                'movie': {'__typename': 'Movie', 'videoId': 123},
                'ROOT_QUERY': {'growthPlans': {'plans': [{'price': {'priceFormatted': price}}]}},
            }}
            page = row + 'netflix.reactContext.models.graphql = JSON.parse(' + repr(json.dumps(data)) + ')'
            expected = {'New on Netflix': [NetflixTitle('New Film', 123, kind='movie')]} if price.startswith('SAR') else {}
            self.assertEqual(parse_saudi_genre_rows(page), expected)

    def test_release_rows_use_saudi_availability_and_real_season_start(self):
        _, series = build_netflix_release_rows()
        found = [{'id': n, 'original_language': language} for n, language in
                 [(1, 'ar'), (2, 'ar'), (3, 'en'), (4, 'ar')]]
        records = {
            1: {'first_air_date': '2021-03-01', 'seasons': [{'season_number': 2, 'air_date': '2026-11-12'}],
                'networks': [{'name': 'Shasha'}], 'production_companies': [{'name': 'Shasha Studios'}]},
            2: {'first_air_date': '2024-07-02', 'seasons': [{'season_number': 1, 'air_date': '2024-07-02'}],
                'last_episode_to_air': {'air_date': '2026-11-14'}},
            4: {'first_air_date': '2026-11-15', 'seasons': [{'season_number': 1, 'air_date': '2026-11-15'}]},
        }
        with patch.object(g, 'TODAY', date(2026, 11, 16)), \
                patch.object(g, 'fetch_discover', return_value=('tv', found)) as discover, \
                patch.object(g, 'details', side_effect=lambda kind, id: records[id]), \
                patch.object(g, 'preview', side_effect=lambda kind, item, **kw: {
                    'id': f'tt{item["id"]:07}', 'description': kw['verified_note']}):
            rows, reason = g.catalog(series)
        self.assertEqual(reason, '')
        self.assertEqual([row['id'] for row in rows], ['tt0000004', 'tt0000001', 'tt0000002'])
        self.assertIn('2024-07-02', rows[2]['description'])
        self.assertIn('Season 2 premiere 2026-11-12', rows[1]['description'])
        self.assertIn('Networks: Shasha', rows[1]['description'])
        self.assertIn('Production: Shasha Studios', rows[1]['description'])
        for call, field in zip(discover.call_args_list, ('first_air_date', 'air_date')):
            params = call.args[0]['params']
            self.assertEqual((params['watch_region'], params['with_watch_providers']), ('SA', '8'))
            self.assertEqual(params[field + '.gte'], '2021-11-17')
            self.assertEqual(params[field + '.lte'], '2026-11-16')

    def test_new_and_noteworthy_rows_keep_new_titles_first(self):
        for spec in build_public_netflix_rows():
            if spec['source_row'] != 'New on Netflix':
                continue
            with patch.object(g, 'fetch_public_netflix', side_effect=[
                    ([{'id': 'new'}], ''), ([{'id': 'pick'}, {'id': 'new'}], '')]) as fetch:
                rows, reason = g.catalog(spec)
            self.assertEqual(rows, [{'id': 'new'}, {'id': 'pick'}])
            self.assertEqual(reason, '')
            self.assertEqual(fetch.call_args.args[0]['type'], spec['type'])

    def test_digital_release_must_be_in_saudi_arabia_and_have_the_digital_type(self):
        with patch.object(g, 'tmdb', return_value={'results': [
                {'iso_3166_1': 'SA', 'release_dates': [
                    {'type': 3, 'release_date': '2026-11-16T00:00:00Z'},
                    {'type': 4, 'release_date': '2026-11-09T00:00:00Z'}]},
                {'iso_3166_1': 'AE', 'release_dates': [
                    {'type': 4, 'release_date': '2026-11-12T00:00:00Z'}]},
        ]}):
            self.assertEqual(g.netflix_release_dates('movie', {'id': 75, 'release_date': '2015-01-01'}, True),
                             [('2015-01-01', 'Film release'), ('2026-11-09', 'Saudi digital release')])

    def test_style_restricted_to_netflix_and_valid_image_sources(self):
        valid = "https://image.tmdb.org/t/p/w500/example.jpg"
        invalid = "https://wrong.org/a.jpg"
        self.assertTrue(safe_tmdb_image_url(valid))
        self.assertFalse(safe_tmdb_image_url(invalid))
        self.assertFalse(safe_tmdb_image_url("file:///etc/passwd"))
        self.assertFalse(safe_tmdb_image_url("https://image.tmdb.org.evil.org/t/p/w500/a.jpg"))
        self.assertFalse(safe_tmdb_image_url(valid + "?token=secret"))
        self.assertEqual(score_label({"_tmdb_score": 8.53}), "TMDB 8.5")
        self.assertIsNone(score_label({"_tmdb_score": 55}))
        self.assertEqual(rank_label({"description": "Original chart position #6"},
                                    {"mode": "netflix_official"}), 6)
        self.assertIsNone(rank_label({"description": "Original chart position #6"},
                                     {"mode": "netflix_public"}))
        untouched = [{"id": "tt1234567", "poster": valid, "_tmdb_score": 8.0}]
        with tempfile.TemporaryDirectory() as temp:
            result = style_netflix_catalog(Path(temp),
                {"type": "movie", "group": "Shahid Arabic Exclusives"}, untouched,
                "https://example.org", {})
        self.assertIs(result, untouched)
        self.assertEqual(untouched[0]["poster"], valid)

    def test_native_toptoday_poster_url_instead_of_custom_art(self):
        from netflix_everything import top_today_poster_url, TOPTODAY_BASE
        self.assertEqual(
            top_today_poster_url(84773, "series", rank=1, tag="new_season"),
            TOPTODAY_BASE + "/poster/84773.jpg?type=series&tag=new_season&rank=1&lang=en&logos=1&textless=1&titleStyle=gradient-v9"
        )
        rows = [{"id":"tt1234567", "type":"movie", "_tmdb_id":1368337,
                 "_tmdb_score":7.9, "poster":"https://image.tmdb.org/t/p/w500/x.jpg",
                 "description":"Original chart position #2"}]
        with tempfile.TemporaryDirectory() as tmp:
            style_netflix_catalog(Path(tmp), {"type":"movie",
                "group":"Netflix Saudi","mode":"netflix_official"}, rows,
                "https://example.org", {})
        self.assertEqual(rows[0]["poster"],
            TOPTODAY_BASE + "/poster/1368337.jpg?type=movie&tag=now_streaming&rank=2&lang=en&logos=1&textless=1&titleStyle=gradient-v9")
        self.assertNotIn("_tmdb_id", rows[0])
        self.assertNotIn("_tmdb_score", rows[0])

    def test_native_toptoday_url_validates_id_and_falls_back(self):
        from netflix_everything import top_today_poster_url
        self.assertIsNone(top_today_poster_url("84773", "series"))
        self.assertIsNone(top_today_poster_url(0, "series"))
        self.assertIsNone(top_today_poster_url(84773, "tv"))
        self.assertIsNone(top_today_poster_url(84773, "series", rank=11))
        self.assertIsNone(top_today_poster_url(84773, "series", tag="fake_premiere"))
        source="https://image.tmdb.org/t/p/w500/x.jpg"
        rows=[{"id":"tt1234567","type":"movie","poster":source}]
        with tempfile.TemporaryDirectory() as temp:
            style_netflix_catalog(Path(temp),
                {"group":"Netflix Saudi","type":"movie","mode":"netflix_public"},
                rows,"https://example.org")
        self.assertEqual(rows[0]["poster"],source)

    def test_status_labels_need_evidence_and_never_invent_a_premiere(self):
        fresh = (date.today() - __import__('datetime').timedelta(days=5)).isoformat()
        old = (date.today() - __import__('datetime').timedelta(days=90)).isoformat()
        spec = {'mode': 'netflix_public', 'group': 'Netflix Saudi'}
        self.assertEqual(status_label({}, spec, 3), "Top 10 in Saudi Arabia")
        self.assertEqual(status_label({'description': 'Season 3 premiere ' + fresh},
                                      spec, None), "New Season")
        self.assertEqual(status_label({'description': 'Series premiere ' + fresh},
                                      spec, None), "New Series")
        self.assertEqual(status_label({'description': 'Season 3 premiere ' + old},
                                      spec, None), "Now Streaming")
        self.assertEqual(status_label({'description': 'Some popular show'},
                                      spec, None), "Now Streaming")
        self.assertEqual(status_label({'description': ''},
                                      {**spec, 'source_row': 'New on Netflix'},
                                      None), "New on Netflix")

    def test_unranked_title_uses_original_toptoday_without_fake_badges(self):
        from netflix_everything import top_today_poster_url
        rows=[{"id":"tt1234567","type":"series","_tmdb_id":84773,
               "poster":"https://image.tmdb.org/t/p/w500/x.jpg"}]
        with tempfile.TemporaryDirectory() as temp:
            style_netflix_catalog(Path(temp),
                {"group":"Netflix Saudi","type":"series","mode":"netflix_public"},
                rows,"https://example.org")
        self.assertEqual(rows[0]["poster"],
            top_today_poster_url(84773,"series",tag="now_streaming"))
        self.assertIn("rank=none",rows[0]["poster"])
        self.assertIn("logos=1",rows[0]["poster"])
        self.assertIn("tag=now_streaming",rows[0]["poster"])
        self.assertIn("textless=1",rows[0]["poster"])
        self.assertIn("titleStyle=gradient-v9",rows[0]["poster"])

    def test_saved_collections_change_only_netflix_folder(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("nuvio-collections.json", "nuvio-collections-streaming.json"):
            data = json.loads((root / name).read_text())
            folders = data[0]["folders"]
            netflix = folders[0]
            ids = {row["catalogId"] for row in netflix["catalogSources"]}
            public = {row["id"] for row in build_public_netflix_rows() + build_netflix_release_rows()}
            self.assertTrue(public <= ids)
            self.assertTrue({"netflix_sa_top_movies", "netflix_sa_top_series"} <= ids)
            self.assertEqual(netflix['catalogSources'][0]['catalogId'], 'netflix_sa_top_movies')
            for other in folders[1:]:
                self.assertFalse(any(src["catalogId"] in public
                                     for src in other.get("catalogSources", [])))


if __name__ == "__main__":
    unittest.main()
