"""Opt-in Saudi public broadcaster HD candidates. No proxy or access-control workaround."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener

# Publicly listed broadcaster/CDN feeds; availability does not establish redistribution rights.
# https://github.com/iptv-org/iptv/blob/master/streams/sa.m3u
# https://rotana.net/en/live-hd and https://aloula.sba.sa/
CANDIDATES = (
    ("Saudi TV", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-saudi-tv/2ad66056b51fd8c1b624854623112e43/index.m3u8"),
    ("Al Ekhbariya", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-al-ekhbaria/297b3ef1cd0633ad9cfba7473a686a06/index.m3u8"),
    ("SBC", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-sbc/90e09c0c28db26435799b4a14892a167/index.m3u8"),
    ("Saudi Now", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-ksa-now/71ed3aa814c643306c0a8bc4fcc7d17f/index.m3u8"),
    ("Thikrayat", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-thikrayat/8cfa8fe0c96275735745b89c683b27e3/index.m3u8"),
    ("Al Thaqafiya", "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-thaqafeyyah/28c0d2a20dbf1dc049ce15d3973f494b/index.m3u8"),
    ("Rotana Khalejia", "https://rotana.hibridcdn.net/rotananet/khaleejiya_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Cinema KSA", "https://rotana.hibridcdn.net/rotananet/cinema_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Drama", "https://rotana.hibridcdn.net/rotananet/drama_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Comedy", "https://rotana.hibridcdn.net/rotananet/comedy_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Classic", "https://rotana.hibridcdn.net/rotananet/classical_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Clip", "https://rotana.hibridcdn.net/rotananet/clip_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Rotana Music", "https://rotana.hibridcdn.net/rotananet/music_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("LBC", "https://rotana.hibridcdn.net/rotananet/lbc_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Al Resalah", "https://rotana.hibridcdn.net/rotananet/risala_net-7Y83PP5adWixDF93/playlist.m3u8"),
    ("Asharq News", "https://live-news.asharq.com/asharq.m3u8"),
    ("Asharq Discovery", "https://svs.itworkscdn.net/asharqdiscoverylive/asharqd.smil/playlist_dvr.m3u8"),
    ("Asharq Documentary", "https://svs.itworkscdn.net/asharqdocumentarylive/asharqdocumentary.smil/playlist_dvr.m3u8"),
    ("Iqraa", "https://playlist.fasttvcdn.com/pl/dlkqw1ftuvuuzkcb4pxdcg/Iqraafasttv3/playlist.m3u8"),
)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def fetch(url, host, segment=False):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != host or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Unexpected source")
    headers = {"User-Agent": "N1-TV-P-HD/1.0"}
    if segment:
        headers["Range"] = "bytes=0-1023"
    with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=4) as response:
        return response.read(1024 if segment else 1024 * 1024)

def clear_lines(raw):
    lines = raw.decode("utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "#EXTM3U":
        return []
    if any(x.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")) and not re.search(r"(?:^|[:,])METHOD=NONE(?:,|$)", x) for x in lines):
        return []
    if "#EXT-X-ENDLIST" in lines:
        return []
    return lines

def hd_height(url, loader=fetch):
    host = urlsplit(url).hostname
    lines = clear_lines(loader(url, host))
    variants = []
    for i, line in enumerate(lines[:-1]):
        if not line.startswith("#EXT-X-STREAM-INF:"):
            continue
        match = re.search(r"(?:^|,)RESOLUTION=(\d+)x(\d+)(?:,|$)", line.split(":", 1)[1])
        if not match or lines[i+1].startswith("#"):
            continue
        width, height = map(int, match.groups())
        if width >= 1280 and height >= 720:
            variants.append((height, urljoin(url, lines[i+1].strip())))
    # Bound work; no credentials, spoofed headers, proxy, or alternate region.
    for height, variant in sorted(set(variants), reverse=True)[:3]:
        try:
            media = clear_lines(loader(variant, host))
            segments = [x.strip() for x in media if x.strip() and not x.startswith("#")]
            if not any(x.startswith("#EXTINF:") for x in media):
                continue
            for segment in reversed(segments[-2:]):
                try:
                    data = loader(urljoin(variant, segment), host, True)
                except (OSError, ValueError):
                    continue
                if data and not data.lstrip().startswith((b"<", b"{", b"#")):
                    return height
        except (OSError, ValueError):
            continue
    return 0

def channel_key(name):
    name = re.sub(r"^\d+\s*\|\s*", "", name).split(" | ", 1)[0].lower()
    name = name.replace("+", "plus")
    name = re.sub(r"\b(?:full\s*hd|hd|fhd|720p|1080p)\b", "", name)
    return re.sub(r"[^a-z0-9]", "", name)

def expand(private, existing, checker=hd_height):
    # Preserve explicit user-configured sources; upgrade only matching inherited public feeds.
    result = [dict(s) for s in existing]
    protected = {channel_key(s["name"]) for s in private}
    urls = {s["url"] for s in result}
    def probe(entry):
        name, url = entry
        if channel_key(name) in protected:
            return None
        try:
            height = checker(url)
            if height >= 720:
                return {"name": name, "title": name, "url": url,
                        "description": f"Saudi TV | {height}p advertised maximum",
                        "behaviorHints": {"notWebReady": True}}
        except Exception:
            pass
        return None
    with ThreadPoolExecutor(max_workers=12) as pool:
        new = list(pool.map(probe, CANDIDATES))
    count = 0
    for item in new:
        if item is None:
            continue
        key = channel_key(item["name"])
        index = next((i for i, s in enumerate(result) if channel_key(s["name"]) == key), None)
        if index is not None:
            if result[index]["url"] != item["url"] and item["url"] in urls:
                continue
            urls.discard(result[index]["url"])
            result[index] = item
        elif item["url"] not in urls:
            result.append(item)
        else:
            continue
        urls.add(item["url"])
        count += 1
    print(f"Saudi HD: {count} of {len(CANDIDATES)} candidates passed advertised HD and clear segment checks", flush=True)
    return result
