"""Bounded public metadata pilot; no private lists or playback routes."""
import re
import unicodedata
from urllib.error import HTTPError

from arabic_details import title_details

# Public examples already discussed in the upstream feature request.
# Each ID must match both the expected original title and release year.
PILOT = (
    ('movie', 1768608, ('Soy',), '2026'),
    ('movie', 1827673, ('العيون الساهرة: السّاس', 'العيون الساهرة', 'The Watchful Eyes'), '2026'),
    ('tv', 307825, ('عنبر الموت', 'Death Ward'), '2026'),
)

def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value)).casefold() if c.isalnum())

def image_path(entries, preferred, original):
    def rank(entry):
        lang = entry.get('iso_639_1')
        tier = 0 if lang == preferred else 1 if lang == original else 2 if not lang else 3
        return (tier, -(entry.get('vote_count') or 0), -(entry.get('vote_average') or 0))
    valid = [x for x in entries if isinstance(x.get('file_path'), str)
             and re.fullmatch(r'/[A-Za-z0-9_.-]+', x['file_path'])]
    return min(valid, key=rank)['file_path'] if valid else None

def trailer(data):
    candidates = [v for v in data.get('results', [])
                  if v.get('site') == 'YouTube' and v.get('official') is True
                  and v.get('type') in ('Trailer', 'Teaser')
                  and re.fullmatch(r'[A-Za-z0-9_-]{11}', v.get('key') or '')]
    return min(candidates, key=lambda v: (v['type'] != 'Trailer', -(v.get('size') or 0))) if candidates else None

def build(kind, tmdb_id, aliases, year, tmdb, existing_ids=()):
    """Yield complete, identity-verified meta routes; never overwrite existing routes."""
    path = f'/{kind}/{tmdb_id}'
    name_key = 'title' if kind == 'movie' else 'name'
    date_key = 'release_date' if kind == 'movie' else 'first_air_date'
    record = tmdb(path, {'language': 'en-US', 'append_to_response': 'external_ids,credits,videos'})
    actual = {normalized(record.get(k) or '') for k in (name_key, 'original_' + name_key)}
    if (record.get('id') != tmdb_id or (record.get(date_key) or '')[:4] != year
            or not actual.intersection(normalized(a) for a in aliases)):
        return []
    imdb = record.get('external_ids', {}).get('imdb_id') or ''
    ids = [f'tmdb:{tmdb_id}']
    if re.fullmatch(r'tt\d+', imdb):
        ids.append(imdb)
    ids = [ident for ident in ids if ident not in existing_ids]
    if not ids:
        return []
    original = record.get('original_language') or 'en'
    if not re.fullmatch(r'[a-z]{2,3}', original):
        original = 'en'
    # Explicitly unfiltered image endpoint; rank after retrieval.
    images = tmdb(path + '/images', {'language': None})
    native = {}
    if original != 'en':
        native = tmdb(path, {'language': original, 'append_to_response': 'videos'})
    selected = trailer(record.get('videos', {})) or trailer(native.get('videos', {}))
    record = dict(record)
    record['overview'] = record.get('overview') or native.get('overview') or ''
    record['images'] = dict(images)
    # Existing detail helper expects first logo; select it explicitly.
    logo = image_path(images.get('logos', []), 'en', original)
    record['images']['logos'] = [{'file_path': logo}] if logo else []
    item = {'type': 'movie' if kind == 'movie' else 'series',
            'name': record.get(name_key) or record.get('original_' + name_key),
            'description': record['overview'], 'releaseInfo': year, 'trailers': []}
    for field, group, size, fallback in (
        ('poster', 'posters', 'w500', 'poster_path'),
        ('background', 'backdrops', 'w1280', 'backdrop_path'),
    ):
        image = image_path(images.get(group, []), 'en', original) or record.get(fallback) or native.get(fallback)
        if image and re.fullmatch(r'/[A-Za-z0-9_.-]+', image):
            item[field] = 'https://image.tmdb.org/t/p/' + size + image
    if selected:
        item['trailers'] = [{'source': selected['key'], 'type': selected['type']}]
    output = []
    for ident in ids:
        detail = title_details(dict(item, id=ident), tmdb_id, tmdb, record=record)
        if not detail:
            continue
        detail['tmdbId'] = tmdb_id
        if record.get('external_ids', {}).get('tvdb_id'):
            detail['tvdbId'] = record['external_ids']['tvdb_id']
        # Never label TMDB scores as IMDb ratings.
        if selected:
            detail['trailerStreams'] = [{'ytId': selected['key'], 'title': 'Official ' + selected['type']}]
        output.append(detail)
    return output

def publish(stage, detail_ids, tmdb, write_json):
    status = []
    for kind, tmdb_id, aliases, year in PILOT:
        media_type = 'movie' if kind == 'movie' else 'series'
        try:
            details = build(kind, tmdb_id, aliases, year, tmdb, detail_ids[media_type])
            for detail in details:
                ident = detail['id']
                write_json(stage / 'meta' / media_type / (ident + '.json'), {'meta': detail})
                detail_ids[media_type].add(ident)
            status.append({'type': media_type, 'tmdbId': tmdb_id,
                           'routes': [d['id'] for d in details],
                           'status': 'published' if details else 'no new verified complete route'})
        except (OSError, ValueError, KeyError, TypeError) as err:
            # Optional pilot failure must not break the existing catalogs.
            status.append({'type': media_type, 'tmdbId': tmdb_id, 'status': type(err).__name__})
    write_json(stage / 'metadata-pilot-status.json', {'titles': status})
