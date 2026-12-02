"""Turn the saved browsing labels into source-filtered static catalogs."""
import re


BROWSE_GROUPS = ('Genres',)
BROWSE_PAGE_SIZE = 100

MOVIE_GENRES = {
    'Action': '28', 'Comedy': '35', 'Romance': '10749', 'Horror': '27',
    'Mystery': '9648', 'Thriller': '53', 'Sci-Fi': '878', 'Fantasy': '14',
    'Adventure': '12', 'Drama': '18', 'Crime': '80', 'Music': '10402',
    'Western': '37', 'War': '10752',
    'Documentary': '99', 'Animation': '16', 'Family & Kids': '10751',
}
TV_GENRES = {
    'Action': '10759', 'Comedy': '35', 'Mystery': '9648',
    'Sci-Fi': '10765', 'Fantasy': '10765', 'Adventure': '10759',
    'Drama': '18', 'Crime': '80', 'Western': '37', 'War': '10768',
    'Documentary': '99', 'Animation': '16', 'Family & Kids': '10751|10762',
}
# TMDB combines some TV genres and has no TV genre for several movie labels.
# Keywords narrow combined genres or supply the missing classification.
TV_KEYWORDS = {
    'Action': 'action|martial arts|superhero',
    'Adventure': 'adventure|expedition|treasure hunt',
    'Sci-Fi': 'science fiction|space travel|time travel',
    'Fantasy': 'fantasy|magic|supernatural',
    'Romance': 'romance|romantic comedy', 'Horror': 'horror|supernatural horror',
    'Thriller': 'thriller|psychological thriller', 'Music': 'music|musician|musical',
    'War': 'war|world war ii|world war i|military|civil war',
}


def build_browse_catalogs(labels, today):
    """One movie and one series catalog per saved genre."""
    rows = []
    for label in labels['Genres']:
        slug = re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')
        for kind in ('movie', 'series'):
            is_movie = kind == 'movie'
            date_key = 'primary_release_date.lte' if is_movie else 'first_air_date.lte'
            params = {
                'sort_by': 'popularity.desc',
                'include_adult': 'false',
                'vote_count.gte': '20',
                date_key: str(today),
                # Exclude TMDB's anime keyword without removing Western animation.
                'without_keywords': '210024',
            }
            if label != 'Animation':
                params['without_genres'] = '16'
            genre = (MOVIE_GENRES if is_movie else TV_GENRES).get(label)
            if genre:
                params['with_genres'] = genre
            keyword = None if is_movie else TV_KEYWORDS.get(label)
            row = {
                'id': f'browse_genre_{slug}_{kind}',
                'name': f'Genre · {label} · {"Movies" if is_movie else "Series"}',
                'type': kind,
                'group': 'Genres',
                'mode': 'discover_keyword' if keyword else 'discover',
                'params': params,
                'note': 'TMDB genre/keyword selection; not streaming-service availability',
                'browse_label': label,
            }
            if keyword:
                row['keyword'] = keyword
            rows.append(row)
    return rows
