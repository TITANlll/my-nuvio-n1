"""Personal TV add-on. No broadcaster credentials or media URLs in source."""
import hmac
import json
import os
import re
import struct
import zlib
from private_tv.saudi_hd import CANDIDATES, expand
from private_tv import hd_catalog
from private_tv.live_artwork import poster_png
from private_tv.channel_artwork import compact_logo
from threading import Thread
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote
from urllib.request import Request, urlopen

ADDON_ID = "com.n1.private.live"
ITEM = "n1private:tv"
CATALOG = "private-live"
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
def config(env):
    token = env.get("N1_ACCESS_KEY", "")
    if not TOKEN_RE.fullmatch(token):
        return "", []
    data = json.loads(env.get("N1_CHANNELS_JSON", "[]"))
    if not isinstance(data, list) or len(data) > 200:
        raise ValueError("Invalid channel configuration")
    channels = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ValueError("Invalid channel configuration")
        name, url = entry.get("name"), entry.get("url")
        if not isinstance(name, str) or not 1 <= len(name) <= 100 or not isinstance(url, str) or len(url) > 4096:
            raise ValueError("Invalid channel configuration")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Invalid channel configuration")
        channels.append({"name": name, "title": name, "url": url, "behaviorHints": {"notWebReady": True}})
    return token, channels

PUBLIC_SELECTOR = "https://n1-live-tv.onrender.com/saudi-live/stream/tv/n1live:tv.json"

def read_existing_selector():
    # This is our already-published catalog, not a third-party player scraper.
    request = Request(PUBLIC_SELECTOR, headers={"User-Agent": "N1-TV-P/2.1", "Cache-Control": "no-cache"})
    with urlopen(request, timeout=12) as response:
        if response.geturl() != PUBLIC_SELECTOR:
            raise ValueError("Unexpected selector redirect")
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Existing selector too large")
        return json.loads(raw)

def merge_existing(private_channels, published):
    streams = published.get("streams")
    if not isinstance(streams, list):
        raise ValueError("Invalid existing selector")
    direct = [s for s in streams if isinstance(s, dict) and s.get("url") and not s.get("ytId")]
    if len(direct) < 39 or len({s["url"] for s in direct}) < 39:
        raise ValueError("Incomplete existing selector; preserving previous deployment")
    result = [dict(s) for s in private_channels]
    seen = {s["url"] for s in result}
    for stream in direct:
        url = stream.get("url")
        name = re.sub(r"^\d+\s*\|\s*", "", stream.get("title", "")).strip()
        description = stream.get("description", "")
        if not name or len(name) > 100 or not isinstance(description, str):
            raise ValueError("Invalid existing channel metadata")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Invalid existing direct stream")
        if re.search(r"\b(?:TRT|ATV|Turkey|Turkish|Egypt|Egyptian|Masr)\b|Türkiye", name + " " + description, re.I):
            continue
        if url in seen:
            continue
        seen.add(url)
        result.append({"name": name, "title": name, "url": url,
                       "description": description, "behaviorHints": {"notWebReady": True}})
    return result

SAUDI_TV_HD = "https://shd-gcp-live.edgenextcdn.net/live/bitmovin-saudi-tv/2ad66056b51fd8c1b624854623112e43/index.m3u8"

ALOULA = {
    "sauditv": ("saudia", "السعودية"),
    "sunnahtv": ("sunna", "السنة النبوية"),
    "qurantv": ("quran", "القرآن الكريم"),
    "alekhbariya": ("ikhbariya", "الإخبارية"),
}

def aloula_source(channel):
    slug, title = ALOULA[channel]
    origin = "https://aloula.faulio.com/api/"
    def read(path):
        with urlopen(origin + path, timeout=4) as response:
            return json.loads(response.read(1024 * 1024))
    rows = read("v1/channels")
    for row in rows:
        name = str(row.get("title", "")).replace("أ", "ا").replace("إ", "ا")
        if row.get("url") != slug and title.replace("إ", "ا") not in name:
            continue
        if not row.get("has_live") or not isinstance(row.get("id"), int):
            continue
        url = read(f"v1.1/channels/{row['id']}/player")["streams"]["hls"]
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname == "live.kwikmotion.com":
            return url
    return None

# Business sources: publicly listed live feeds, subject to availability and rights.
# Only clear, reachable HD video with declared audio is admitted.
ECONOMY_CATALOG = "business-economy"
ECONOMY_PREFIX = "n1economy:"
ECONOMY_DIRECT_FIRST = {"cnbcarabia", "alarabiyabusiness", "asharqbloomberg", "cheddarnews"}
ECONOMY_SOURCES = (
    ("CNBC Arabia", "https://cnbc-live.akamaized.net/cnbc/master.m3u8"),
    ("Al Arabiya Business", "https://live.alarabiya.net/alarabiapublish/aswaaq.smil/playlist.m3u8"),
    ("Bloomberg TV+", "https://bloomberg.com/media-manifest/streams/phoenix-us.m3u8"),
    ("Bloomberg US", "https://bloomberg.com/media-manifest/streams/us.m3u8"),
    ("Bloomberg Europe", "https://bloomberg.com/media-manifest/streams/eu.m3u8"),
    ("Bloomberg Asia", "https://bloomberg.com/media-manifest/streams/asia.m3u8"),
    ("Asharq Bloomberg", "https://svs.itworkscdn.net/bloomberarlive/bloomberg.smil/playlist_dvr.m3u8"),
    ("Cheddar News", "https://hls.livecdn.io/cheddar.com/cheddar/playlist.m3u8"),
    ("Yahoo Finance", "https://d1ewctnvcwvvvu.cloudfront.net/playlist.m3u8"),
)
def build_economy(checker=hd_catalog.hd_master):
    from concurrent.futures import ThreadPoolExecutor
    def check(entry):
        name, url = entry
        try:
            if not checker(url):
                return None
        except (OSError, ValueError):
            return None
        identifier = ECONOMY_PREFIX + hd_catalog.key(name)
        return identifier, ({"id": identifier, "type": "tv", "name": name,
                             "genres": ["Business & Economy"], "posterShape": "landscape"}, url)
    with ThreadPoolExecutor(max_workers=7) as pool:
        return dict(row for row in pool.map(check, ECONOMY_SOURCES) if row)

# Discover all publicly available live channels from Aloula's channel directory.
ALOULA_CATALOG = "aloula-live"
ALOULA_PREFIX = "n1aloula:"
ALOULA_API = "https://aloula.faulio.com/api/"
def aloula_read(path):
    with urlopen(ALOULA_API + path, timeout=6) as response:
        if response.geturl() != ALOULA_API + path:
            raise ValueError("Unexpected API redirect")
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("API response too large")
        return json.loads(raw)

def aloula_player(channel_id, reader=aloula_read):
    if type(channel_id) is not int or channel_id <= 0:
        return None
    response = reader(f"v1.1/channels/{channel_id}/player")
    url = response.get("streams", {}).get("hls")
    if not isinstance(url, str):
        return None
    p = urlsplit(url)
    if p.scheme != "https" or p.hostname != "live.kwikmotion.com" or p.username or p.password or p.fragment or p.port not in (None, 443):
        return None
    return url

def build_aloula(reader=aloula_read, checker=hd_catalog.hd_master):
    from concurrent.futures import ThreadPoolExecutor
    rows = reader("v1/channels")
    if not isinstance(rows, list):
        raise ValueError("Invalid Aloula channel list")
    def check(row):
        if not isinstance(row, dict) or row.get("has_live") is not True:
            return None
        channel_id = row.get("id")
        title = row.get("title")
        if type(channel_id) is not int or channel_id <= 0 or not isinstance(title, str) or not title.strip():
            return None
        identifier = ALOULA_PREFIX + str(channel_id)
        try:
            source = aloula_player(channel_id, reader)
            passed = bool(source and checker(source))
            print("Aloula channel:", title[:100], "HD reachable" if passed else "HD not verified", flush=True)
            if not passed:
                return None
            return identifier, ({"id": identifier, "type": "tv", "name": title[:100], "genres": ["Aloula"], "posterShape": "landscape"}, channel_id)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            print("Aloula channel:", title[:100], "unavailable", flush=True)
            return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(item for item in pool.map(check, rows[:100]) if item)

# UAE broadcaster feeds listed in the public IPTV directory.
# No geo-restricted or subscription feeds; admission requires clear HD and audio.
UAE_CATALOG = "uae-hd"
UAE_PREFIX = "n1uaehd:"
UAE_SOURCES = (
    ("Sharjah TV", "https://live.kwikmotion.com/smc1live/smc1tv.smil/playlist.m3u8"),
    ("Sharjah 2", "https://svs.itworkscdn.net/smc2live/smc2tv.smil/playlist.m3u8"),
    ("Al Wousta TV", "https://svs.itworkscdn.net/alwoustalive/alwoustatv.smil/playlist.m3u8"),
    ("Al Sharqiya from Kalba", "https://svs.itworkscdn.net/kablatvlive/kabtv1.smil/playlist.m3u8"),
    ("Ajman TV", "https://cdn1.logichost.in/ajmantv/live/playlist.m3u8"),
    ("Fujairah TV", "https://live.kwikmotion.com/fujairahlive/fujairah.smil/playlist.m3u8"),
    ("Sky News Arabia", "https://live-stream.skynewsarabia.com/c-horizontal-channel/horizontal-stream/index.m3u8"),
    ("Sky News Arabia", "https://stream.skynewsarabia.com/ott/ott.m3u8"),
    ("Al Arabiya", "https://live.alarabiya.net/alarabiapublish/alarabiya.smil/playlist.m3u8"),
    ("Al Arabiya Programs", "https://live.alarabiya.net/alarabiapublish/aaprograms.smil/playlist.m3u8"),
    ("Al Arabiya Business", "https://live.alarabiya.net/alarabiapublish/aswaaq.smil/playlist.m3u8"),
    ("CNBC Arabia", "https://cnbc-live.akamaized.net/cnbc/master.m3u8"),
)
def build_uae(checker=hd_catalog.hd_master):
    from concurrent.futures import ThreadPoolExecutor
    sources = {}
    for name, url in UAE_SOURCES:
        sources.setdefault(name, []).append(url)
    def check(entry):
        name, urls = entry
        for url in urls:
            try:
                if checker(url):
                    identifier = UAE_PREFIX + hd_catalog.key(name)
                    return identifier, ({"id": identifier, "type": "tv", "name": name,
                                         "genres": ["UAE"], "posterShape": "landscape"}, url)
            except (OSError, ValueError):
                continue
        return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(row for row in pool.map(check, sources.items()) if row)

# International free live channels; only verified clear HD feeds enter the lineup.
INTERNATIONAL_CATALOG = "international-hd"
INTERNATIONAL_PREFIX = "n1international:"
NEWS_CATALOG = "international-news-hd"
DRAMA_CATALOG = "drama-romance-hd"
WORLD_LIFE_CATALOG = "world-life-nature-hd"
DESIGN_CATALOG = "architecture-design-hd"
DESIGN_NAMES = {"The Design Network", "Homeful", "Tastemade Home", "Home.Made.Nation", "This Old House Makers", "TV5MONDE Style", "Architectural Digest", "NBC LX Home", "BBC Home & Garden", "LUXE.TV"}
# Public FAST distribution candidates; the existing clear HD/audio/segment check
# gates admission. No proxy, region override or credentials are used.
DESIGN_SOURCES = (
    # Publicly listed FAST distribution alternatives, gated by normal direct access.
    ("The Design Network", "https://thedesignnetwork-pluto.amagi.tv/playlist.m3u8"),
    ("Homeful", "https://homeful-roku.amagi.tv/playlist.m3u8"),
    ("Homeful", "https://bam-homeful-usa-lg-us.amagi.tv/playlist.m3u8"),
    ("Tastemade Home", "https://amg00047-tastemade-amg00047c2-cineverse-us-1357.playouts.now.amagi.tv/playlist/amg00047-tastemadefast-tastemadehome-cineverseus/playlist.m3u8"),
    ("TV5MONDE Style", "https://ott.tv5monde.com/Content/HLS/Live/channel(style1)/index.m3u8"),
    ("LUXE.TV", "https://alchimie-luxe-1-fr.samsung.wurl.com/manifest/playlist.m3u8"),
    ("Architectural Digest", "https://dai2.xumo.com/amagi_hls_data_xumo1212A-redboxarchitecturaldigest/CDN/playlist.m3u8"),
    ("NBC LX Home", "https://nbculocallive.akamaized.net/hls/live/2037096/lx/use1.m3u8"),
    ("BBC Home & Garden", "https://dbrb49pjoymg4.cloudfront.net/10001/99951178/hls/playlist.m3u8"),
)
WORLD_LIFE_NAMES = {"Home.Made.Nation", "Homeful", "Tastemade Home", "Tastemade Travel", "The Design Network", "The Martha Stewart Channel", "This Old House Makers", "JOURNY TV", "PBS Travel", "Xplore", "K Food by CJ ENM", "Localish", "Maldives TV", "Travelxp France", "Nature Time France", "Earth Touch", "WildEarth", "Outside TV", "Yichang Travel & Life", "NHK World Japan", "CGTN Documentary", "France 3", "Canal Sur Andalucia", "TV5MONDE Chefs", "TV5MONDE Style"}
DRAMA_NAMES = {"ATV", "Kanal D", "Show Turk", "TF1 Series Films"}
NEWS_NAMES = {"BFMTV", "Canal 24 Horas", "CBS News 24/7", "France 24 English", "France 24 Arabic", "DW English", "DW Arabic", "Al Jazeera English", "NBC News NOW", "NHK World Japan", "Medi 1 Arabic"}
INTERNATIONAL_SOURCES = (
    ("Home.Made.Nation", "https://d1kgo9l74vimu0.cloudfront.net/v1/aenetworks_ae_1/samsungheadend_us/latest/main/hls/playlist.m3u8"),
    ("Homeful", "https://dn8a6xbnfncub.cloudfront.net/Homeful_US.m3u8"),
    ("Tastemade Home", "https://d3ca4qxsdzlrju.cloudfront.net/Tastemade_Home.m3u8"),
    ("Tastemade Travel", "https://d6ef3usc6d9cl.cloudfront.net/Tastemade_Travel.m3u8"),
    ("The Design Network", "https://d4483wsd7yl91.cloudfront.net/The_Design_Network.m3u8"),
    ("The Martha Stewart Channel", "https://d1ob22c3xga9bf.cloudfront.net/Martha_Stewart_.m3u8"),
    ("This Old House Makers", "https://d1v8bveimipl8w.cloudfront.net/This_Old_House_Makers.m3u8"),
    ("JOURNY TV", "https://d3s3a5c7f101eb.cloudfront.net/playlist.m3u8"),
    ("PBS Travel", "https://d3hqevbyoxtkoi.cloudfront.net/PBS_Travel.m3u8"),
    ("Xplore", "https://depdwjha9qyli.cloudfront.net/Xplore.m3u8"),
    ("K Food by CJ ENM", "https://dmxcualdgbo80.cloudfront.net/b2c874a8_68b3_49cb_9435_0264a4d32e4a/hls/playlist.m3u8"),
    ("Localish", "https://dnmfq3sh1jipj.cloudfront.net/DisneyLocalish.m3u8"),
    ("Maldives TV", "https://lana.psm.mv/live/mtv.m3u8"),
    ("Travelxp France", "https://travelxp-travelxp-4-fr.rakuten.wurl.tv/playlist.m3u8"),
    ("Nature Time France", "https://bamusa-naturetime-emea-fra-rakuten.amagi.tv/playlist.m3u8"),
    ("Earth Touch", "https://amg01823-earthtouch-amg01823c1-samsung-gb-862.playouts.now.amagi.tv/playlist/amg01823-earthtouch-earthtouch-samsunggb/playlist.m3u8"),
    ("WildEarth", "https://dqga3jatxofgx.cloudfront.net/WildEarth.m3u8"),
    ("Outside TV", "https://desdobebr2wri.cloudfront.net/Outside.m3u8"),
    ("Yichang Travel & Life", "https://liveplay.ycrmt.cn/sxgd/lysh.m3u8"),
    ("France 3", "https://r.eu.cdn-redge.media/livehls/oeu/mt/live/france_3/live.livx/playlist.m3u8"),
    ("Canal Sur Andalucia", "https://dfk2a268yviz9.cloudfront.net/v1/master/3722c60a815c199d9c0ef36c5b73da68a62b09d1/cc-ddiii1m6jt6of/CanalSurAndaluciaES.m3u8"),
    ("BFMTV", "https://n-5-2.eu.cdn-redge.media/livehls/oeu/mt/live/bfm_tv/live.livx/playlist.m3u8"),
    ("Canal 24 Horas", "https://rtvelivestream.rtve.es/rtvesec/24h/24h_main_dvr.m3u8"),
    ("Canal 24 Horas", "https://ztnr.rtve.es/ztnr/1694255.m3u8"),
    ("CBS News 24/7", "https://cbsn-us.cbsnstream.cbsnews.com/out/v1/55a8648e8f134e82a470f83d562deeca/master.m3u8"),
    ("CBS News 24/7", "https://cbsn-us-vtt.cbsnstream.cbsnews.com/out/v1/ef868690d34144509eda696884bf1619/master.m3u8"),
    ("France 24 English", "https://live.france24.com/hls/live/2037218-b/F24_EN_HI_HLS/master_5000.m3u8"),
    ("France 24 English", "https://live.france24.com/hls/live/2037218/F24_EN_HI_HLS/master_5000.m3u8"),
    ("France 24 Arabic", "https://live.france24.com/hls/live/2037222-b/F24_AR_HI_HLS/master_5000.m3u8"),
    ("France 24 Arabic", "https://live.france24.com/hls/live/2037222/F24_AR_HI_HLS/master_5000.m3u8"),
    ("DW English", "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/master.m3u8"),
    ("DW Arabic", "https://dwamdstream103.akamaized.net/hls/live/2015526/dwstream103/master.m3u8"),
    ("Al Jazeera English", "https://live-hls-apps-aje-fa.getaj.net/AJE/index.m3u8"),
    ("Al Jazeera English", "https://live-hls-apps-aje-v3-fa.getaj.net/AJE/index.m3u8"),
    ("Bloomberg TV+", "https://bloomberg.com/media-manifest/streams/phoenix-us.m3u8"),
    ("Bloomberg Originals", "https://bloomberg.com/media-manifest/streams/qt.m3u8"),
    ("CGTN Documentary", "https://hlspackager.akamaized.net/live/DB/CGTN_DOCUMENTARY/HLS/CGTN_DOCUMENTARY.m3u8"),
    ("TV5MONDE Chefs", "https://tvf-tv5ch.otteravision.com/tvf/tv5ch/tv5ch.m3u8"),
    ("TV5MONDE Style", "https://ott.tv5monde.com/Content/HLS/Live/channel(style1)/variant.m3u8"),
    ("ATV", "https://rnttwmjcin.turknet.ercdn.net/lcpmvefbyo/atv/atv.m3u8"),
    ("ATV", "https://trkvz-live.daioncdn.net/atv/atv.m3u8"),
    ("ATV", "https://rnttwmjcin.turknet.ercdn.net/lcpmvefbyo/atv/atv_1080p.m3u8"),
    ("Kanal D", "https://demiroren.daioncdn.net/kanald/kanald.m3u8?app=kanald_web&ce=3"),
    ("Show Turk", "https://rmtftbjlne.turknet.ercdn.net/bpeytmnqyp/showturk/showturk.m3u8"),
    ("TF1 Series Films", "https://r.eu.cdn-redge.media/livehls/oeu/mt/live/tf1_series_films/live.livx/playlist.m3u8"),
    ("MTV Lebanon", "https://r.eu.cdn-redge.media/livehls/oeu/mt/live/mtv_lebanon/live.livx/playlist.m3u8"),
    ("Medi 1 Arabic", "https://cdn.live.easybroadcast.io/abr_corp/83_medi1tv-arabic_g90v4ec/playlist.m3u8"),
    ("NBC News NOW", "https://d1bl6tskrpq9ze.cloudfront.net/hls/master.m3u8?ads.xumo_channelId=99984003"),
    ("NHK World Japan", "https://masterpl.hls.nhkworld.jp/hls/w/live/smarttv.m3u8"),
    ("NHK World Japan", "https://media-osa.hls.nhkworld.jp/hls/w/live/master.m3u8"),
)
SPORTS_CATALOG = "sports-hd"
SPORTS_PREFIX = "n1sports:"
SPORTS_SOURCES = (
    ("Al Kass 1", "https://liveeu-gcp.alkassdigital.net/alkass1-p/main.m3u8"),
    ("Al Kass 2", "https://liveeu-gcp.alkassdigital.net/alkass2-p/main.m3u8"),
    ("Al Kass 3", "https://liveeu-gcp.alkassdigital.net/alkass3-p/main.m3u8"),
    ("Al Kass 4", "https://liveeu-gcp.alkassdigital.net/alkass4-p/main.m3u8"),
)
def build_international(checker=hd_catalog.hd_master, lineup=INTERNATIONAL_SOURCES + DESIGN_SOURCES,
                        prefix=INTERNATIONAL_PREFIX, genre="International"):
    from concurrent.futures import ThreadPoolExecutor
    sources = {}
    for name, url in lineup:
        sources.setdefault(name, []).append(url)
    def check(entry):
        name, urls = entry
        for url in urls:
            try:
                if checker(url):
                    identifier = prefix + hd_catalog.key(name)
                    return identifier, ({"id": identifier, "type": "tv", "name": name,
                                         "genres": [genre], "posterShape": "landscape"}, url)
            except (OSError, ValueError):
                continue
        return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(row for row in pool.map(check, sources.items()) if row)

KIDS_CATALOG = "kids-languages-hd"
KIDS_PREFIX = "n1kids:"
KIDS_SOURCES = (
    ("Gulli (French)", "https://n-5-2.eu.cdn-redge.media/livehls/oeu/mt/live/gulli/live.livx/playlist.m3u8"),
    ("Clan (Spanish)", "https://lge-lgla2.otteravision.com/lge/lgcla/lgcla.m3u8"),
)
def build_kids(checker=hd_catalog.hd_master):
    return build_international(checker, KIDS_SOURCES, KIDS_PREFIX, "Kids — Languages")

def build_sports(checker=hd_catalog.hd_master):
    return build_international(checker, SPORTS_SOURCES, SPORTS_PREFIX, "Sports")

# MBC is a view of the existing verified Saudi HD entries, with stable IDs.
MBC_CATALOG = "mbc-hd"

# Presentation only: keep every stream object and playback URL intact.
SELECTOR_GROUPS = (
    ("sauditv", "sbc", "qurantv", "sunnahtv", "alekhbariya", "thikrayat", "saudinow", "althaqafiya", "iqraa"),
    ("mbc1", "mbc2", "mbc3", "mbc4", "mbc5", "mbcaction", "mbcmax", "mbcdrama", "mbcplusdrama", "mbcbollywood", "mbcmasr", "mbcmasr2", "mbcmasrdrama", "mbciraq", "mbcpersia", "wanasah"),
    ("rotanakhalijia", "rotanacinemaksa", "rotanadrama", "rotanacomedy", "rotanaclassic", "rotanacinemaegypt", "rotanaaflamplus", "rotanaplus", "rotanamusic", "rotanaclip", "rotanakids", "lbc", "alresalah"),
    ("alarabiya", "alhadath", "asharqnews", "aljazeera", "aljazeeraarabic", "aljazeeramubasher", "alaraby", "skynewsarabia", "alarabiyaenglish", "medi1arabic", "france24arabic", "dwarabic", "cgtnarabic", "aljazeeraenglish", "dwenglish", "france24english", "bbcnews", "cnn", "skynews", "nbcnewsnow", "cbsnews247", "bfmtv", "canal24horas", "nhkworldjapan"),
    ("asharqbloomberg", "alarabiyabusiness", "cnbcarabia", "bloombergtvplus", "bloombergoriginals", "cheddarnews", "yahoofinance", "cnbc"),
    ("asharqdiscovery", "asharqdocumentary", "cgtndocumentary", "tv5mondechefs", "tv5mondestyle", "france3", "canalsurandalucia", "travelxpfrance", "naturetimefrance", "earthtouch", "wildearth", "outsidetv", "yichangtravellife", "journytv", "pbstravel", "xplore", "kfoodbycjenm", "localish", "maldivestv", "homemadenation", "homeful", "tastemadehome", "tastemadetravel", "thedesignnetwork", "themarthastewartchannel", "thisoldhousemakers", "architecturaldigest", "nbclxhome", "bbchomegarden"),
    ("dubaitv", "samadubai", "dubaione", "dubaizaman", "abudhabitv", "abudhabi", "aloula", "emarat", "sharjahtv", "sharjah2", "alwoustatv", "alsharqiyafromkalba", "ajmantv", "fujairahtv"),
    ("kuwaittv1", "kuwaittv2", "kuwaitalarabi", "kuwaitethraa", "bahraintv", "bahraininternational", "bahrainquran", "qatartv", "qatartv1", "qatartv2", "alrayyan", "omantv", "omanculture"),
    ("roya", "jordantv", "ammantv", "jordandrama", "jordancomedy", "jordanarchive", "jordankitchen", "jordantourism", "jordansongs", "iraqia", "mtvlebanon"),
    ("ksasports1", "ksasports2", "ksasports3", "thmanyah1", "thmanyah2", "thmanyah3", "sscnews", "24sports", "alkass1", "alkass2", "alkass3", "alkass4", "dubaisports1", "dubaisports2", "dubairacing1", "dubairacing2", "bahrainsports1"),
    ("atv", "kanald", "showturk", "tf1seriesfilms"),
    ("gullifrench", "clanspanish"),
)
SELECTOR_RANK = {name: (group, order) for group, names in enumerate(SELECTOR_GROUPS) for order, name in enumerate(names)}
def selector_order(streams):
    def rank(stream):
        name = stream["name"]
        key = hd_catalog.key(name)
        # Keep backup sources directly beside their primary channel.
        if key.startswith("sauditvglobecast"):
            return (0, 0, 1)
        if key == "qurantv" and "(HD)" in name:
            return (0, 2, 0)
        if key == "qurantv":
            return (0, 2, 1)
        if key in SELECTOR_RANK:
            return (*SELECTOR_RANK[key], 0)
        if key.startswith(("mbc", "rotana")):
            return (1 if key.startswith("mbc") else 2, 999, 0)
        if key.startswith(("bloomberg", "cnbc")):
            return (4, 999, 0)
        if key.startswith(("dubai", "abudhabi", "sharjah", "ajman")) and not any(word in key for word in ("sport", "racing")):
            return (6, 999, 0)
        if key.startswith(("kuwait", "bahrain", "qatar", "oman", "alrayyan")) and "sport" not in key:
            return (7, 999, 0)
        if key.startswith(("jordan", "roya", "iraq")):
            return (8, 999, 0)
        if any(word in key for word in ("sport", "racing", "alkass", "thmanyah")):
            return (9, 999, 0)
        return (len(SELECTOR_GROUPS), 0, 0)
    return sorted(streams, key=rank)

# Additional browse views reuse existing verified IDs and the current selector.
# No playback source is changed; existing direct entries keep their original status.
CHANNEL_PREFIX = "n1channel:"
TOPIC_VIEWS = (
    ("gulf-middle-east", "Gulf & Middle East", set(SELECTOR_GROUPS[6] + SELECTOR_GROUPS[7] + SELECTOR_GROUPS[8])),
    ("food-cooking", "Food & Cooking", {"tv5mondechefs", "kfoodbycjenm", "themarthastewartchannel", "jordankitchen"}),
    ("travel-lifestyle", "Travel & Lifestyle", {"tastemadetravel", "journytv", "pbstravel", "xplore", "localish", "maldivestv", "travelxpfrance", "yichangtravellife", "jordantourism", "tv5mondestyle"}),
    ("nature-wildlife", "Nature & Wildlife", {"naturetimefrance", "earthtouch", "wildearth", "outsidetv"}),
    ("science-technology", "Science, Technology & Documentaries", {"asharqdiscovery", "asharqdocumentary", "cgtndocumentary", "nhkworldjapan"}),
    ("movies-drama", "Movies & Drama", {"mbc2", "mbc4", "mbcaction", "mbcmax", "mbcdrama", "mbcplusdrama", "mbcbollywood", "mbcmasrdrama", "rotanacinemaksa", "rotanacinemaegypt", "rotanadrama", "rotanaclassic", "rotanacomedy", "rotanaaflamplus", "jordandrama", "atv", "kanald", "showturk", "tf1seriesfilms"}),
    ("turkish-tv", "Turkish TV", {"atv", "kanald", "showturk"}),
    ("french-tv", "French-language TV", {"france3", "bfmtv", "tf1seriesfilms", "tv5mondechefs", "tv5mondestyle", "travelxpfrance", "naturetimefrance", "gullifrench"}),
    ("spanish-tv", "Spanish-language TV", {"canal24horas", "canalsurandalucia", "clanspanish"}),
)
TOPIC_KEYS = {identifier: keys for identifier, _, keys in TOPIC_VIEWS}

def topic_entries(hd, streams, keys):
    entries = {}
    for identifier, (meta, _) in hd.items():
        slug = hd_catalog.key(meta["name"])
        if slug in keys:
            entries.setdefault(slug, meta)
    for stream in streams:
        slug = hd_catalog.key(stream["name"])
        if slug in keys and slug not in entries:
            entries[slug] = {"id": CHANNEL_PREFIX + slug, "type": "tv",
                             "name": stream["name"], "posterShape": "landscape"}
    return sorted(entries.values(), key=lambda m: m["name"].casefold())

# Opt-in quick switch items share a channel list, rather than changing normal
# channel playback or presenting unrelated channels as normal source fallbacks.
SWITCH_PREFIX = ITEM + ":switch:"
SWITCH_VIEWS = (
    (hd_catalog.CATALOG, "Saudi Arabia"),
    (MBC_CATALOG, "MBC"),
    ("gulf-middle-east", "Gulf & Middle East"),
    (NEWS_CATALOG, "News"),
    (ECONOMY_CATALOG, "Business"),
    (DESIGN_CATALOG, "Design"),
    ("food-cooking", "Food"),
    ("travel-lifestyle", "Travel"),
    ("nature-wildlife", "Nature"),
    ("science-technology", "Science"),
    ("movies-drama", "Movies & Drama"),
    (SPORTS_CATALOG, "Sports"),
    ("turkish-tv", "Turkish"),
    ("french-tv", "French"),
    ("spanish-tv", "Spanish"),
    (KIDS_CATALOG, "Kids"),
    (INTERNATIONAL_CATALOG, "International"),
    (UAE_CATALOG, "UAE"),
    (ALOULA_CATALOG, "Aloula"),
)
SWITCH_LABELS = dict(SWITCH_VIEWS)

def switch_members(view, token, channels, hd, base):
    status, data = _route(f"/{token}/catalog/tv/{view}.json", token, channels, hd, base)
    if status != 200:
        return set()
    return {hd_catalog.key(m["name"]) for m in data.get("metas", [])}

def switch_meta(view, base):
    return {"id": SWITCH_PREFIX + view, "type": "tv",
            "name": "Quick Switch • " + SWITCH_LABELS[view],
            "description": "Start in this category; all other channels remain available in Sources. Choose streams manually.",
            "posterShape": "landscape",
            "poster": base.rstrip("/") + "/artwork/live-tv-v1.png"}

def switch_streams(view, token, channels, hd, base):
    _, data = _route(f"/{token}/stream/tv/{ITEM}.json", token, channels, hd, base)
    rows = list(data["streams"])
    # Include individually verified channels not already represented in the selector.
    seen = {hd_catalog.key(s["name"]) for s in rows}
    for identifier, (meta, _) in hd.items():
        slug = hd_catalog.key(meta["name"])
        if slug in seen:
            continue
        status, data = _route(f"/{token}/stream/tv/{identifier}.json", token, channels, hd, base)
        if status == 200 and data.get("streams"):
            rows.append(data["streams"][0])
            seen.add(slug)
    membership = {key: switch_members(key, token, channels, hd, base) for key, _ in SWITCH_VIEWS}
    selected = membership[view]
    if not selected:
        return []
    result, urls = [], set()
    for row in selector_order(rows):
        if not row.get("url") or row["url"] in urls:
            continue
        urls.add(row["url"])
        slug = hd_catalog.key(row["name"])
        category = SWITCH_LABELS[view] if slug in selected else next(
            (label for key, label in SWITCH_VIEWS if slug in membership[key]), "Other TV")
        result.append((slug not in selected, dict(row, title=category + " | " + row["name"])))
    return [row for _, row in sorted(result, key=lambda entry: entry[0])]

CHANNEL_LOGOS = {hd_catalog.key(row["name"]): row["logo"] for row in hd_catalog.LINEUP if row.get("logo")}
COMPACT_ARTWORK = "/artwork/channel-v1/"

def compact_meta(meta, base):
    slug = hd_catalog.key(meta.get("name", ""))
    if not base or slug not in CHANNEL_LOGOS:
        return meta
    url = base.rstrip("/") + COMPACT_ARTWORK + slug + ".png"
    return dict(meta, poster=url, logo=url, posterShape="landscape")

def route(path, token, channels, hd=None, base=""):
    if path.startswith(COMPACT_ARTWORK) and path.endswith(".png"):
        slug = path[len(COMPACT_ARTWORK):-4]
        source = CHANNEL_LOGOS.get(slug)
        if not source:
            return 404, {"error": "Not found"}
        try:
            return 200, compact_logo(source)
        except (OSError, ValueError, TypeError, OverflowError, zlib.error, struct.error):
            return 302, {"location": source}
    status, payload = _route(path, token, channels, hd, base)
    if status == 200 and isinstance(payload, dict):
        if "metas" in payload:
            payload = dict(payload, metas=[compact_meta(m, base) for m in payload["metas"]])
        elif "meta" in payload:
            payload = dict(payload, meta=compact_meta(payload["meta"], base))
    return status, payload

def _route(path, token, channels, hd=None, base=""):
    hd = hd or {}
    if path == "/health":
        return 200, {"ok": True}
    if path == "/artwork/live-tv-v1.png":
        return 200, poster_png()
    parts = path.split("/", 2)
    if len(parts) != 3 or not token or not hmac.compare_digest(parts[1].encode(), token.encode()):
        return 404, {"error": "Not found"}
    endpoint = unquote(parts[2])
    if endpoint.startswith("aloula/") and endpoint.endswith(".m3u8"):
        channel = endpoint[len("aloula/"):-len(".m3u8")]
        if channel in ALOULA:
            fallback = next((s["url"] for s in channels if hd_catalog.key(s["name"]) == channel), None)
            try:
                source = aloula_source(channel)
                if source:
                    playlist = hd_catalog.hd_master(source)
                    if playlist:
                        return 200, playlist
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if channel == "qurantv":
                verified = hd.get(hd_catalog.PREFIX + "qurantv")
                if verified:
                    return 302, {"location": verified[1]}
            if fallback:
                return 302, {"location": fallback}
    meta = {"id": ITEM, "type": "tv", "name": "TV-P", "posterShape": "landscape",
            "poster": base.rstrip("/") + "/artwork/live-tv-v1.png"}
    if endpoint == "manifest.json":
        return 200, {"id": ADDON_ID, "version": "2.4.26", "name": "TV-P", "description": "Personal authorized TV feeds", "types": ["tv"], "resources": ["catalog", {"name": "meta", "types": ["tv"], "idPrefixes": [ITEM, hd_catalog.PREFIX, ECONOMY_PREFIX, ALOULA_PREFIX, UAE_PREFIX, INTERNATIONAL_PREFIX, SPORTS_PREFIX, KIDS_PREFIX, CHANNEL_PREFIX]}, {"name": "stream", "types": ["tv"], "idPrefixes": [ITEM, hd_catalog.PREFIX, ECONOMY_PREFIX, ALOULA_PREFIX, UAE_PREFIX, INTERNATIONAL_PREFIX, SPORTS_PREFIX, KIDS_PREFIX, CHANNEL_PREFIX]}], "catalogs": [{"type": "tv", "id": CATALOG, "name": "TV-P", "showInHome": False}, {"type": "tv", "id": hd_catalog.CATALOG, "name": "🇸🇦 Saudi Arabia — HD", "showInHome": False}, {"type": "tv", "id": ECONOMY_CATALOG, "name": "Business & Economy", "showInHome": False}, {"type": "tv", "id": ALOULA_CATALOG, "name": "Aloula — Live", "showInHome": False}, {"type": "tv", "id": UAE_CATALOG, "name": "🇦🇪 UAE — HD", "showInHome": False}, {"type": "tv", "id": MBC_CATALOG, "name": "MBC — HD", "showInHome": False}, {"type": "tv", "id": INTERNATIONAL_CATALOG, "name": "International — HD", "showInHome": False}, {"type": "tv", "id": SPORTS_CATALOG, "name": "Sports — HD", "showInHome": False}, {"type": "tv", "id": NEWS_CATALOG, "name": "International News — HD", "showInHome": False}, {"type": "tv", "id": WORLD_LIFE_CATALOG, "name": "World Life & Nature — HD", "showInHome": False}, {"type": "tv", "id": DESIGN_CATALOG, "name": "Architecture & Design — HD", "showInHome": False}, {"type": "tv", "id": DRAMA_CATALOG, "name": "Drama & Romance — HD", "showInHome": False}, {"type": "tv", "id": KIDS_CATALOG, "name": "Kids — French & Spanish", "showInHome": False}, *[{"type": "tv", "id": identifier, "name": title, "showInHome": False} for identifier, title, _ in TOPIC_VIEWS]]}
    if endpoint.startswith("catalog/tv/") and endpoint.endswith(".json"):
        identifier = endpoint[len("catalog/tv/"):-len(".json")]
        if identifier in TOPIC_KEYS:
            streams = route(f"/{token}/stream/tv/{ITEM}.json", token, channels, hd, base)[1]["streams"]
            return 200, {"metas": topic_entries(hd, streams, TOPIC_KEYS[identifier])}
    for prefix in ("meta/tv/", "stream/tv/"):
        if endpoint.startswith(prefix + CHANNEL_PREFIX) and endpoint.endswith(".json"):
            slug = endpoint[len(prefix + CHANNEL_PREFIX):-len(".json")]
            if not any(slug in keys for keys in TOPIC_KEYS.values()):
                return 404, {"error": "Not found"}
            streams = route(f"/{token}/stream/tv/{ITEM}.json", token, channels, hd, base)[1]["streams"]
            matches = [s for s in streams if hd_catalog.key(s["name"]) == slug]
            if not matches:
                return 404, {"error": "Not found"}
            if prefix == "stream/tv/":
                return 200, {"streams": matches}
            return 200, {"meta": {"id": CHANNEL_PREFIX + slug, "type": "tv",
                                  "name": matches[0]["name"], "posterShape": "landscape"}}
    if endpoint == "catalog/tv/" + hd_catalog.CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(hd_catalog.PREFIX)]}
    if endpoint == "catalog/tv/" + MBC_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items()
                               if identifier.startswith(hd_catalog.PREFIX)
                               and "MBC Group" in meta.get("genres", [])]}
    if endpoint == "catalog/tv/" + ECONOMY_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(ECONOMY_PREFIX)]}
    if endpoint == "catalog/tv/" + ALOULA_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(ALOULA_PREFIX)]}
    if endpoint == "catalog/tv/" + UAE_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(UAE_PREFIX)]}
    if endpoint == "catalog/tv/" + INTERNATIONAL_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(INTERNATIONAL_PREFIX)]}
    if endpoint == "catalog/tv/" + WORLD_LIFE_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items()
                               if identifier.startswith(INTERNATIONAL_PREFIX) and meta["name"] in WORLD_LIFE_NAMES]}
    if endpoint == "catalog/tv/" + DESIGN_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items()
                               if identifier.startswith(INTERNATIONAL_PREFIX) and meta["name"] in DESIGN_NAMES]}
    if endpoint == "catalog/tv/" + DRAMA_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items()
                               if identifier.startswith(INTERNATIONAL_PREFIX) and meta["name"] in DRAMA_NAMES]}
    if endpoint == "catalog/tv/" + NEWS_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items()
                               if identifier.startswith(INTERNATIONAL_PREFIX) and meta["name"] in NEWS_NAMES]}
    if endpoint == "catalog/tv/" + KIDS_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(KIDS_PREFIX)]}
    if endpoint == "catalog/tv/" + SPORTS_CATALOG + ".json":
        return 200, {"metas": [meta for identifier, (meta, _) in hd.items() if identifier.startswith(SPORTS_PREFIX)]}
    for prefix, suffix in (("meta/tv/", ".json"), ("stream/tv/", ".json"), ("hd/", ".m3u8")):
        if endpoint.startswith(prefix) and endpoint.endswith(suffix):
            identifier = endpoint[len(prefix):-len(suffix)]
            if identifier in hd:
                meta, source = hd[identifier]
                if prefix == "meta/tv/":
                    return 200, {"meta": meta}
                if identifier.startswith(ALOULA_PREFIX):
                    if prefix == "stream/tv/":
                        return 200, {"streams": [{"name": meta["name"], "title": "Aloula HD", "url": f"{base}/{token}/hd/{identifier}.m3u8"}]}
                    try:
                        current = aloula_player(source)
                        if current and hd_catalog.hd_master(current):
                            # Hand off the original broadcaster URL; no video proxy or access-control workaround.
                            return 302, {"location": current}
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        pass
                    return 503, {"error": "Aloula HD source unavailable"}
                if prefix == "hd/":
                    try:
                        playlist = hd_catalog.hd_master(source)
                    except (OSError, ValueError):
                        playlist = None
                    return (200, playlist) if playlist else (503, {"error": "HD source unavailable"})
                if identifier.startswith((INTERNATIONAL_PREFIX, SPORTS_PREFIX, KIDS_PREFIX)):
                    return 200, {"streams": [{"name": meta["name"], "title": "Original broadcaster • Auto",
                                              "url": source, "behaviorHints": {"notWebReady": True}}]}
                if identifier.startswith(ECONOMY_PREFIX) and hd_catalog.key(meta["name"]) in ECONOMY_DIRECT_FIRST:
                    return 200, {"streams": [
                        {"name": meta["name"], "title": "Original broadcaster • Auto", "url": source,
                         "behaviorHints": {"notWebReady": True}},
                        {"name": meta["name"], "title": "HD filtered • Backup", "url": f"{base}/{token}/hd/{identifier}.m3u8",
                         "behaviorHints": {"notWebReady": True}},
                    ]}
                if hd_catalog.key(meta["name"]) in ALOULA:
                    channel = hd_catalog.key(meta["name"])
                    return 200, {"streams": [
                        {"name": meta["name"], "title": "Aloula", "url": f"{base}/{token}/aloula/{channel}.m3u8"},
                        {"name": meta["name"], "title": "Auto HD", "url": f"{base}/{token}/hd/{identifier}.m3u8"},
                    ]}
                return 200, {"streams": [{"name": meta["name"], "title": "Auto HD",
                                         "url": f"{base}/{token}/hd/{identifier}.m3u8"}]}
    if endpoint == "catalog/tv/" + CATALOG + ".json":
        cards = [switch_meta(view, base) for view, _ in SWITCH_VIEWS
                 if switch_members(view, token, channels, hd, base)]
        return 200, {"metas": [meta, *cards]}
    for resource in ("meta/tv/", "stream/tv/"):
        if endpoint.startswith(resource + SWITCH_PREFIX) and endpoint.endswith(".json"):
            view = endpoint[len(resource + SWITCH_PREFIX):-len(".json")]
            if view not in SWITCH_LABELS or not switch_members(view, token, channels, hd, base):
                return 404, {"error": "Not found"}
            if resource == "meta/tv/":
                return 200, {"meta": switch_meta(view, base)}
            return 200, {"streams": switch_streams(view, token, channels, hd, base)}
    if endpoint == "meta/tv/" + ITEM + ".json":
        return 200, {"meta": meta}
    if endpoint == "stream/tv/" + ITEM + ".json":
        streams = []
        for stream in channels:
            channel = hd_catalog.key(stream["name"])
            if channel in {"rotanakhalijia", "rotanacinemaksa", "rotanadrama", "rotanacomedy"}:
                verified = hd.get(hd_catalog.PREFIX + channel)
                if verified:
                    streams.append(dict(stream, url=verified[1]))
                continue
            if channel == "sauditv":
                streams.append(dict(stream, url=SAUDI_TV_HD))
                label = "Saudi TV (Globecast 360p)"
                streams.append({"name": label, "title": label,
                                "url": "https://cdn-globecast.akamaized.net/live/eds/saudi_tv/hls_roku/index.m3u8",
                                "behaviorHints": {"notWebReady": True}})
            elif channel == "qurantv":
                verified = hd.get(hd_catalog.PREFIX + "qurantv")
                if verified:
                    streams.append({"name": "Quran TV (HD)", "title": "Quran TV (HD)",
                                    "url": verified[1], "description": "Verified HD playlist and media | Auto",
                                    "behaviorHints": {"notWebReady": True}})
                streams.append(dict(stream, url=f"{base}/{token}/aloula/{channel}.m3u8"))
            elif channel in ALOULA:
                streams.append(dict(stream, url=f"{base}/{token}/aloula/{channel}.m3u8"))
            else:
                streams.append(stream)
        # Re-add the requested Rotana channels only when their actual HD source passes.
        for identifier, (entry, source) in hd.items():
            if identifier.startswith(hd_catalog.PREFIX) and hd_catalog.key(entry["name"]) in {"rotanakhalijia", "rotanacinemaksa", "rotanadrama", "rotanacomedy"}:
                if not any(hd_catalog.key(s["name"]) == hd_catalog.key(entry["name"]) for s in streams):
                    streams.append({"name": entry["name"], "title": entry["name"], "url": source,
                                    "behaviorHints": {"notWebReady": True}})
        seen_names = {hd_catalog.key(s["name"]) for s in streams}
        seen_urls = {s.get("url") for s in streams}
        for identifier, (entry, source) in hd.items():
            if not identifier.startswith((ECONOMY_PREFIX, INTERNATIONAL_PREFIX, SPORTS_PREFIX, KIDS_PREFIX)) or hd_catalog.key(entry["name"]) in seen_names or source in seen_urls:
                continue
            playback = source if identifier.startswith((INTERNATIONAL_PREFIX, SPORTS_PREFIX, KIDS_PREFIX)) or hd_catalog.key(entry["name"]) in ECONOMY_DIRECT_FIRST else f"{base}/{token}/hd/{identifier}.m3u8"
            streams.append({"name": entry["name"], "title": entry["name"], "url": playback,
                            "description": ("Kids | Languages | HD" if identifier.startswith(KIDS_PREFIX) else "Sports | HD" if identifier.startswith(SPORTS_PREFIX) else "International | HD" if identifier.startswith(INTERNATIONAL_PREFIX) else "Business & Economy | HD"), "behaviorHints": {"notWebReady": True}})
            seen_names.add(hd_catalog.key(entry["name"]))
            seen_urls.add(source)
        return 200, {"streams": selector_order(streams)}
    return 404, {"error": "Not found"}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def do_GET(self):
        status, payload = route(urlsplit(self.path).path, self.server.access_key, self.server.channels, self.server.hd, self.server.base)
        if status == 302:
            self.send_response(status)
            self.send_header("Location", payload["location"])
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            return
        artwork = isinstance(payload, bytes)
        playlist = isinstance(payload, str)
        raw = payload if artwork else payload.encode() if playlist else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "image/png" if artwork else "application/vnd.apple.mpegurl" if playlist else "application/json; charset=utf-8")
        self.send_header("Cache-Control", "public, max-age=86400" if artwork else "private, no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

if __name__ == "__main__":
    try:
        key, channels = config(os.environ)
        if key:
            channels = expand(channels, merge_existing(channels, read_existing_selector()))
    except Exception:
        raise SystemExit("Private TV configuration or existing selector unavailable; refusing startup") from None
    http = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler)
    http.access_key = key
    http.channels = list(channels)
    http.base = os.environ.get("RENDER_EXTERNAL_URL", "https://n1-private-live-v2.onrender.com").rstrip("/")
    http.hd = {}
    def load_hd_catalog():
        http.hd = hd_catalog.build(channels)
        print("Saudi HD catalog:", ", ".join(m["name"] for m, _ in http.hd.values()), flush=True)
    def load_economy_catalog():
        economy = build_economy()
        print("Business HD catalog:", ", ".join(m["name"] for m, _ in economy.values()), flush=True)
        return economy
    if key:
        def load_catalogs():
            # Preserve both independently; no business-feed failure blocks startup.
            try:
                load_hd_catalog()
            finally:
                http.hd = {**http.hd, **load_economy_catalog()}
            try:
                aloula = build_aloula()
                http.hd = {**http.hd, **aloula}
                print("Aloula HD catalog:", len(aloula), "verified channels", flush=True)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                print("Aloula directory unavailable; existing catalogs unchanged", flush=True)
            try:
                uae = build_uae()
                http.hd = {**http.hd, **uae}
                print("UAE HD catalog:", ", ".join(m["name"] for m, _ in uae.values()), flush=True)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                print("UAE catalog unavailable; existing catalogs unchanged", flush=True)
        def load_international():
            try:
                international = build_international()
                http.hd = {**http.hd, **international}
                print("International HD catalog:", ", ".join(m["name"] for m, _ in international.values()), flush=True)
                admitted = {m["name"] for m, _ in international.values()}
                print("Design HD passed:", ", ".join(sorted(DESIGN_NAMES & admitted)), flush=True)
                print("Design HD not validated:", ", ".join(sorted(DESIGN_NAMES - admitted)), flush=True)
            except (OSError, ValueError, TypeError):
                print("International catalog unavailable; existing catalogs unchanged", flush=True)
        # Run after existing catalog loads to avoid concurrent state overwrites.
        def load_all_catalogs():
            try:
                load_catalogs()
            finally:
                load_international()
                try:
                    sports = build_sports()
                    http.hd = {**http.hd, **sports}
                    print("Sports HD catalog:", ", ".join(m["name"] for m, _ in sports.values()), flush=True)
                except (OSError, ValueError, TypeError):
                    print("Sports catalog unavailable; existing catalogs unchanged", flush=True)
                try:
                    kids = build_kids()
                    http.hd = {**http.hd, **kids}
                    print("Kids HD catalog:", ", ".join(m["name"] for m, _ in kids.values()), flush=True)
                except (OSError, ValueError, TypeError):
                    print("Kids HD catalog unavailable; existing catalogs unchanged", flush=True)
        Thread(target=load_all_catalogs, daemon=True).start()
    print(f"TV-P service listening; {len(http.channels)} configured direct channels; no credentials or URLs logged", flush=True)
    http.serve_forever()
