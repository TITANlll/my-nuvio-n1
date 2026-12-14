"""Check the public manifest and every catalog route without API credentials."""
import json
import sys
import argparse
from favorite_actors import IDS as FAVORITE_IDS
from weekly_trakt import IDS as WEEKLY_IDS
from lifetime_viewers import IDS as LIFETIME_IDS
from worldwide_box_office import SPEC as BOX_SPEC
import re
from urllib.parse import quote
from urllib.request import urlopen
from browse_catalogs import BROWSE_GROUPS, BROWSE_PAGE_SIZE
from live_tv_collection import ITEM as LIVE_TV_ITEM, CATALOG as LIVE_TV_CATALOG, validate as validate_live_tv, PRIVATE_ADDON_ID, PRIVATE_CATALOG
from generate import COLLECTION_NETWORKS, COLLECTION_PRESETS, ROOT, collection_network


def read_json(url):
    with urlopen(url, timeout=30) as response:
        if response.status != 200:
            raise ValueError('Expected HTTP 200')
        return json.load(response)


def read_metas(url, kind, shahid=False):
    metas = read_json(url).get('metas')
    if not isinstance(metas, list) or any(
        not re.fullmatch(r'(?:tt[0-9]+|tmdb:[0-9]+|n1shahid-[0-9]+)' if shahid else r'tt[0-9]+', m.get('id', '')) or m.get('type') != kind or not m.get('name')
        for m in metas
    ):
        raise ValueError('Invalid catalog metadata')
    return metas


def verify_collection_presets(base, addon_id, expected):
    for filename in COLLECTION_PRESETS:
        folders = {
            folder['title'].split(maxsplit=1)[0].lower(): folder
            for collection in read_json(f'{base}/{filename}')
            for folder in collection['folders']
        }
        for network, routes in expected.items():
            folder = folders[network]
            for field in ('catalogSources', 'sources'):
                if field == 'sources' and field not in folder:
                    continue
                actual = [
                    (source['type'], source['catalogId']) for source in folder[field]
                    if source.get('addonId') == addon_id
                    and collection_network(source['catalogId']) in COLLECTION_NETWORKS
                ]
                if len(actual) != len(routes) or set(actual) != routes:
                    raise ValueError(f'Incomplete {network} folder in {filename}')


def verify(base, expected_version=None):
    base = base.rstrip('/')
    if not base.startswith('https://'):
        raise ValueError('Expected a public HTTPS base URL')
    manifest = read_json(base + '/manifest.json')
    if expected_version and manifest.get('version') != expected_version:
        raise ValueError('Expected updated addon version')
    if manifest.get('id') != 'com.mynuvio.buildn1' or 'catalog' not in manifest.get('resources', []):
        raise ValueError('Unexpected addon manifest')
    for resource in manifest['resources']:
        if resource == 'catalog':
            continue
        if resource == {'name': resource.get('name'), 'types': ['tv'], 'idPrefixes': [LIVE_TV_ITEM]} and resource.get('name') in ('meta', 'stream'):
            continue
        if (resource.get('idPrefixes') == ['n1shahid-'] and resource.get('name') in ('meta', 'stream')
                and set(resource.get('types', [])) <= {'series', 'movie', 'tv'}):
            continue
        if resource.get('name') != 'meta' or not resource.get('idPrefixes'):
            raise ValueError('Unexpected addon resource')
        for imdb in resource['idPrefixes']:
            if imdb == 'tt36838527':
                detail = read_json(base + '/meta/series/' + imdb + '.json')['meta']
                if (detail['id'] != imdb or not any(t['source'] == 'xo0g9Y5syCE' for t in detail['trailers'])
                        or not {f'{imdb}:1:{n}' for n in range(1, 5)} <= {v['id'] for v in detail['videos']}):
                    raise ValueError('Obsess trailer or episodes missing')
    catalogs = manifest.get('catalogs', [])
    if not catalogs:
        raise ValueError('Manifest contains no catalogs')
    paginated = {
        (catalog['type'], catalog['id']) for catalog in catalogs
        if {'name': 'skip', 'isRequired': False} in catalog.get('extra', [])
    }
    browse_totals = {}
    if paginated or expected_version:
        browse_totals = {
            (catalog['type'], catalog['id']): catalog['entries']
            for catalog in read_json(base + '/status.json')['catalogs']
            if catalog['section'] in BROWSE_GROUPS and catalog['status'] == 'active'
        }
        if paginated != browse_totals.keys():
            raise ValueError('Unexpected pagination scope')
    # Since 1.10.19 all non-ranked rows are deliberately collection-only.
    modern_home = bool(expected_version and re.fullmatch(r'\d+\.\d+\.\d+', expected_version)
                       and tuple(map(int, expected_version.split('.'))) >= (1, 10, 19))
    strict_home = modern_home or expected_version in ('1.10.13', '1.10.15', '1.10.16', '1.10.17', '1.10.18')
    expected_home = set(WEEKLY_IDS)
    if modern_home or expected_version == '1.10.18':
        expected_home.update(LIFETIME_IDS)
    if modern_home or expected_version in ('1.10.15', '1.10.16', '1.10.17', '1.10.18'):
        status = read_json(base + '/status.json')['catalogs']
        box = next((s for s in status if s['id'] == BOX_SPEC['id']), None)
        if not box or box['status'] not in ('held', 'active'):
            raise ValueError('Missing Mojo source status')
        if box['status'] == 'active':
            expected_home.add(BOX_SPEC['id'])
        elif any(c['id'] == BOX_SPEC['id'] for c in catalogs):
            raise ValueError('Unverified box office must not be published')
    if expected_version == '1.10.30':
        favorite_status = {s['id']: s['status'] for s in status if s['id'] in FAVORITE_IDS}
        if set(favorite_status) != FAVORITE_IDS or any(v not in ('held', 'active') for v in favorite_status.values()):
            raise ValueError('Missing favorite actor source status')
        expected_home.update(k for k, v in favorite_status.items() if v == 'active')
    if modern_home and tuple(map(int, expected_version.split('.'))) >= (1, 10, 31):
        if any(c['id'] in FAVORITE_IDS for c in catalogs) or any(s['id'] in FAVORITE_IDS for s in status):
            raise ValueError('Favorite Actors must be published only by the independent addon')
    if strict_home and {c['id'] for c in catalogs if c.get('showInHome') is True} != expected_home:
        raise ValueError('Unexpected Home catalog set')
    seen = set()
    collection_routes = {}
    for catalog in catalogs:
        key = (catalog['type'], catalog['id'])
        network = collection_network(catalog['id'])
        collection_only = (catalog['id'] not in expected_home if strict_home
                           else network in COLLECTION_NETWORKS or key in browse_totals)
        if collection_only and catalog.get('showInHome') is not False:
            raise ValueError('Network catalog still appears on Home')
        if not collection_only and catalog.get('showInHome') is False:
            raise ValueError('Unexpected change to Home catalog visibility')
        if network in COLLECTION_NETWORKS:
            collection_routes.setdefault(network, set()).add(key)
        if key == ('tv', LIVE_TV_CATALOG):
            if key in seen or catalog.get('showInHome') is not False:
                raise ValueError('Duplicate or visible Home TV catalog')
            seen.add(key)
            validate_live_tv(
                read_json(f'{base}/catalog/tv/{LIVE_TV_CATALOG}.json'),
                read_json(f'{base}/meta/tv/{LIVE_TV_ITEM}.json'),
                read_json(f'{base}/stream/tv/{LIVE_TV_ITEM}.json'))
            for name in ('meta', 'stream'):
                if {'name': name, 'types': ['tv'], 'idPrefixes': [LIVE_TV_ITEM]} not in manifest['resources']:
                    raise ValueError('Missing TV playback resource')
            for filename in COLLECTION_PRESETS:
                folders = [f for c in read_json(f'{base}/{filename}') for f in c['folders'] if f.get('title') == 'LIVE']
                if len(folders) != 1:
                    raise ValueError('LIVE collection tile missing')
                if folders[0].get('coverImageUrl') != 'https://titanlll.github.io/my-nuvio-n1/covers/live.png':
                    raise ValueError('LIVE collection artwork missing')
                for field in ('catalogSources', 'sources'):
                    sources = folders[0][field]
                    if [(s.get('addonId'), s.get('type'), s.get('catalogId')) for s in sources] != [(PRIVATE_ADDON_ID, 'tv', PRIVATE_CATALOG)]:
                        raise ValueError('TV collection not linked to private TV-P addon')
            continue
        if key in seen or key[0] not in (('movie', 'series', 'tv') if network == 'shahid' else ('movie', 'series')):
            raise ValueError('Invalid or duplicate catalog')
        seen.add(key)
        url = base + '/catalog/' + '/'.join(quote(part, safe='') for part in key)
        metas = read_metas(url + '.json', key[0], shahid=network == 'shahid')
        if network == 'shahid' and metas and metas[0]['id'].startswith('n1shahid-'):
            ident = metas[0]['id']
            detail = read_json(f'{base}/meta/{key[0]}/{ident}.json')['meta']
            streams = read_json(f'{base}/stream/{key[0]}/{ident}.json')['streams']
            if (detail.get('id') != ident or not streams or
                    not streams[0].get('externalUrl', '').startswith('https://shahid.mbc.net/ar/')):
                raise ValueError('Missing official Shahid watch link')
        if catalog['id'] in FAVORITE_IDS and len({m['id'] for m in metas}) != len(metas):
            raise ValueError('Duplicate favorite actor title')
        if not metas:
            raise ValueError('Catalog has no entries')
        if catalog['id'] in LIFETIME_IDS | {BOX_SPEC['id']}:
            if not any(meta.get('trailers') for meta in metas):
                raise ValueError(f"No Home trailers in {catalog['id']}")
        if catalog['id'] in LIFETIME_IDS:
            if len(metas) != 100 or len({m['id'] for m in metas}) != 100:
                raise ValueError('Incomplete lifetime chart')
            counts = []
            for rank, meta in enumerate(metas, 1):
                match = re.match(r'#(\d+) · ([0-9,]+) (?:covered viewings|season-equivalent views)', meta.get('description', ''))
                if not match or int(match[1]) != rank or not meta.get('poster', '').startswith(base + '/lifetime-posters/'):
                    raise ValueError('Invalid lifetime rank, source or poster')
                counts.append(int(match[2].replace(',', '')))
            if counts != sorted(counts, reverse=True) or min(counts) <= 0:
                raise ValueError('Lifetime counts out of order')
            with urlopen(metas[0]['poster'], timeout=30) as image:
                if image.status != 200 or image.read(2) != b'\xff\xd8':
                    raise ValueError('Lifetime poster unavailable')
        if catalog['id'] == BOX_SPEC['id']:
            if len(metas) > 50 or len({m['id'] for m in metas}) != len(metas):
                raise ValueError('Invalid box office catalog size')
            grosses = []
            for rank, meta in enumerate(metas, 1):
                match = re.match(r'#(\d+) \| Worldwide reported gross: \$([0-9,]+) USD \| Box Office Mojo via API.SH', meta.get('description', ''))
                if not match or int(match[1]) != rank or not meta.get('poster', '').startswith(base + '/box-office-posters/'):
                    raise ValueError('Invalid box office rank, source or poster')
                grosses.append(int(match[2].replace(',', '')))
            if grosses != sorted(grosses, reverse=True) or min(grosses) <= 0:
                raise ValueError('Box office revenue out of order')
            with urlopen(metas[0]['poster'], timeout=30) as image:
                if image.status != 200 or image.read(2) != b'\xff\xd8':
                    raise ValueError('Box office badge artwork unavailable')
        if key in browse_totals:
            total = browse_totals[key]
            if len(metas) != min(total, BROWSE_PAGE_SIZE):
                raise ValueError('Unexpected first page size')
            if total > len(metas):
                second = read_metas(f'{url}/skip={len(metas)}.json', key[0])
                seen_ids = {m['id'] for m in metas}
                if len(second) != min(total - len(metas), BROWSE_PAGE_SIZE) or any(
                    m['id'] in seen_ids for m in second
                ):
                    raise ValueError('Unexpected second page')
            if read_metas(f'{url}/skip={total}.json', key[0]):
                raise ValueError('Expected empty page at catalog end')
    if paginated or expected_version:
        filename = 'nuvio-genres-moods.json'
        expected = json.loads((ROOT / filename).read_text(encoding='utf-8'))
        collections = read_json(base + '/' + filename)
        if collections != expected:
            raise ValueError('Live Genres preset differs from the saved rows or contains an obsolete collection')
        planned_routes = {(source['type'], source['catalogId'])
                          for folder in expected[0]['folders']
                          for source in folder['catalogSources']}
        if (paginated != planned_routes
                or any(catalog['id'].startswith('browse_mood_') for catalog in catalogs)):
            raise ValueError('Missing genre rows or obsolete mood catalogs in the manifest')
    if expected_version and tuple(map(int, expected_version.split('.'))) >= (1, 10, 27) and ('tv', LIVE_TV_CATALOG) not in seen:
        raise ValueError('Missing main addon Live TV catalog')
    if collection_routes:
        verify_collection_presets(base, manifest['id'], collection_routes)
        counts = ', '.join(f'{network}={len(routes)}' for network, routes in sorted(collection_routes.items()))
        print(f'Verified collection-only catalogs and both presets ({counts})')
    print(f'Verified {len(catalogs)} catalogs and pagination for {len(paginated)}: {base}/manifest.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('--expected-version')
    args = parser.parse_args()
    try:
        verify(args.base, args.expected_version)
    except Exception as err:
        # Avoid printing arbitrary response bodies or request details.
        # Explicit validator errors describe public catalog invariants only.
        detail = str(err) if type(err) is ValueError else ''
        raise SystemExit('Live verification failed: ' + type(err).__name__ + (': ' + detail if detail else ''))
