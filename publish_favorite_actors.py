"""Publish Favorite Actors independently of all N1 network catalogs."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError

import favorite_actors as f
import generate as g

ADDON_ID = 'com.mynuvio.favoriteactors'
VERSION = '1.0.2'
ROW_LIMIT = 100
REQUIRED = {s['id'] for s in f.DEFINITIONS if s['sort'] != 'coming'}

def build(out, builder, limit=ROW_LIMIT):
    out = Path(out)
    output = []
    status = []
    for spec in f.DEFINITIONS:
        rows, reason = builder.row(spec, limit)
        clean = []
        seen = set()
        for row in rows:
            if (row.get('type') != spec['type'] or not re.fullmatch(r'tt\d+', row.get('id', ''))
                    or not row.get('name')):
                raise ValueError('Invalid favorite actor metadata')
            if row['id'] not in seen:
                clean.append({k: v for k, v in row.items() if not k.startswith('_')})
                seen.add(row['id'])
        if not clean and spec['id'] in REQUIRED:
            raise ValueError('No eligible released titles in ' + spec['id'])
        status.append({'id': spec['id'], 'entries': len(clean),
                       'status': 'active' if clean else 'held', 'reason': reason})
        if clean:
            target = out / 'catalog' / spec['type'] / (spec['id'] + '.json')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({'metas': clean}, ensure_ascii=False), encoding='utf-8')
            output.append({k: spec[k] for k in ('id', 'type', 'name')} | {'showInHome': True})
    manifest = {'id': ADDON_ID, 'version': VERSION, 'name': 'N1 · Favorite Actors',
                'description': 'Personal TMDB cast catalogs; independent of Netflix and MDBList.',
                'types': ['movie', 'series'], 'resources': ['catalog'], 'catalogs': output}
    out.mkdir(parents=True, exist_ok=True)
    (out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    (out / 'status.json').write_text(json.dumps({'built_utc': datetime.now(timezone.utc).isoformat(),
                                               'actor_count': len(builder.ids), 'catalogs': status},
                                              ensure_ascii=False), encoding='utf-8')
    return status

def main(out):
    # A dedicated probe distinguishes an invalid TMDB credential from a Netflix failure.
    try:
        g.tmdb('/configuration')
    except HTTPError as e:
        raise SystemExit(f'TMDB authentication probe failed: HTTP {e.code}') from None
    except Exception as e:
        raise SystemExit('TMDB probe failed: ' + type(e).__name__) from None
    print('TMDB configuration probe passed', flush=True)
    try:
        builder = f.CatalogBuilder(g.tmdb, g.preview, g.TODAY)
        if len(builder.ids) != len(f.CONFIG['actors']):
            raise ValueError('Actor identity count mismatch')
        print(f'Resolved {len(builder.ids)} approved actor identities', flush=True)
        for row in build(out, builder, ROW_LIMIT):
            print(row['id'], row['status'], row['entries'], flush=True)
    except HTTPError as e:
        raise SystemExit(f'Favorite Actors TMDB request failed: HTTP {e.code}') from None
    except ValueError as e:
        # The module emits only actor names or fixed validation errors.
        if str(e).startswith(('Favorite actor identity unresolved', 'No eligible released titles', 'Actor identity count mismatch', 'Invalid favorite actor metadata')):
            raise SystemExit(str(e)) from None
        raise SystemExit('Favorite Actors validation failed') from None
    except Exception as e:
        raise SystemExit('Favorite Actors build failed: ' + type(e).__name__) from None

if __name__ == '__main__':
    main(sys.argv[1])
