"""Mirror the existing N1 Live TV selector into the main addon, never proxy video."""
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse

UPSTREAM = "https://n1-live-tv.onrender.com/saudi-live"
ADDON_ID = "com.mynuvio.buildn1"
CATALOG = "saudi-live"
ITEM = "n1live:tv"
PRIVATE_ADDON_ID = "com.n1.private.live"
PRIVATE_CATALOG = "private-live"
PRIVATE_CATALOGS = (
    "private-live",
    "saudi-arabia-hd",
    "gulf-middle-east",
    "uae-hd",
    "international-news-hd",
    "business-economy",
    "architecture-design-hd",
    "food-cooking",
    "travel-lifestyle",
    "nature-wildlife",
    "science-technology",
    "movies-drama",
    "sports-hd",
    "turkish-tv",
    "french-tv",
    "spanish-tv",
    "kids-languages-hd",
    "international-hd",
    "mbc-hd",
    "aloula-live",
    "world-life-nature-hd",
    "drama-romance-hd",
)
MIN_DIRECT = 39
PRESETS = ("nuvio-collections.json", "nuvio-collections-streaming.json")
LIVE_COVER = "https://titanlll.github.io/my-nuvio-n1/covers/live.png"

def write_live_cover(root):
    """Native 16:9 collection artwork; no external logo stretching."""
    from PIL import Image, ImageDraw, ImageFont
    size = (2560, 1440)
    image = Image.new("RGB", size, "#151719")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 320)
    except OSError:
        font = ImageFont.load_default(size=320)
    bounds = draw.textbbox((0, 0), "LIVE", font=font)
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    dot, gap = 76, 68
    left = (size[0] - dot - gap - width) // 2
    top = (size[1] - height) // 2
    center = size[1] // 2
    draw.ellipse((left, center - dot//2, left + dot, center + dot//2), fill="#F04444")
    draw.text((left + dot + gap - bounds[0], top - bounds[1]), "LIVE", font=font, fill="#F7F7F7")
    target = root / "covers/live.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.resize((1280, 720), Image.Resampling.LANCZOS).save(target, optimize=True)


def read_remote(path):
    with urlopen(Request(UPSTREAM + "/" + path, headers={"User-Agent": "N1-Collection-Build/1.0"}), timeout=20) as response:
        if not response.geturl().startswith(UPSTREAM + "/"):
            raise ValueError("Unexpected live TV redirect")
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Live TV response too large")
        return json.loads(raw)

def validate(catalog, detail, payload):
    metas = catalog.get("metas")
    if not isinstance(metas, list) or len(metas) != 1:
        raise ValueError("Expected one live TV poster")
    meta = metas[0]
    if (meta.get("id"), meta.get("type"), meta.get("name")) != (ITEM, "tv", "TV") or detail.get("meta") != meta:
        raise ValueError("Unexpected TV identity")
    if meta.get("poster") != UPSTREAM + "/logos/tv.png":
        raise ValueError("Unexpected TV artwork")
    streams = payload.get("streams")
    if not isinstance(streams, list):
        raise ValueError("Invalid live TV selector")
    direct = set()
    yt = set()
    for stream in streams:
        if not isinstance(stream, dict) or not stream.get("name") or not stream.get("title") or stream.get("externalUrl") or stream.get("infoHash"):
            raise ValueError("Unexpected TV source")
        url = stream.get("url")
        video = stream.get("ytId")
        if url and not video:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or url in direct:
                raise ValueError("Invalid direct TV URL")
            direct.add(url)
        elif video and not url and video == "tUjC5Z1X96Q" and video not in yt:
            yt.add(video)
        else:
            raise ValueError("Unrecognized TV source")
    if len(direct) < MIN_DIRECT:
        raise ValueError("Live TV baseline incomplete; preserve published main addon")
    return len(direct), len(yt)

def install(root=Path("site"), loader=read_remote):
    routes = [f"catalog/tv/{CATALOG}.json", f"meta/tv/{ITEM}.json", f"stream/tv/{ITEM}.json"]
    documents = [loader(route) for route in routes]
    direct, experimental = validate(*documents)
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest.get("id") != ADDON_ID or any(c["id"] == CATALOG for c in manifest["catalogs"]):
        raise ValueError("Unexpected main addon")
    manifest["types"] = sorted(set(manifest["types"]) | {"tv"})
    for name in ("meta", "stream"):
        manifest["resources"].append({"name": name, "types": ["tv"], "idPrefixes": [ITEM]})
    manifest["catalogs"].append({"type": "tv", "id": CATALOG, "name": "Live TV", "showInHome": False})
    manifest["description"] = manifest["description"].replace("No playback or subtitle streams.", "No subtitle streams.") + " Includes N1 Live TV."
    updated = {}
    for filename in PRESETS:
        collections = json.loads((root / filename).read_text())
        folders = [f for c in collections for f in c["folders"] if f.get("title") in ("TV", "LIVE")]
        if len(folders) != 1:
            raise ValueError("Expected one TV folder per streaming preset")
        folders[0]["title"] = "LIVE"
        folders[0]["coverImageUrl"] = LIVE_COVER
        for field in ("catalogSources", "sources"):
            sources = folders[0][field]
            if not sources or (sources[0].get("type"), sources[0].get("catalogId")) not in (("tv", CATALOG), ("tv", PRIVATE_CATALOG)):
                raise ValueError("Unexpected TV folder source")
            if any(s.get("type") != "tv" or s.get("addonId") != PRIVATE_ADDON_ID or s.get("catalogId") not in PRIVATE_CATALOGS for s in sources[1:]):
                raise ValueError("Unexpected additional TV folder source")
            template = dict(sources[0], addonId=PRIVATE_ADDON_ID)
            folders[0][field] = [dict(template, catalogId=identifier) for identifier in PRIVATE_CATALOGS]
        updated[filename] = collections
    status = json.loads((root / "status.json").read_text())
    status["live_tv"] = {"direct": direct, "experimental": experimental, "source": UPSTREAM,
                         "catalog_id": CATALOG, "collection_only": True}
    for path, data in list(zip(routes, documents)) + list(updated.items()) + [("status.json", status), ("manifest.json", manifest)]:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_live_cover(root)
    print(f"Main addon TV mirror: {direct} direct + {experimental} experimental; one collection-only poster")

if __name__ == "__main__":
    install()
