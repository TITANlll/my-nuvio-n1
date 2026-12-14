"""Favorite cast discovery: strict TMDB cast billing, no MDBList calls."""
import json
import unicodedata
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

CONFIG = json.loads((Path(__file__).parent / 'data' / 'favorite_actors.json').read_text())
GROUP = 'Favorite Actors'
BEST_MIN_VOTES = 500
BEST_MIN_RUNTIME = 60
DEFINITIONS = [
    {'id': 'favorite_actors_new_movies', 'name': 'New From My Favorite Actors', 'type': 'movie', 'sort': 'new'},
    {'id': 'favorite_actors_best_movies', 'name': 'Best of My Favorite Actors', 'type': 'movie', 'sort': 'best'},
    {'id': 'favorite_actors_series', 'name': 'TV Series From My Favorite Actors', 'type': 'series', 'sort': 'new'},
    {'id': 'favorite_actors_coming_movies', 'name': 'Coming Soon · Favorite Actors · Movies', 'type': 'movie', 'sort': 'coming'},
    {'id': 'favorite_actors_coming_series', 'name': 'Coming Soon · Favorite Actors · Series', 'type': 'series', 'sort': 'coming'},
]
for spec in DEFINITIONS:
    spec.update(group=GROUP, mode='favorite_actors')
IDS = frozenset(spec['id'] for spec in DEFINITIONS)

def normalized(name):
    return ''.join(c for c in unicodedata.normalize('NFKD', name.casefold()) if c.isalnum())

def resolve_people(tmdb, names, *, use_external_ids=False):
    ids = set()
    for name in names:
        # Resolve approved actors through stable IMDb identities first in live
        # builds. A candidate ID is not trusted until TMDB returns the matching name.
        matches = set()
        if use_external_ids:
            imdb = CONFIG.get('imdb_identity_candidates', {}).get(name)
            if imdb:
                result = tmdb('/find/' + imdb, {'external_source': 'imdb_id'})
                matches = {p['id'] for p in result.get('person_results', [])
                           if not p.get('adult')
                           and normalized(p.get('name', '')) == normalized(name)}
        if not matches:
            result = tmdb('/search/person', {'query': name, 'include_adult': 'false'})
            matches = {p['id'] for p in result['results']
                       if p.get('known_for_department', 'Acting') == 'Acting'
                       and not p.get('adult')
                       and normalized(p.get('name', '')) == normalized(name)}
        if len(matches) != 1 or ids.intersection(matches):
            raise ValueError('Favorite actor identity unresolved or ambiguous: ' + name)
        ids.update(matches)
    return ids

def candidates(tmdb, ids):
    """Union cast credits by TMDB media type and ID; never use crew credits."""
    unique = {}
    for ident in sorted(ids):
        for credit in tmdb(f'/person/{ident}/combined_credits')['cast']:
            kind = credit.get('media_type')
            if kind in ('movie', 'tv') and type(credit.get('id')) is int:
                unique.setdefault((kind, credit['id']), credit)
    return unique

def release(kind, item):
    try:
        return date.fromisoformat(item.get('release_date' if kind == 'movie' else 'first_air_date') or '')
    except (ValueError, TypeError):
        return None

def eligible(kind, item, today, mode, min_rating):
    genres = item.get('genre_ids', [g['id'] for g in item.get('genres', [])])
    day = release(kind, item)
    if not day or not genres or 16 in genres or item.get('adult') or item.get('video'):
        return False
    score = item.get('vote_average') or 0
    if mode == 'best':
        # Require an established audience and exclude documentaries, including
        # mixed-genre documentaries. Runtime is checked on detailed metadata.
        if 99 in genres or (item.get('vote_count') or 0) < BEST_MIN_VOTES:
            return False
        if 'runtime' in item and (item.get('runtime') or 0) < BEST_MIN_RUNTIME:
            return False
    if mode == 'coming':
        # Unreleased, unrated titles are the sole exception to the rating floor.
        return day > today and (not item.get('vote_count') or score >= min_rating)
    return day <= today and score >= min_rating

def order_key(kind, item, mode):
    day = release(kind, item)
    if mode == 'coming':
        return (day.toordinal(), -(item.get('popularity') or 0), item['id'])
    if mode == 'best':
        return (-(item.get('vote_average') or 0), -(item.get('vote_count') or 0), -day.toordinal(), item['id'])
    return (-day.toordinal(), -(item.get('popularity') or 0), item['id'])

def top_cast(credits, ids, limit):
    return any(p.get('id') in ids and type(p.get('order')) is int and 0 <= p['order'] < limit
               for p in credits.get('cast', []))

class CatalogBuilder:
    def __init__(self, tmdb, preview, today, names=None):
        self.tmdb, self.preview, self.today = tmdb, preview, today
        self.ids = resolve_people(tmdb, CONFIG['actors'] if names is None else names, use_external_ids=names is None)
        self.pool = candidates(tmdb, self.ids)
        self.checked = {}

    def checked_title(self, kind, ident):
        key = kind, ident
        if key not in self.checked:
            try:
                detail = self.tmdb(f'/{kind}/{ident}', {'append_to_response': 'credits,external_ids'})
            except HTTPError as err:
                if err.code != 404:
                    raise
                self.checked[key] = None
            else:
                self.checked[key] = detail if top_cast(detail['credits'], self.ids, CONFIG['cast_limit']) else None
        return self.checked[key]

    def row(self, spec, limit):
        kind = 'movie' if spec['type'] == 'movie' else 'tv'
        mode = spec['sort']
        minimum = CONFIG['min_rating']
        pool = [item for (media, _), item in self.pool.items()
                if media == kind and eligible(kind, item, self.today, mode, minimum)]
        pool.sort(key=lambda item: order_key(kind, item, mode))
        # Verify billing and current metadata before using a title. Deduplicate by
        # IMDb ID as well as the already deduplicated TMDB media type and ID.
        rows = {}
        for item in pool:
            detail = self.checked_title(kind, item['id'])
            if not detail or not eligible(kind, detail, self.today, mode, minimum):
                continue
            if mode == 'best' and (detail.get('runtime') or 0) < BEST_MIN_RUNTIME:
                continue
            imdb = detail.get('external_ids', {}).get('imdb_id')
            if not isinstance(imdb, str) or not imdb.startswith('tt') or not imdb[2:].isdigit():
                continue
            card = self.preview(kind, detail, imdb_id=imdb)
            if card:
                rows.setdefault(imdb, card)
            if len(rows) >= limit:
                break
        reason = 'TMDB cast credits; top five billing; rating at least 6.0'
        if mode == 'coming':
            reason = 'TMDB cast credits; top five billing; unrated upcoming titles exempt from rating floor'
        elif mode == 'best':
            reason += '; non-documentary features at least 60 minutes; at least 500 TMDB votes; sorted by rating'
        return list(rows.values()), reason
