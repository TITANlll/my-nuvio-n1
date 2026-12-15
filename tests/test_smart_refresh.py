import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from smart_refresh import SmartRefresh, BudgetExceeded, AuthenticationFailed, retain_genre

class SmartRefreshTests(unittest.TestCase):
    def test_persistent_cache_and_daily_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp,budget=2,rate=10)
            fetch=Mock(return_value=b'{"id":1}')
            self.assertEqual(s.request('/movie/1',{'api_key':'private-secret'},fetch),{'id':1})
            self.assertEqual(s.request('/movie/1',{'api_key':'another-secret'},fetch),{'id':1})
            self.assertEqual(fetch.call_count,1)
            s.close()
            s=SmartRefresh(tmp,budget=2,rate=10)
            self.assertEqual(s.request('/movie/1',{},fetch),{'id':1})
            s.request('/movie/2',{},fetch)
            with self.assertRaises(BudgetExceeded):
                s.request('/movie/3',{},fetch)
            self.assertEqual(s.report()['requests'],2)
            self.assertEqual(s.report()['cache_hits'],2)
            s.close()
            self.assertNotIn(b'private-secret',(Path(tmp)/'tmdb.sqlite3').read_bytes())

    def test_zero_budget_disables_daily_cap_but_counts_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp,budget=0,rate=10)
            fetch=Mock(return_value=b'{"id":1}')
            with s.lock, s.db:
                s.db.execute("INSERT INTO usage VALUES(?,?,?)",(s.day(),"requests",5000))
            s.request('/movie/1',{},fetch)
            self.assertEqual(s.report()['requests'],5001)
            self.assertIsNone(s.report()['budget'])
            self.assertIsNone(s.remaining())
            s.close()

    def test_no_custom_rate_or_daily_cap_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp)
            fetch=Mock(return_value=b'{"id":1}')
            with patch('smart_refresh.time.sleep') as sleep:
                for i in range(15):
                    s.request('/movie/'+str(i),{},fetch)
                sleep.assert_not_called()
            self.assertEqual(s.report()['requests'],15)
            self.assertIsNone(s.report()['configured_rate'])
            self.assertIsNone(s.report()['budget'])
            self.assertEqual(fetch.call_count,15)
            s.close()

    def test_unthrottled_mode_still_obeys_429_retry_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp)
            fetch=Mock(side_effect=[HTTPError('https://example.org',429,'limit',{'Retry-After':'2'},None), b'{"id":1}'])
            with patch('smart_refresh.time.sleep') as sleep:
                self.assertEqual(s.request('/movie/1',{},fetch),{'id':1})
                self.assertGreater(sleep.call_args.args[0],1)
            self.assertEqual(s.report()['requests'],2)
            self.assertEqual(s.report()['http_429'],1)
            self.assertEqual(s.rate,0)
            s.close()

    def test_authentication_error_stops_new_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp,rate=10)
            fetch=Mock(side_effect=HTTPError('https://example.org',401,'unauthorized',{},None))
            with self.assertRaises(AuthenticationFailed):
                s.request('/movie/1',{},fetch)
            with self.assertRaises(AuthenticationFailed):
                s.request('/movie/2',{},fetch)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(s.report()['metrics']['http_401'],1)
            s.close()

    def test_429_count_and_retry_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=SmartRefresh(tmp,budget=1,rate=10)
            fetch=Mock(side_effect=HTTPError('https://example.org',429,'limit',{'Retry-After':'0'},None))
            with self.assertRaises(BudgetExceeded):
                s.request('/discover/movie',{},fetch)
            self.assertEqual(s.report()['http_429'],1)
            self.assertEqual(fetch.call_count,1)
            s.close()

    def test_retain_complete_genre_and_old_action_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous=Path(tmp)/'previous'
            stage=Path(tmp)/'stage'
            stage.mkdir()
            ident='browse_genre_action_movie'
            spec={'id':ident,'type':'movie'}
            root=previous/'catalog'/'movie'
            (root/ident).mkdir(parents=True)
            entry={'id':ident,'type':'movie','name':'Action'}
            def write(path,obj):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(obj))
            write(previous/'manifest.json',{'catalogs':[entry],'resources':[{'name':'meta','types':['movie'],'idPrefixes':['tt1']}]})
            write(previous/'status.json',{'built_utc':'2020-01-01T00:00:00+00:00','catalogs':[dict(spec,status='active',entries=1)]})
            write(root/(ident+'.json'),{'metas':[{'id':'tt1'}]})
            for offset in (1,100):
                write(root/ident/f'skip={offset}.json',{'metas':[]})
            write(previous/'meta'/'movie'/'tt1.json',{'meta':{'id':'tt1'}})
            ids=defaultdict(set)
            self.assertIsNone(retain_genre(previous,stage,spec,ids))
            result=retain_genre(previous,stage,spec,ids,overdue=True)
            self.assertEqual(result[1]['refresh_state'],'budget_deferred')
            self.assertEqual(ids['movie'],{'tt1'})
            self.assertTrue((stage/'meta'/'movie'/'tt1.json').exists())
            self.assertTrue((stage/'catalog'/'movie'/ident/'skip=1.json').exists())
