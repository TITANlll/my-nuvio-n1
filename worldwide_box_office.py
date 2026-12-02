"""Rolling worldwide reported movie revenue via the existing TMDB API."""
from datetime import date
from io import BytesIO
from hashlib import sha256
from urllib.error import HTTPError
import re

SPEC = dict(id='n1_worldwide_box_office', name='Worldwide Box Office', type='movie',
            group='Worldwide Box Office', mode='box_office')
LIMIT = 50

def start_date(today):
    try:
        return today.replace(year=today.year - 1)
    except ValueError:  # leap day
        return today.replace(year=today.year - 1, day=28)

def label(gross):
    if gross >= 10**9:
        return f'${gross / 10**9:.2f}B'
    return f'${gross / 10**6:.1f}M'

def chart(today, tmdb, preview):
    start = start_date(today)
    params = {'primary_release_date.gte': str(start),
              'primary_release_date.lte': str(today), 'include_adult': 'false',
              'include_video': 'false', 'sort_by': 'revenue.desc'}
    candidates, seen = [], set()
    for page in range(1, 11):
        batch = tmdb('/discover/movie', {**params, 'page': page}).get('results', [])
        if not batch:
            break
        for movie in batch:
            ident = movie.get('id')
            if not ident or ident in seen:
                continue
            seen.add(ident)
            try:
                detail = tmdb('/movie/' + str(ident))
            except HTTPError as err:
                if err.code == 404:
                    continue
                raise
            try:
                released = date.fromisoformat(detail.get('release_date') or '')
            except ValueError:
                continue
            if not start <= released <= today or detail.get('adult'):
                continue
            genres = {g.get('id') for g in detail.get('genres', [])}
            if 16 in genres and detail.get('original_language') == 'ja':
                continue
            gross = detail.get('revenue')
            imdb = detail.get('imdb_id') or ''
            if type(gross) is not int or gross <= 0 or not re.fullmatch(r'tt[0-9]+', imdb) or not detail.get('poster_path'):
                continue
            meta = preview('movie', detail, imdb_id=imdb)
            if meta:
                meta['_box_gross'] = gross
                # Use the original source artwork for local rank and revenue badges.
                meta['poster'] = 'https://image.tmdb.org/t/p/w500' + detail['poster_path']
                candidates.append(meta)
        if len(candidates) >= LIMIT + 20:
            break
    rows, seen_imdb = [], set()
    for meta in sorted(candidates, key=lambda m: (-m['_box_gross'], m['id'])):
        if meta['id'] in seen_imdb:
            continue
        seen_imdb.add(meta['id'])
        rank = len(rows) + 1
        meta['_box_rank'] = rank
        meta['description'] = (f"#{rank} | Worldwide reported gross: ${meta['_box_gross']:,} USD | "
                               f"TMDB | Released in rolling 12 months. " + meta.get('description', ''))
        rows.append(meta)
        if len(rows) == LIMIT:
            break
    if not rows:
        raise ValueError('No movies with verified positive TMDB revenue')
    return rows, 'TMDB reported worldwide revenue; rolling 12 months; not an official Box Office Mojo chart'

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
