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
    ("Quran TV", "https://cdnamd-hls-globecast.akamaized.net/live/ramdisk/saudi_quran/hls1/saudi_quran.m3u8"),
    ("MBC Masr Drama", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-masr-drama/567b703c19ede6598222de81b0e4508b/index.m3u8"),
    ("MBC 1", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-1/15cf99af5de54063fdabfefe66adc075/index.m3u8"),
    ("MBC 4", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-4/24f134f1cd63db9346439e96b86ca6ed/index.m3u8"),
    ("MBC 5", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-5/ee6b000cee0629411b666ab26cb13e9b/index.m3u8"),
    ("MBC+ Drama", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-plus-drama/e37251ec2aac8f6c98f75cd0fa37cd28/index.m3u8"),
    ("MBC Bollywood", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-bollywood/546eb40d7dcf9a209255dd2496903764/index.m3u8"),
    ("MBC Masr", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-masr/956eac069c78a35d47245db6cdbb1575/index.m3u8"),
    ("MBC Masr 2", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-masr-2/754931856515075b0aabf0e583495c68/index.m3u8"),
    ("MBC Iraq", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-iraq/e38c44b1b43474e1c39cb5b90203691e/index.m3u8"),
    ("MBC Persia", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-mbc-persia/818ee8e4b592dc497608f066d825bfb4/index.m3u8"),
    ("Rotana Cinema Egypt", "https://rotana.hibridcdn.net/rotananet/cinemamasr_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Al Hadath", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-hadath/2ff87ec4c2f3ede35295a20637d9f8fd/index.m3u8"),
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
    validated_audio = {}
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
        if group:
            if group[1] not in validated_audio:
                accessible = []
                for track in audio[group[1]]:
                    uri = re.search(r'URI="([^"]+)"', track)
                    if uri:
                        try:
                            audio_url = absolute(uri[1])
                            audio_media = clear_lines(loader(audio_url, host))
                            if not any(s.startswith("#EXTINF:") for s in audio_media):
                                continue
                        except (OSError, ValueError):
                            continue
                        track = track.replace(uri[0], 'URI="' + audio_url + '"')
                    accessible.append(track)
                validated_audio[group[1]] = accessible
            if not validated_audio[group[1]]:
                continue
            for track in validated_audio[group[1]]:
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
