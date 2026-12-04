"""Aggregate disjoint, published viewing counts; never equate coverage with worldwide totals."""
from collections import defaultdict
from csv import DictReader
from datetime import date
from html.parser import HTMLParser
from io import BytesIO, StringIO
from urllib.error import HTTPError
from http.client import IncompleteRead
import re
import unicodedata
from functools import lru_cache

WEEKLY = 'https://www.netflix.com/tudum/top10/data/all-weeks-global.tsv'
REPORTS = [
    'https://assets.ctfassets.net/4cd45et68cgf/inuAnzotdsAEgbInGLzH5/1be323ba419b2af3a96bffa29acc31a3/What_We_Watched_A_Netflix_Engagement_Report_2023Jul-Dec.xlsx',
    'https://assets.ctfassets.net/4cd45et68cgf/2PoZlfdc46dH2gQvI8eUzI/9db5840720c47acfcf7b89ffe2402860/What_We_Watched_A_Netflix_Engagement_Report_2024Jan-Jun.xlsx',
    'https://assets.ctfassets.net/4cd45et68cgf/6XSmoEjBjVMPRtYybT9d1E/8c0b0b2645b8712d5597b0bdbe0d64e2/What_We_Watched_A_Netflix_Engagement_Report_2024Jul-Dec.xlsx',
    'https://assets.ctfassets.net/4cd45et68cgf/mplcXj5ulHDfbCPCr0f0I/5dbb6ec09f03df89706476e380e9b8bd/What_We_Watched_A_Netflix_Engagement_Report_2025Jan-Jun.xlsx',
    'https://assets.ctfassets.net/4cd45et68cgf/2vdDPGLKA0XX2cjF2APJFn/7f1c367b39ed73a6a588751d3c5d0252/What_We_Watched_A_Netflix_Engagement_Report_2025Jul-Dec__6_.xlsx',
    'https://assets.ctfassets.net/4cd45et68cgf/40WGcHJa9vRua31kU6Gbz5/43b15c7fbd6924392fc80e885839e39f/Netflix-s_What_We_Watched_Report_2026Jan-Jun__1_.xlsx',
]
MOJO = 'https://www.boxofficemojo.com/chart/top_lifetime_gross_adjusted/'
KOFIC = 'https://www.koreanfilm.or.kr/eng/news/boxOffice_AllTime.jsp'
# One disjoint, platform-reported movie window per title, not a lifetime claim.
DISNEY = [
    ('Inside Out', 2015, 121000000, 'https://thewaltdisneycompany.com/news/inside-out-2-is-the-no-1-film-premiere-on-disney-in-2024-driving-30-5-million-views-globally-in-5-days/'),
    ('Inside Out 2', 2024, 30500000, 'https://thewaltdisneycompany.com/news/inside-out-2-is-the-no-1-film-premiere-on-disney-in-2024-driving-30-5-million-views-globally-in-5-days/'),
    ('Moana 2', 2024, 27300000, 'https://thewaltdisneycompany.com/news/moana-2-streaming-views/'),
    ('Zootopia 2', 2025, 32000000, 'https://thewaltdisneycompany.com/news/zootopia-2-disney-plus-views/'),
    ('Toy Story 5', 2026, 20000000, 'https://thewaltdisneycompany.com/news/toy-story-5-streaming/'),
]

def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(s)).casefold() if c.isalnum())

def count(v):
    if isinstance(v, bool):
        return 0
    try:
        if isinstance(v, str):
            v = v.strip().replace(',', '')
        n = int(v)
        return n if n > 0 else 0
    except (ValueError, TypeError, OverflowError):
        return 0

def series_name(s):
    return re.sub(r'\s*:\s*(?:season|series|part|volume|chapter|collection)\s*(?:\d+|[IVX]+)(?:\s*:.*)?$|\s*:\s*(?:limited series|miniseries)$', '', s, flags=re.I).strip()

def workbook_rows(raw):
    from openpyxl import load_workbook
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    output = []
    try:
        for sheet in book:
            name = sheet.title.lower()
            kind = 'movie' if 'film' in name or 'movie' in name else 'tv' if 'tv' in name or 'series' in name or 'show' in name else None
            if not kind:
                continue
            idx = None
            for row in sheet.iter_rows(values_only=True):
                if idx is None:
                    labels = [norm(v or '') for v in row]
                    if 'title' in labels and 'views' in labels:
                        idx = (labels.index('title'), labels.index('views'))
                    continue
                title = row[idx[0]]
                n = count(row[idx[1]])
                if isinstance(title, str) and title.strip() and n:
                    output.append((kind, title.strip(), n))
    finally:
        book.close()
    if any(sum(k == kind for k, _, _ in output) < 100 for kind in ('movie','tv')):
        raise ValueError('Netflix engagement workbook missing film or TV views')
    return output

def weekly_rows(raw):
    from datetime import timedelta
    reader = DictReader(StringIO(raw.decode('utf-8-sig')), delimiter='\t')
    required = {'week','category','show_title','season_title','weekly_views'}
    if not required <= set(reader.fieldnames or []):
        raise ValueError('Netflix global weekly views schema changed')
    seen = set()
    output = []
    for row in reader:
        end = date.fromisoformat(row['week'])
        start = end - timedelta(days=6)
        # Reports cover 2023-07-01 through 2026-06-30 inclusive.
        # Skip partially overlapping weeks too; never double count.
        if not (end < date(2023,7,1) or start > date(2026,6,30)):
            continue
        category = row['category'].casefold()
        kind = 'movie' if category.startswith('films') else 'tv' if category.startswith('tv') else None
        title = row['show_title'].strip()
        n = count(row['weekly_views'])
        key = (end, kind, norm(title), norm(row['season_title']))
        if not kind or not title or not n or key in seen:
            continue
        seen.add(key)
        output.append((kind,title,n))
    if len(output) < 100:
        raise ValueError('Netflix weekly views incomplete')
    return output

@lru_cache(maxsize=1)
def netflix_totals(fetch):
    totals = defaultdict(int)
    for url in REPORTS:
        rows = workbook_rows(fetch(url, retries=5, timeout=120))
        # Same raw title twice in one report is ambiguous; do not sum it.
        entries = defaultdict(list)
        for kind, title, n in rows:
            entries[kind,title].append(n)
        for (kind,title), values in entries.items():
            if len(values) == 1:
                totals[kind, series_name(title) if kind == 'tv' else title] += values[0]
    for kind,title,n in weekly_rows(fetch(WEEKLY, retries=5, timeout=120)):
        totals[kind,title] += n
    return dict(totals)

class Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = self.cell = None
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag in ('td','th') and self.row is not None:
            self.cell = []
            self.links = []
        elif tag == 'a' and self.cell is not None:
            self.links.append(dict(attrs).get('href',''))
    def handle_data(self,data):
        if self.cell is not None:
            self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None and self.row is not None:
            self.row.append((' '.join(''.join(self.cell).split()), tuple(self.links)))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = self.cell = None

def parse_mojo(raw):
    parser = Table()
    parser.feed(raw.decode('utf-8','replace'))
    result = {}
    header = False
    for row in parser.rows:
        cells = [c[0] for c in row]
        if 'Est. Num Tickets' in cells and 'Title' in cells:
            header = True
            continue
        if not header or len(row) != 6 or not cells[0].isdigit():
            continue
        ids = {m.group(1) for link in row[1][1] if (m := re.search(r'/title/(tt\d+)',link))}
        n = count(cells[4])
        if len(ids)==1 and n:
            result[next(iter(ids))] = n
    if len(result)<30:
        raise ValueError('Mojo admissions chart incomplete')
    return result

def parse_kofic(raw):
    parser = Table()
    parser.feed(raw.decode('utf-8','replace'))
    result = {}
    for row in parser.rows:
        cells = [c[0] for c in row]
        if not cells or not cells[0].isdigit():
            continue
        for i in range(2,len(cells)-2):
            m = re.fullmatch(r'[A-Za-z]{3}\s+\d{1,2},\s+(\d{4})',cells[i])
            if m and count(cells[i+2]) and cells[i-1]:
                result[cells[i-1],int(m[1])] = count(cells[i+2])
                break
    if len(result)<10:
        raise ValueError('KOFIC admissions chart incomplete')
    return result

def exact_match(kind,title,year,tmdb):
    key = 'title' if kind=='movie' else 'name'
    datekey = 'release_date' if kind=='movie' else 'first_air_date'
    found = tmdb('/search/'+kind, {'query':title,'include_adult':'false'})
    matches = {}
    for item in found.get('results',[]):
        names = {norm(item.get(key,'')),norm(item.get('original_'+key,''))}
        if norm(title) not in names:
            continue
        if year and str(item.get(datekey,''))[:4] != str(year):
            continue
        if type(item.get('id')) is int:
            matches[item['id']] = item
    # Do not infer ambiguous matches or search results beyond first page.
    if len(matches)!=1 or found.get('total_pages',1)>1:
        return None
    return next(iter(matches))

def from_imdb(imdb,tmdb):
    found=tmdb('/find/'+imdb,{'external_source':'imdb_id'}).get('movie_results',[])
    return found[0]['id'] if len(found)==1 else None

def rank_candidates(kind,fetch,tmdb,limit):
    totals=defaultdict(lambda: defaultdict(int))
    # Resolve the highest reported Netflix candidates, not just existing Trakt titles.
    # Keep a large enough candidate pool for the combined top 100.
    netflix=netflix_totals(fetch)
    candidates=sorted(((n,title) for (k,title),n in netflix.items() if k==kind),reverse=True)
    for n,title in candidates[:400]:
        id=exact_match(kind,title,None,tmdb)
        if id:
            totals[id]['Netflix']+=n
    if kind=='movie':
        # Independent geographic cinema markets, never add worldwide gross or
        # duplicate geographic totals. Mojo counts are explicitly estimates.
        mojo={}
        for offset in (0,200,400,600,800):
            url=MOJO+('?offset='+str(offset) if offset else '')
            try:
                page=parse_mojo(fetch(url,retries=3,timeout=40))
            except (OSError,ValueError,IncompleteRead):
                if offset==0:
                    raise
                break
            mojo.update(page)
        for imdb,n in sorted(mojo.items(),key=lambda x:-x[1])[:350]:
            if id:=from_imdb(imdb,tmdb):
                totals[id]['Mojo estimated domestic tickets']=max(n,totals[id].get('Mojo estimated domestic tickets',0))
        for (title,year),n in parse_kofic(fetch(KOFIC,retries=4,timeout=60)).items():
            if id:=exact_match(kind,title,year,tmdb):
                totals[id]['KOFIC Korean tickets']=max(n,totals[id].get('KOFIC Korean tickets',0))
        for title,year,n,url in DISNEY:
            if id:=exact_match(kind,title,year,tmdb):
                totals[id]['Disney+ reported views']=n
    return sorted(totals.items(),key=lambda x:(-sum(x[1].values()),x[0]))
