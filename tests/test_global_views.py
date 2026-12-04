import unittest
from global_views import count, series_name, exact_match, weekly_rows, parse_mojo, parse_kofic
class GlobalViewsTests(unittest.TestCase):
    def test_windows_and_duplicate(self):
        h='week\tcategory\tshow_title\tseason_title\tweekly_views\n'
        entries = [f'2026-07-12\tFilms (English)\tFilm {i}\t\t1000\n' for i in range(100)]
        raw=h+''.join(entries)+entries[0]+'2026-07-05\tFilms (English)\tOverlap\t\t8000\n2025-05-04\tFilms (English)\tIn report\t\t8000\n'
        self.assertEqual(len(weekly_rows(raw.encode())),100)
        self.assertEqual(count('1,234'),1234)
        self.assertEqual(series_name('Example: Season 2'),'Example')
        self.assertEqual(series_name('Star Trek: Discovery'),'Star Trek: Discovery')
    def test_identity(self):
        found={'results':[{'id':1,'title':'Example','release_date':'2000-01-01'},{'id':2,'title':'Example','release_date':'2001-01-01'}]}
        self.assertIsNone(exact_match('movie','Example',None,lambda *a: found))
        self.assertEqual(exact_match('movie','Example',2001,lambda *a: found),2)
    def test_admissions(self):
        h='<table><tr><th>Rank</th><th>Title</th><th>Adj. Lifetime Gross</th><th>Lifetime Gross</th><th>Est. Num Tickets</th><th>Year</th></tr>'
        rows=''.join(f'<tr><td>{i}</td><td><a href="/title/tt{i}/">Example</a></td><td>-</td><td>$9</td><td>2,000</td><td>2000</td></tr>' for i in range(1,31))
        self.assertEqual(parse_mojo((h+rows+'</table>').encode())['tt1'],2000)
        rows=''.join(f'<tr><td>{i}</td><td></td><td>Example {i}</td><td>Jul 30, 2014</td><td>$9</td><td>3,000</td><td>500</td></tr>' for i in range(1,11))
        self.assertEqual(parse_kofic(('<table>'+rows+'</table>').encode())[('Example 1',2014)],3000)
