"""Source-labelled combined viewing rankings; never infer global totals."""
import json
import re
from hashlib import sha256
from io import BytesIO
from urllib.parse import urlencode
from urllib.error import HTTPError
from http.client import IncompleteRead

DEFINITIONS = [
    dict(id='n1_lifetime_movies', name='Most Watched Movies — Covered Views', type='movie', group='Lifetime Viewers', mode='trakt_lifetime'),
    dict(id='n1_lifetime_series', name='Most Watched Series — Covered Views', type='series', group='Lifetime Viewers', mode='trakt_lifetime'),
]
IDS = {s['id'] for s in DEFINITIONS}
LIMIT = 100


def chart(spec, client_id, fetch, tmdb, preview):
    from global_views import rank_candidates
    kind = 'movie' if spec['type'] == 'movie' else 'tv'
    rows, seen = [], set()
    for tmdb_id, parts in rank_candidates(kind, fetch, tmdb, LIMIT):
        try:
            details = tmdb('/' + kind + '/' + str(tmdb_id))
        except HTTPError as err:
            if err.code == 404:
                continue
            raise
        if details.get('adult') or any(g.get('id') == 16 and details.get('original_language') == 'ja' for g in details.get('genres', [])):
            continue
        if not re.fullmatch(r'/[A-Za-z0-9_.-]+', str(details.get('poster_path'))):
            continue
        count = sum(parts.values())
        rank = len(rows) + 1
        breakdown = '; '.join(f'{k}: {v:,}' for k,v in sorted(parts.items()))
        unit = 'season-equivalent views' if kind == 'tv' else 'covered viewings'
        note = f'#{rank} · {count:,} {unit} (partial coverage; not worldwide totals) · {breakdown}'
        item = preview(kind, details, verified_note=note)
        if not item or not item.get('poster') or item['id'] in seen:
            continue
        item['_lifetime_count'] = count
        item['_lifetime_rank'] = rank
        item['_lifetime_fallback'] = 'https://image.tmdb.org/t/p/w500' + details['poster_path']
        item['_lifetime_estimated'] = 'Mojo estimated domestic tickets' in parts
        rows.append(item)
        seen.add(item['id'])
        if len(rows) == LIMIT:
            return rows, 'Published partial viewing totals; Netflix engagement + nonoverlapping weekly data, movie cinema tickets and selected Disney+ releases; no overlapping Trakt counts'
    raise ValueError('Fewer than 100 eligible combined titles; preserve previous site')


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
        estimated = meta.pop('_lifetime_estimated', False)
        source = (pattern or 'https://btttr.cc/poster/imdb/poster-default/{imdb_id}.jpg').replace('{imdb_id}', meta['id']).replace('{id}', meta['id'])
        try:
            raw = fetch(source, retries=1, timeout=15)
            with Image.open(BytesIO(raw)) as image:
                canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        except (OSError, ValueError, IncompleteRead):
            raw = fetch(fallback)
            with Image.open(BytesIO(raw)) as image:
                canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle((10, 10, 130, 68), radius=9, fill='#111111')
        draw.text((70, 39), f'#{rank}', anchor='mm', fill='white', font=ImageFont.load_default(size=34))
        draw.rectangle((0, 516, 400, 600), fill='#111111')
        draw.text((200, 543), compact(count), font=ImageFont.load_default(size=34), fill='white', anchor='mm')
        draw.text((200, 579), 'COVERED SEASON VIEWS' if meta['type'] == 'series' else 'EST. COVERED VIEWS' if estimated else 'COVERED VIEWS', font=ImageFont.load_default(size=18), fill='white', anchor='mm')
        fingerprint = sha256(raw + f'{rank}:{count}:{estimated}:v2'.encode()).hexdigest()[:16]
        filename = f"{meta['id']}-{fingerprint}.jpg"
        canvas.save(folder / filename, 'JPEG', quality=86, optimize=True)
        meta['poster'] = f'{base}/lifetime-posters/{filename}'
