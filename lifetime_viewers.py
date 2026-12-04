"""Source-labelled lifetime audience rankings; never infer global totals."""
import json
import re
from hashlib import sha256
from io import BytesIO
from urllib.parse import urlencode
from urllib.error import HTTPError

DEFINITIONS = [
    dict(id='n1_lifetime_movies', name='Most Watched Movies — All Time', type='movie', group='Lifetime Viewers', mode='trakt_lifetime'),
    dict(id='n1_lifetime_series', name='Most Watched Series — All Time', type='series', group='Lifetime Viewers', mode='trakt_lifetime'),
]
IDS = {s['id'] for s in DEFINITIONS}
LIMIT = 100


def chart(spec, client_id, fetch, tmdb, preview):
    movie = spec['type'] == 'movie'
    kind, key, endpoint = ('movie', 'movie', 'movies') if movie else ('tv', 'show', 'shows')
    headers = {'trakt-api-key': client_id, 'trakt-api-version': '2', 'Accept': 'application/json'}
    rows, seen = [], set()
    previous_count = float('inf')
    for page in range(1, 11):
        url = 'https://api.trakt.tv/' + endpoint + '/watched/all?' + urlencode({'page': page, 'limit': 100})
        batch = json.loads(fetch(url, headers=headers))
        if not isinstance(batch, list):
            raise ValueError('Invalid Trakt lifetime chart')
        for entry in batch:
            count = entry.get('watcher_count')
            if type(count) is not int or count <= 0 or count > previous_count:
                raise ValueError('Invalid or unsorted Trakt watcher count')
            previous_count = count
            ids = (entry.get(key) or {}).get('ids') or {}
            tmdb_id, imdb = ids.get('tmdb'), ids.get('imdb')
            if type(tmdb_id) is not int or not re.fullmatch(r'tt[0-9]+', str(imdb)) or imdb in seen:
                continue
            try:
                details = tmdb('/' + kind + '/' + str(tmdb_id))
            except HTTPError as err:
                if err.code == 404:
                    continue
                raise
            if details.get('adult') or any(g.get('id') == 16 for g in details.get('genres', [])):
                continue
            if not re.fullmatch(r'/[A-Za-z0-9_.-]+', str(details.get('poster_path'))):
                continue
            rank = len(rows) + 1
            note = f'#{rank} · {count:,} Trakt all-time viewers (recorded users, not worldwide views)'
            item = preview(kind, details, verified_note=note, imdb_id=imdb)
            if item and item.get('poster'):
                item['_lifetime_count'] = count
                item['_lifetime_rank'] = rank
                item['_lifetime_fallback'] = 'https://image.tmdb.org/t/p/w500' + details['poster_path']
                rows.append(item)
                seen.add(imdb)
            if len(rows) == LIMIT:
                return rows, 'Trakt all-time unique recorded viewers; not total worldwide views'
        if not batch:
            break
    raise ValueError('Fewer than 100 eligible lifetime titles; preserve previous site')


def compact(n):
    if n >= 10**9:
        return f'{n / 10**9:.1f}B'
    if n >= 10**6:
        return f'{n / 10**6:.1f}M'
    if n >= 10**3:
        return f'{n / 10**3:.1f}K'
    return str(n)


def style_posters(stage, rows, base, fetch, pattern=''):
    from PIL import Image, ImageOps, ImageDraw, ImageFont
    folder = stage / 'lifetime-posters'
    folder.mkdir(parents=True, exist_ok=True)
    for meta in rows:
        rank, count = meta.pop('_lifetime_rank'), meta.pop('_lifetime_count')
        fallback = meta.pop('_lifetime_fallback')
        source = (pattern or 'https://btttr.cc/poster/imdb/poster-default/{imdb_id}.jpg').replace('{imdb_id}', meta['id']).replace('{id}', meta['id'])
        try:
            raw = fetch(source, retries=1, timeout=15)
            with Image.open(BytesIO(raw)) as image:
                canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            raw = fetch(fallback)
            with Image.open(BytesIO(raw)) as image:
                canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle((10, 10, 130, 68), radius=9, fill='#111111')
        draw.text((70, 39), f'#{rank}', anchor='mm', fill='white', font=ImageFont.load_default(size=34))
        draw.rectangle((0, 516, 400, 600), fill='#111111')
        draw.text((200, 543), compact(count), font=ImageFont.load_default(size=34), fill='white', anchor='mm')
        draw.text((200, 579), 'TRAKT ALL-TIME VIEWERS', font=ImageFont.load_default(size=18), fill='white', anchor='mm')
        fingerprint = sha256(raw + f'{rank}:{count}:v1'.encode()).hexdigest()[:16]
        filename = f"{meta['id']}-{fingerprint}.jpg"
        canvas.save(folder / filename, 'JPEG', quality=86, optimize=True)
        meta['poster'] = f'{base}/lifetime-posters/{filename}'
