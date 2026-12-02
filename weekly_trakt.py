"""Weekly unique-viewer charts, with recent-release and audience filters."""
from datetime import date, timedelta
from urllib.parse import urlencode

DEFINITIONS = [
    dict(id='n1_weekly_movies', name='Top 10 Movies This Week', type='movie', group='Weekly Top 10', mode='trakt_weekly'),
    dict(id='n1_weekly_series', name='Top 10 TV Shows This Week', type='series', group='Weekly Top 10', mode='trakt_weekly'),
]
IDS = {s['id'] for s in DEFINITIONS}


def chart(spec, today, client_id, fetch, tmdb, preview):
    import json
    movie = spec['type'] == 'movie'
    kind = 'movie' if movie else 'tv'
    key = 'movie' if movie else 'show'
    endpoint = 'movies' if movie else 'shows'
    headers = {'trakt-api-key': client_id, 'trakt-api-version': '2', 'Accept': 'application/json'}
    rows, seen = [], set()
    for page in range(1, 6):
        url = 'https://api.trakt.tv/' + endpoint + '/watched/weekly?' + urlencode({'page': page, 'limit': 100})
        batch = json.loads(fetch(url, headers=headers))
        if not isinstance(batch, list):
            raise ValueError('Invalid Trakt chart')
        for entry in sorted(batch, key=lambda x: x.get('watcher_count', 0), reverse=True):
            count = entry.get('watcher_count')
            ids = entry.get(key, {}).get('ids', {})
            tmdb_id, imdb = ids.get('tmdb'), ids.get('imdb')
            if not isinstance(count, int) or count <= 0 or not tmdb_id or not imdb or imdb in seen:
                continue
            from urllib.error import HTTPError
            try:
                details = tmdb('/' + kind + '/' + str(tmdb_id))
            except HTTPError as err:
                if err.code == 404:
                    continue
                raise
            if details.get('adult') or any(g.get('id') == 16 for g in details.get('genres', [])):
                continue
            released = details.get('release_date') if movie else (details.get('last_episode_to_air') or {}).get('air_date')
            try:
                age = (today - date.fromisoformat(released or '')).days
            except ValueError:
                continue
            if not 0 <= age <= (90 if movie else 30):
                continue
            # TMDB community rating, not an IMDb rating.
            if details.get('vote_average', 0) < 7 or details.get('vote_count', 0) < 100:
                continue
            note = f"#{len(rows)+1} · {count:,} Trakt viewers this week · TMDB {details['vote_average']:.1f}/10"
            item = preview(kind, details, verified_note=note, imdb_id=imdb)
            if item and item.get('poster'):
                rows.append(item)
                seen.add(imdb)
            if len(rows) == 10:
                return rows, 'Trakt weekly unique viewers; recent titles; TMDB audience rating'
        if not batch:
            break
    if not rows:
        raise ValueError('No eligible weekly titles')
    return rows, 'Trakt weekly unique viewers; fewer than ten titles passed the filters'
