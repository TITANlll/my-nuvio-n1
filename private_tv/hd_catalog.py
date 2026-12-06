"""Build a separate Saudi HD catalog from the configured and curated sources."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from private_tv.saudi_hd import CANDIDATES, channel_key, clear_lines, fetch

CATALOG = "saudi-arabia-hd"
PREFIX = "n1saudihd:"
LINEUP = json.loads(Path(__file__).with_name("saudi_lineup.json").read_text())
EXTRA = (
    ("MBC Masr Drama", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-masr-drama/567b703c19ede6598222de81b0e4508b/index.m3u8"),
)
ALIASES = {"rotanakhalejia": "rotanakhalijia"}

def key(name):
    normalized = channel_key(name)
    return ALIASES.get(normalized, normalized)

def hd_master(url, loader=fetch):
    host = urlsplit(url).hostname
    lines = clear_lines(loader(url, host))
    audio = {}
    for line in lines:
        if line.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in line:
            group = re.search(r'GROUP-ID="([^"]+)"', line)
            if group:
                audio.setdefault(group[1], []).append(line)
    def absolute(path):
        resolved = urljoin(url, path)
        if urlsplit(resolved).netloc != urlsplit(url).netloc or urlsplit(resolved).scheme != "https":
            raise ValueError("Unexpected media location")
        return resolved
    variants = []
    tracks = []
    for line, path in zip(lines, lines[1:]):
        if not line.startswith("#EXT-X-STREAM-INF:") or not path or path.startswith("#"):
            continue
        size = re.search(r'[:,]RESOLUTION=(\d+)x(\d+)', line)
        if not size or int(size[1]) < 1280 or int(size[2]) < 720:
            continue
        group = re.search(r'[:,]AUDIO="([^"]+)"', line)
        if group and group[1] not in audio:
            continue
        if not group and not re.search(r'CODECS="[^"]*(?:mp4a|ac-3|ec-3|opus)', line, re.I):
            continue
        variant = absolute(path.strip())
        try:
            media = clear_lines(loader(variant, host))
            segments = [s for s in media if s and not s.startswith("#")]
            if not segments or not any(s.startswith("#EXTINF:") for s in media):
                continue
            data = loader(urljoin(variant, segments[-1]), host, True)
            if not data or data.lstrip().startswith((b"<", b"{", b"#")):
                continue
        except (OSError, ValueError):
            continue
        for track in audio.get(group[1], []) if group else []:
            track = re.sub(r'URI="([^"]+)"', lambda m: 'URI="' + absolute(m[1]) + '"', track)
            if track not in tracks:
                tracks.append(track)
        line = re.sub(r',(?:SUBTITLES|CLOSED-CAPTIONS)="[^"]+"', '', line)
        variants.extend((line, variant))
    if variants:
        return "\n".join(["#EXTM3U", *tracks, *variants, ""])

def build(channels, checker=hd_master):
    sources = {}
    for name, url in [*((s["name"], s["url"]) for s in channels), *CANDIDATES, *EXTRA]:
        sources.setdefault(key(name), []).append(url)
    def check(row):
        slug = key(row["name"])
        for url in dict.fromkeys(sources.get(slug, [])):
            try:
                playlist = checker(url)
            except (OSError, ValueError):
                continue
            if playlist:
                meta = {"type": "tv", "id": PREFIX + slug, "name": row["name"],
                        "genres": [row["group"]], "posterShape": "landscape"}
                if row.get("logo"):
                    meta.update(poster=row["logo"], logo=row["logo"])
                return meta["id"], (meta, url)
    with ThreadPoolExecutor(max_workers=16) as pool:
        return dict(item for item in pool.map(check, LINEUP) if item)
