"""Public, anonymous Shahid Saudi editorial listings and official watch links."""
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlencode, urlsplit

API = 'https://api3.shahid.net/proxy/v2.1/editorial/'
GROUP = 'Shahid Arabic Exclusives'
# Match a row's semantic source ID independently of campaign and guest suffixes.
SOURCES = {
    'RecentContent-Dialect-All-All-Saudi': ('home_saudi_series', 'series'),
    'RecentContent-All-All-Originals': ('vip_new', 'series'),
    'Editorial-MBCLiveChannels-All-All': ('live_mbc', 'tv'),
    'Editorial-FastChannels-All-All': ('live_fast', 'tv'),
    'Editorial-TopChannels-All-All': ('live_popular', 'tv'),
    'Trends-MostWatched-SERIES-ALL-ALL': ('top_arabic_series', 'series'),
    'Trends-MostWatched-MOVIES-ALL-ALL': ('top_arabic_movies', 'movie'),
    'RecentContent-All-All': ('trending_arabic', 'series'),
    'RecentContent-Dialect-All-All-Egypt': ('home_egyptian_series', 'series'),
    'RecentContent-Movies-All-All-Egypt': ('egyptian_movies', 'movie'),
    'RecentContent-Dialect-All-All-Kuwaiti': ('home_gulf_series', 'series'),
}
ARABIC = {'سعودي','السعودية','مصري','مصرية','الكويتية','العراقية','السورية','اللبنانية',
          'الخليجية','البدوية','متعدد اللهجات العربية','العربية الفصحى','التونسية',
          'المغربية','الأردنية','الإماراتية','البحرينية','الفلسطينية','السودانية'}


def request(fetch, path, payload):
    query = urlencode({'country': 'SA', 'request': json.dumps(payload, separators=(',', ':'))})
    return json.loads(fetch(API + path + '?' + query,
                            headers={'language': 'AR', 'Accept-Language': 'ar', 'UUID': 'WEB'},
                            retries=2, timeout=25))


def card(item, kind, original_row):
    destination = (item.get('productUrl') or {}).get('url', '')
    parsed = urlsplit(destination)
    prefix = {'series': ('/ar/series/', '/ar/shows/'), 'movie': ('/ar/movies/', '/ar/player/movies/'),
              'tv': ('/ar/livestream/',)}[kind]
    number = str(item.get('id', ''))
    if (parsed.scheme != 'https' or parsed.netloc != 'shahid.mbc.net' or not number.isdecimal()
            or not parsed.path.startswith(prefix) or not parsed.path.endswith('-' + number)
            or not item.get('title')):
        return None
    if kind != 'tv':
        channels = {x.get('title') for x in item.get('channels', [])}
        dialect = (item.get('dialect') or {}).get('title', '').strip()
        if dialect not in ARABIC or not (original_row or channels & {'Shahid Originals', 'Shahid Exclusives'}):
            return None
    elif item.get('productSubType') != 'LIVE_CHANNEL':
        return None
    artwork = (item.get('image') or {}).get('posterImage') or item.get('thumbnailImage') or ''
    artwork = artwork.replace('{width}', '480').replace('{height}', '').replace('{croppingPoint}', 'mc')
    ident = 'n1shahid-' + number
    return {'id': ident, 'type': kind, 'name': item['title'], 'poster': artwork,
            'description': item.get('shortDescription') or item.get('description') or '',
            'behaviorHints': {'defaultVideoId': ident},
            '_production_year': str(item.get('productionDate') or '')[:4],
            '_official_url': parsed._replace(path=quote(parsed.path, safe='/%:-')).geturl()}


def load(fetch):
    listing = request(fetch, 'page', {'pageAlias': 'home', 'profileFolder': 'WW'})
    selected = []
    for row in listing['carousels']:
        key = row['id'].split('~')[0].split('/')[-1]
        match = next((v for suffix, v in SOURCES.items() if key.endswith('-' + suffix)), None)
        if match and row.get('displaytext'):
            selected.append((row, *match))

    def build(selection):
        row, suffix, kind = selection
        payload = {'id': row['id'], 'displayedItems': 0, 'pageNumber': 0, 'pageSize': 40,
                   'itemsRequestedStatic': bool(row['customAttributes'].get('itemsRequestedStatic'))}
        data = request(fetch, 'carousel', payload)
        if data.get('country') != 'SAU' or not data.get('success'):
            raise ValueError('Missing Saudi editorial response')
        cards = {}
        for product in data['editorialItems']:
            meta = card(product.get('item') or {}, kind, suffix == 'vip_new')
            if meta:
                cards.setdefault(meta['id'], meta)
        name = row['displaytext']
        if suffix.startswith('top_arabic_'):
            name += ' · أعمال شاهد العربية'
        return {'id': 'shahid_' + suffix, 'type': kind, 'name': name,
                'group': GROUP, 'mode': 'shahid_public', 'cards': list(cards.values())}

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [s for s in pool.map(build, selected) if s['cards']]
    if not any(s['type'] != 'tv' for s in rows) or not any(s['type'] == 'tv' for s in rows):
        raise ValueError('Missing Shahid editorial titles or live channels')
    rows.sort(key=lambda s: s['id'] != 'shahid_home_saudi_series')
    return rows
