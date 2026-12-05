"""Isolated Saudi free-to-air live TV pilot; does not change the N1 manifest."""
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

CHANNELS = [
    ("arabiya", "Al Arabiya | العربية", "https://live.alarabiya.net/alarabiapublish/alarabiya.smil/playlist.m3u8", "https://live.alarabiya.net/"),
    ("hadath", "Al Hadath | الحدث", "https://live.alarabiya.net/alarabiapublish/alhadath.smil/playlist.m3u8", "https://www.alhadath.net/live-stream"),
    ("saudi-tv", "Saudi TV | السعودية", "https://cdn-globecast.akamaized.net/live/eds/saudi_tv/hls_roku/index.m3u8", "https://www.aloula.sa/"),
    ("ekhbariya", "Al Ekhbariya | الإخبارية", "https://cdn-globecast.akamaized.net/live/eds/al_ekhbariya/hls_roku/index.m3u8", "https://www.aloula.sa/"),
    ("quran", "Quran TV | القرآن الكريم", "https://cdn-globecast.akamaized.net/live/eds/saudi_quran/hls_roku/index.m3u8", "https://www.aloula.sa/"),
    ("sunnah", "Sunnah TV | السنة النبوية", "https://cdn-globecast.akamaized.net/live/eds/saudi_sunnah/hls_roku/index.m3u8", "https://www.aloula.sa/"),
]
# Artwork URLs sourced from public channel-logo metadata; not a rights certification.
LOGOS = {
    "arabiya": "https://i.imgur.com/NXFkYFj.png",
    "hadath": "https://i.imgur.com/De4SEWE.png",
    "saudi-tv": "https://i.imgur.com/GRQTndk.png",
    "ekhbariya": "https://i.imgur.com/WcRlHQm.png",
    "quran": "https://aloula.faulio.com/storage/mediagallery/da/6c/fullhd_7eaf7e165c4cad5b3a45eff65d2011e18be5d670.png",
    "sunnah": "https://aloula.faulio.com/storage/mediagallery/33/92/fullhd_879e557011826f507a045b4e0b4c3b57ba93edae.png"
}
PREFIX = "n1live:"
CATALOG = "saudi-live"
ALLOWED_HOSTS = {"live.alarabiya.net", "cdn-globecast.akamaized.net"}

def fetch(url, limit=1024*1024, partial=False):
    if urlparse(url).scheme != "https" or urlparse(url).hostname not in ALLOWED_HOSTS:
        raise ValueError("unapproved host")
    headers = {"User-Agent": "N1-Live-Health/1.0"}
    if partial:
        headers["Range"] = "bytes=0-1023"
    with urlopen(Request(url, headers=headers), timeout=7) as response:
        if urlparse(response.geturl()).scheme != "https" or urlparse(response.geturl()).hostname not in ALLOWED_HOSTS:
            raise ValueError("unapproved redirect")
        return response.read(limit), response.geturl()

def verify_hls(url, loader=fetch):
    """Verify a clear HLS media playlist and accessible segment, not TV playback."""
    for _ in range(4):
        raw, final_url = loader(url)
        lines = raw.decode("utf-8-sig").splitlines()
        if not lines or lines[0].strip() != "#EXTM3U":
            return False
        if any(x.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")) and "METHOD=NONE" not in x for x in lines):
            return False
        if any(x.strip() == "#EXT-X-ENDLIST" for x in lines):
            return False
        entries = [x.strip() for x in lines if x.strip() and not x.startswith("#")]
        if not entries:
            return False
        if any(x.startswith("#EXT-X-STREAM-INF:") for x in lines):
            url = urljoin(final_url, entries[0])
            continue
        if not any(x.startswith("#EXTINF:") for x in lines):
            return False
        data, _ = loader(urljoin(final_url, entries[-1]), 1024, True)
        return bool(data) and not data.lstrip().lower().startswith((b"<", b"{", b"#extm3u"))
    return False

def check(channel):
    try:
        return channel, "playlist_and_segment_reachable" if verify_hls(channel[2]) else "held_invalid_or_protected"
    except Exception as exc:
        return channel, "held_" + type(exc).__name__

def logo_card(slug, root, base_url):
    """Validate image and fit without stretching on a neutral dark landscape card."""
    from PIL import Image
    from io import BytesIO
    url = LOGOS[slug]
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("logo too large")
    with Image.open(BytesIO(raw)) as source:
        if source.width * source.height > 16000000:
            raise ValueError("logo dimensions too large")
        image = source.convert("RGBA")
    bounds = image.getbbox()
    if bounds:
        image = image.crop(bounds)
    image.thumbnail((560, 280), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (640, 360), "#20242b")
    canvas.alpha_composite(image, ((640-image.width)//2, (360-image.height)//2))
    target = root / "logos" / (slug + ".png")
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(target, optimize=True)
    return base_url.rstrip("/") + "/logos/" + slug + ".png"

def write_json(root, path, data):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def build(root=Path("site/saudi-live"), checker=check, artwork=None):
    import os
    base_url = os.environ.get("PAGE_URL", "https://titanlll.github.io/my-nuvio-n1").rstrip("/") + "/saudi-live"
    if artwork is None:
        artwork = logo_card if checker is check else lambda slug, root, base_url: LOGOS[slug]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(checker, CHANNELS))
    active = []
    status = []
    for channel, state in results:
        slug, name, url, source = channel
        status.append({"name": name, "source": source, "state": state})
        if state != "playlist_and_segment_reachable":
            continue
        item = {"id": PREFIX + slug, "type": "tv", "name": name,
                "description": "Free-to-air live channel; network availability may vary."}
        try:
            card = artwork(slug, root, base_url)
            item.update({"poster": card, "posterShape": "landscape", "logo": LOGOS[slug]})
            status[-1]["artwork"] = "available"
        except Exception as exc:
            status[-1]["artwork"] = "held_" + type(exc).__name__
        active.append(item)
        write_json(root, "meta/tv/" + item["id"] + ".json", {"meta": item})
        write_json(root, "stream/tv/" + item["id"] + ".json",
                   {"streams": [{"name": "Live HLS", "title": name, "url": url,
                                  "behaviorHints": {"notWebReady": True}}]})
    write_json(root, "catalog/tv/" + CATALOG + ".json", {"metas": active})
    write_json(root, "manifest.json", {
        "id": "com.n1.saudi-live", "version": "0.1.0",
        "name": "N1 Saudi Live TV (Pilot)", "description": "Free-to-air channels with build-time HLS checks.",
        "types": ["tv"], "resources": ["catalog", "meta", "stream"],
        "idPrefixes": [PREFIX],
        "catalogs": [{"type": "tv", "id": CATALOG, "name": "Saudi Live TV"}] if active else []
    })
    write_json(root, "status.json", {"checked_at": datetime.now(timezone.utc).isoformat(),
                                    "active": len(active), "channels": status,
                                    "limitation": "HTTP HLS checks only; not device playback or rights certification."})
    print("Saudi live pilot:", len(active), "of", len(CHANNELS), "passed")

if __name__ == "__main__":
    build()
