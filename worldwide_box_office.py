"""Rolling 12-month rankings using Box Office Mojo figures through API.SH."""
from datetime import date
from io import BytesIO
from hashlib import sha256
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError
import json
import re
import unicodedata

SPEC = dict(id='n1_worldwide_box_office', name='Worldwide Box Office', type='movie',
            group='Worldwide Box Office', mode='box_office')
LIMIT = 50

def start_date(today):
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)

def label(gross):
    if gross >= 10**9:
        return f'${gross / 10**9:.2f}B'
    return f'${gross / 10**6:.1f}M'

def normalized(title):
    return ''.join(c for c in unicodedata.normalize('NFKD', title).casefold() if c.isalnum())

def source_chart(year, key, fetch):
    url = 'https://api.api.sh/boxofficemojo/v1/year?' + urlencode({
        'year': year, 'area': 'world', 'grosses': 'total'})
    data = json.loads(fetch(url, headers={'x-api-key': key, 'Accept': 'application/json'}, retries=1, timeout=120))
    if not isinstance(data, dict):
        print('Mojo response is not an object', flush=True)
        raise ValueError('Unexpected API.SH response')
    # Print schema only, not credentials, raw bodies, or arbitrary field values.
    known = ('year', 'area', 'grosses', 'url', 'count', 'items', 'columns', 'data', 'success', 'error', 'credits_used')
    print('Mojo response fields: ' + ', '.join(k for k in known if k in data), flush=True)
    if data.get('success') is False or str(data.get('area', '')).lower() not in ('world', 'worldwide') or str(data.get('year')) != str(year):
        print('Mojo response failed year/area/success validation', flush=True)
        raise ValueError('Unexpected API.SH worldwide chart')
    source = urlsplit(data.get('url', ''))
    if source.hostname not in ('boxofficemojo.com', 'www.boxofficemojo.com') or not re.fullmatch(r'/year/world/\d{4}/?', source.path) or str(year) not in source.path:
        print('Mojo response failed source URL validation', flush=True)
        raise ValueError('Missing worldwide Mojo source URL')
    items = data.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('Empty worldwide Mojo chart')
    records = []
    fields = ('rank', 'release_group', 'release', 'title', 'worldwide', 'worldwide_gross', 'worldwide_total', 'worldwide_box_office', 'worldwide_lifetime_gross', 'worldwide_total_gross', 'domestic', 'foreign', 'international')
    print('Mojo row fields: ' + ', '.join(k for k in fields if any(isinstance(i, dict) and k in i for i in items[:5])), flush=True)
    for item in items:
        if not isinstance(item, dict):
            continue
        title = item.get('release_group') or item.get('release') or item.get('title')
        gross = next((item[k] for k in ('worldwide', 'worldwide_gross', 'worldwide_total', 'worldwide_box_office', 'worldwide_lifetime_gross', 'worldwide_total_gross') if k in item), None)
        rank = item.get('rank')
        if isinstance(gross, str) and re.fullmatch(r'\$?\d[\d,]*', gross):
            gross = int(gross.lstrip(chr(36)).replace(',', ''))
        if isinstance(rank, str) and rank.isdecimal():
            rank = int(rank)
        if not isinstance(title, str) or not title.strip() or type(gross) is not int or gross <= 0 or type(rank) is not int:
            continue
        records.append((gross, title.strip(), year, rank, item))
    if len(records) < min(50, len(items)) or not records:
        print(f'Mojo valid rows: {len(records)} of {len(items)}', flush=True)
        raise ValueError('Unexpected worldwide Mojo fields')
    records.sort(key=lambda r: (-r[0], r[3]))
    print(f'Mojo {year} source: {len(records)} entries; top 3: ' +
          '; '.join(f'{r[1]} = USD {r[0]}' for r in records[:3]), flush=True)
    return records

def match_movie(title, year, item, tmdb):
    imdb = item.get('title_id') or item.get('title_title_id')
    if isinstance(imdb, str) and re.fullmatch(r'tt[0-9]+', imdb):
        found = tmdb('/find/' + imdb, {'external_source': 'imdb_id'}).get('movie_results', [])
    else:
        found = tmdb('/search/movie', {'query': title, 'include_adult': 'false'}).get('results', [])
    matches = {}
    for movie in found:
        if normalized(title) not in {normalized(movie.get('title') or ''), normalized(movie.get('original_title') or '')}:
            continue
        released = movie.get('release_date') or ''
        if not released[:4].isdigit() or not year-1 <= int(released[:4]) <= year:
            continue
        if movie.get('id'):
            matches[movie['id']] = movie
    if len(matches) != 1:
        return None
    try:
        return tmdb('/movie/' + str(next(iter(matches))))
    except HTTPError as err:
        if err.code == 404:
            return None
        raise

def chart(today, key, fetch, tmdb, preview):
    if not key:
        raise ValueError('Missing APISH_API_KEY')
    start = start_date(today)
    candidates = source_chart(today.year, key, fetch) + source_chart(start.year, key, fetch)
    candidates.sort(key=lambda r: (-r[0], -r[2], r[3]))
    rows, seen = [], set()
    for gross, title, year, original_rank, item in candidates:
        if re.search(r'\b(?:re[- ]?release|anniversary)\b', title, re.I):
            continue
        detail = match_movie(title, year, item, tmdb)
        if not detail:
            continue
        try:
            released = date.fromisoformat(detail.get('release_date') or '')
        except ValueError:
            continue
        if not start <= released <= today or detail.get('adult'):
            continue
        genres = {g.get('id') for g in detail.get('genres', [])}
        if 16 in genres and detail.get('original_language') == 'ja':
            continue
        imdb = detail.get('imdb_id') or ''
        if not re.fullmatch(r'tt[0-9]+', imdb) or imdb in seen or not detail.get('poster_path'):
            continue
        meta = preview('movie', detail, imdb_id=imdb)
        if not meta:
            continue
        seen.add(imdb)
        rank = len(rows) + 1
        meta['_box_gross'] = gross
        meta['_box_rank'] = rank
        meta['poster'] = 'https://image.tmdb.org/t/p/w500' + detail['poster_path']
        meta['description'] = (f"#{rank} | Worldwide reported gross: ${gross:,} USD | Box Office Mojo via API.SH"
                               f" | {year} worldwide chart #{original_rank}. Rolling 12-month release filter. "
                               + meta.get('description', ''))
        rows.append(meta)
        if len(rows) == LIMIT:
            break
    if not rows:
        raise ValueError('No unambiguously matched Mojo titles')
    return rows, 'Box Office Mojo via API.SH; ranked by published worldwide gross; rolling 12 months; unmatched titles excluded'

def style_posters(stage, rows, base, fetch):
    from PIL import Image, ImageOps, ImageDraw, ImageFont
    folder = stage / 'box-office-posters'
    folder.mkdir(parents=True, exist_ok=True)
    for meta in rows:
        rank, gross = meta.pop('_box_rank'), meta.pop('_box_gross')
        source = meta['poster']
        if not re.fullmatch(r'https://image\.tmdb\.org/t/p/w500/[A-Za-z0-9_.-]+', source):
            raise ValueError('Invalid TMDB poster URL')
        raw = fetch(source)
        with Image.open(BytesIO(raw)) as image:
            canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(canvas)
        rank_font = ImageFont.load_default(size=40)
        gross_font = ImageFont.load_default(size=34)
        small_font = ImageFont.load_default(size=16)
        draw.rounded_rectangle((10, 10, 112, 68), radius=9, fill='#111111')
        draw.text((61, 39), f'#{rank}', anchor='mm', fill='white', font=rank_font)
        draw.rectangle((0, 516, 400, 600), fill='#111111')
        draw.text((200, 545), label(gross), font=gross_font, fill='#E5C57D', anchor='mm')
        draw.text((200, 580), 'WORLDWIDE  •  USD', font=small_font, fill='white', anchor='mm')
        fingerprint = sha256(raw + f'{rank}:{gross}:v1'.encode()).hexdigest()[:16]
        filename = f"{meta['id']}-{fingerprint}.jpg"
        canvas.save(folder / filename, 'JPEG', quality=86, optimize=True)
        meta['poster'] = f'{base}/box-office-posters/{filename}'
, '').replace(',', ''))
        if isinstance(rank, str) and rank.isdecimal():
            rank = int(rank)
        if not isinstance(title, str) or not title.strip() or type(gross) is not int or gross <= 0 or type(rank) is not int:
            continue
        records.append((gross, title.strip(), year, rank, item))
    if len(records) < min(50, len(items)) or not records:
        raise ValueError('Unexpected worldwide Mojo fields')
    records.sort(key=lambda r: (-r[0], r[3]))
    print(f'Mojo {year} source: {len(records)} entries; top 3: ' +
          '; '.join(f'{r[1]} = USD {r[0]}' for r in records[:3]), flush=True)
    return records

def match_movie(title, year, item, tmdb):
    imdb = item.get('title_id') or item.get('title_title_id')
    if isinstance(imdb, str) and re.fullmatch(r'tt[0-9]+', imdb):
        found = tmdb('/find/' + imdb, {'external_source': 'imdb_id'}).get('movie_results', [])
    else:
        found = tmdb('/search/movie', {'query': title, 'include_adult': 'false'}).get('results', [])
    matches = {}
    for movie in found:
        if normalized(title) not in {normalized(movie.get('title') or ''), normalized(movie.get('original_title') or '')}:
            continue
        released = movie.get('release_date') or ''
        if not released[:4].isdigit() or not year-1 <= int(released[:4]) <= year:
            continue
        if movie.get('id'):
            matches[movie['id']] = movie
    if len(matches) != 1:
        return None
    try:
        return tmdb('/movie/' + str(next(iter(matches))))
    except HTTPError as err:
        if err.code == 404:
            return None
        raise

def chart(today, key, fetch, tmdb, preview):
    if not key:
        raise ValueError('Missing APISH_API_KEY')
    start = start_date(today)
    candidates = source_chart(today.year, key, fetch) + source_chart(start.year, key, fetch)
    candidates.sort(key=lambda r: (-r[0], -r[2], r[3]))
    rows, seen = [], set()
    for gross, title, year, original_rank, item in candidates:
        if re.search(r'\b(?:re[- ]?release|anniversary)\b', title, re.I):
            continue
        detail = match_movie(title, year, item, tmdb)
        if not detail:
            continue
        try:
            released = date.fromisoformat(detail.get('release_date') or '')
        except ValueError:
            continue
        if not start <= released <= today or detail.get('adult'):
            continue
        genres = {g.get('id') for g in detail.get('genres', [])}
        if 16 in genres and detail.get('original_language') == 'ja':
            continue
        imdb = detail.get('imdb_id') or ''
        if not re.fullmatch(r'tt[0-9]+', imdb) or imdb in seen or not detail.get('poster_path'):
            continue
        meta = preview('movie', detail, imdb_id=imdb)
        if not meta:
            continue
        seen.add(imdb)
        rank = len(rows) + 1
        meta['_box_gross'] = gross
        meta['_box_rank'] = rank
        meta['poster'] = 'https://image.tmdb.org/t/p/w500' + detail['poster_path']
        meta['description'] = (f"#{rank} | Worldwide reported gross: ${gross:,} USD | Box Office Mojo via API.SH"
                               f" | {year} worldwide chart #{original_rank}. Rolling 12-month release filter. "
                               + meta.get('description', ''))
        rows.append(meta)
        if len(rows) == LIMIT:
            break
    if not rows:
        raise ValueError('No unambiguously matched Mojo titles')
    return rows, 'Box Office Mojo via API.SH; ranked by published worldwide gross; rolling 12 months; unmatched titles excluded'

def style_posters(stage, rows, base, fetch):
    from PIL import Image, ImageOps, ImageDraw, ImageFont
    folder = stage / 'box-office-posters'
    folder.mkdir(parents=True, exist_ok=True)
    for meta in rows:
        rank, gross = meta.pop('_box_rank'), meta.pop('_box_gross')
        source = meta['poster']
        if not re.fullmatch(r'https://image\.tmdb\.org/t/p/w500/[A-Za-z0-9_.-]+', source):
            raise ValueError('Invalid TMDB poster URL')
        raw = fetch(source)
        with Image.open(BytesIO(raw)) as image:
            canvas = ImageOps.fit(image.convert('RGB'), (400, 600), method=Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(canvas)
        rank_font = ImageFont.load_default(size=40)
        gross_font = ImageFont.load_default(size=34)
        small_font = ImageFont.load_default(size=16)
        draw.rounded_rectangle((10, 10, 112, 68), radius=9, fill='#111111')
        draw.text((61, 39), f'#{rank}', anchor='mm', fill='white', font=rank_font)
        draw.rectangle((0, 516, 400, 600), fill='#111111')
        draw.text((200, 545), label(gross), font=gross_font, fill='#E5C57D', anchor='mm')
        draw.text((200, 580), 'WORLDWIDE  •  USD', font=small_font, fill='white', anchor='mm')
        fingerprint = sha256(raw + f'{rank}:{gross}:v1'.encode()).hexdigest()[:16]
        filename = f"{meta['id']}-{fingerprint}.jpg"
        canvas.save(folder / filename, 'JPEG', quality=86, optimize=True)
        meta['poster'] = f'{base}/box-office-posters/{filename}'
