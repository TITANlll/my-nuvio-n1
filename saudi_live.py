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
# Public feed candidates; reachability is not rights certification.
EXPANSION = [
  [
    "aljazeera",
    "Al Jazeera | الجزيرة",
    "https://live-hls-web-aja.getaj.net/AJA/index.m3u8",
    "https://github.com/Free-TV/IPTV/blob/master/playlists/playlist_zz_news_ar.m3u8",
    "https://i.imgur.com/BB93NQP.png",
    "news"
  ],
  [
    "aljazeera-en",
    "Al Jazeera English",
    "https://live-hls-web-aje-fa.thehlive.com/AJE/index.m3u8",
    "https://github.com/iptv-org/iptv/issues/24071",
    "https://i.imgur.com/7bRVpnu.png",
    "news"
  ],
  [
    "france24-ar",
    "France 24 | فرانس 24",
    "https://live.france24.com/hls/live/2037222-b/F24_AR_HI_HLS/master_5000.m3u8",
    "https://github.com/iptv-org/iptv/blob/master/streams/fr.m3u",
    "https://i.imgur.com/61MSiq9.png",
    "news"
  ],
  [
    "dw-ar",
    "DW | دويتشه فيله",
    "https://dwamdstream103.akamaized.net/hls/live/2015526/dwstream103/index.m3u8",
    "https://github.com/Free-TV/IPTV/blob/master/playlists/playlist_zz_news_ar.m3u8",
    "https://i.imgur.com/A1xzjOI.png",
    "news"
  ],
  [
    "cgtn-ar",
    "CGTN Arabic | سي جي تي إن",
    "https://arabic-livews.cgtn.com/hls/LSveq57bErWLinBnxosqjisZ220802LSTefTAS9zc9mpU08y3np9TH220802cd/playlist.m3u8",
    "https://github.com/Free-TV/IPTV/blob/master/playlists/playlist_zz_news_ar.m3u8",
    "https://i.imgur.com/fMsJYzl.png",
    "news"
  ],
  [
    "sky-ar",
    "Sky News Arabia | سكاي نيوز عربية",
    "https://live-stream.skynewsarabia.com/c-horizontal-channel/horizontal-stream/index.m3u8",
    "https://github.com/iptv-org/iptv/blob/master/streams/ae.m3u",
    "https://upload.wikimedia.org/wikipedia/en/thumb/5/57/Sky_News_logo.svg/500px-Sky_News_logo.svg.png",
    "news"
  ],
  [
    "bahrain-tv",
    "Bahrain TV | البحرين",
    "https://5c7b683162943.streamlock.net/live/ngrp:bahraintvmain_all/playlist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/LTD0jIm.png",
    "bahrain"
  ],
  [
    "bahrain-int",
    "Bahrain International | البحرين الدولية",
    "https://5c7b683162943.streamlock.net/live/ngrp:bahraininternational_all/playlist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/t6Lmntr.png",
    "bahrain"
  ],
  [
    "ktv1",
    "Kuwait TV 1 | الكويت",
    "https://kwtktv1ta.cdn.mangomolo.com/ktv1/smil:ktv1.stream.smil/chunklist.m3u8",
    "https://github.com/iptv-org/iptv/blob/master/streams/kw.m3u",
    "https://i.imgur.com/kG0d8Ay.png",
    "kuwait"
  ],
  [
    "ktv-arabi",
    "KTV Al Arabi | العربي",
    "https://kwtktvata.cdn.mangomolo.com/ktva/smil:tktva.stream.smil/chunklist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://admango.cdn.mangomolo.com/analytics/uploads/195/669d09bfb4.png",
    "kuwait"
  ],
  [
    "oman-tv",
    "Oman TV | عمان",
    "https://partneta.cdn.mgmlcdn.com/omantv/smil:omantv.stream.smil/chunklist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/rBftT9x.png",
    "oman"
  ],
  [
    "oman-culture",
    "Oman Cultural | عمان الثقافية",
    "https://partwota.cdn.mgmlcdn.com/omcultural/smil:omcultural.stream.smil/chunklist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/b38wNPK.png",
    "oman"
  ],
  [
    "sharjah",
    "Sharjah TV | الشارقة",
    "https://live.kwikmotion.com/smc1live/smc1tv.smil/playlist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/Oz2bPOt.png",
    "uae"
  ],
  [
    "qatar-tv2",
    "Qatar TV 2 | قطر 2",
    "https://live.kwikmotion.com/qtv2live/qtv2.smil/playlist.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/iWJxDUm.png",
    "qatar"
  ],
  [
    "alrayyan-old",
    "Al Rayyan Old | الريان القديم",
    "https://alrayyancdn.vidgyor.com/pub-nooldraybinbdh/liveabr/playlist_dvr.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/4qB5iN0.png",
    "qatar"
  ],
  [
    "roya",
    "Roya TV | رؤيا",
    "https://royatv-live.daioncdn.net/royatv/royatv.m3u8",
    "https://github.com/okalharbi/Arabic_channels/blob/main/ar_list.m3u",
    "https://i.imgur.com/WX80rty.png",
    "arabic"
  ]
]
# Append-only expansion; existing channel IDs and numbers stay unchanged.
EXPANSION += [
  [
    "dubai-tv",
    "Dubai TV | دبي",
    "https://dmisxthvll.cdn.mangomolo.com/dubaitv/smil:dubaitv.stream.smil/playlist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/dWueFIE.png",
    "uae"
  ],
  [
    "sama-dubai",
    "Sama Dubai | سما دبي",
    "https://dmieigthvll.cdn.mangomolo.com/samadubai/smil:samadubai.stream.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/bF6I3N1.jpg",
    "uae"
  ],
  [
    "dubai-one",
    "Dubai One",
    "https://dminnvll.cdn.mangomolo.com/dubaione/smil:dubaione.stream.smil/playlist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/WjJ8MHC.png",
    "uae"
  ],
  [
    "dubai-zaman",
    "Dubai Zaman | دبي زمان",
    "https://dmiffthftl.cdn.mangomolo.com/dubaizaman/smil:dubaizaman.stream.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/5Q5qMzP.png",
    "uae"
  ],
  [
    "dubai-sports1",
    "Dubai Sports 1 | دبي الرياضية 1",
    "https://dmidspta.cdn.mgmlcdn.com/dubaisports/smil:dubaisports.stream.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/iYgHR5D.png",
    "uae"
  ],
  [
    "dubai-sports2",
    "Dubai Sports 2 | دبي الرياضية 2",
    "https://dmitwlvvll.cdn.mgmlcdn.com/dubaisportshd/smil:dubaisportshd.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/PMJ7Zmo.png",
    "uae"
  ],
  [
    "dubai-racing1",
    "Dubai Racing 1 | دبي ريسنغ 1",
    "https://dmisvthvll.cdn.mangomolo.com/events/smil:events.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/eytrf0Y.png",
    "uae"
  ],
  [
    "dubai-racing2",
    "Dubai Racing 2 | دبي ريسنغ 2",
    "https://dmithrvll.cdn.mangomolo.com/dubairacing/smil:dubairacing.smil/chunklist.m3u8",
    "https://www.dubaiplus.net/web/home",
    "https://i.imgur.com/eytrf0Y.png",
    "uae"
  ],
  [
    "ktv2",
    "KTV 2 | الكويت الثانية",
    "https://kwtktv2ta.cdn.mangomolo.com/ktv2/smil:ktv2.stream.smil/chunklist.m3u8",
    "https://media.gov.kw/Frequency.aspx?FreqType=DVBT2",
    "",
    "kuwait"
  ],
  [
    "ktv-ethraa",
    "KTV Ethraa | إثراء",
    "https://kwtethta.cdn.mangomolo.com/eth/smil:eth.stream.smil/chunklist.m3u8",
    "https://media.gov.kw/Frequency.aspx?FreqType=DVBT2",
    "https://i.imgur.com/hqEbc49.png",
    "kuwait"
  ],
  [
    "bahrain-sport1",
    "Bahrain Sports 1 | البحرين الرياضية 1",
    "https://5c7b683162943.streamlock.net/live/ngrp:sportsone_all/playlist.m3u8",
    "https://www.mia.gov.bh/",
    "",
    "bahrain"
  ],
  [
    "bahrain-quran",
    "Bahrain Quran | البحرين القرآن الكريم",
    "https://5c7b683162943.streamlock.net/live/ngrp:bahrainquran_all/playlist.m3u8",
    "https://www.mia.gov.bh/",
    "",
    "bahrain"
  ],
  [
    "qatar-tv1",
    "Qatar TV 1 | قطر",
    "https://live.kwikmotion.com/qtv1live/qtv1.smil/playlist.m3u8",
    "https://qna.org.qa/en/live-streaming-channel-page/",
    "",
    "qatar"
  ],
  [
    "alrayyan",
    "Al Rayyan | الريان",
    "https://streamer7.qna.org.qa/148136749_live/148136749_296.sdp/playlist.m3u8",
    "https://qna.org.qa/en/live-streaming-channel-page/",
    "",
    "qatar"
  ],
  [
    "alkass1",
    "Al Kass 1 | الكأس 1",
    "https://liveeu-gcp.alkassdigital.net/alkass1-p/main.m3u8",
    "https://qna.org.qa/en/live-streaming-channel-page/",
    "",
    "qatar"
  ],
  [
    "alkass2",
    "Al Kass 2 | الكأس 2",
    "https://liveeu-gcp.alkassdigital.net/alkass2-p/main.m3u8",
    "https://qna.org.qa/en/live-streaming-channel-page/",
    "",
    "qatar"
  ],
  [
    "asharq",
    "Asharq News | الشرق",
    "https://live-news.asharq.com/asharq.m3u8",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/sa.m3u",
    "",
    "news"
  ],
  [
    "trt-arabi",
    "TRT Arabi | تي آر تي عربي",
    "https://tv-trtarabi.medya.trt.com.tr/master.m3u8",
    "https://www.trtarabi.com/",
    "https://i.imgur.com/dEfI2M9.png",
    "news"
  ],
  [
    "alaraby",
    "Al Araby TV | التلفزيون العربي",
    "https://live.kwikmotion.com/alaraby1live/alaraby_abr/playlist.m3u8",
    "https://www.alaraby.com/",
    "",
    "news"
  ],
  [
    "aj-mubasher",
    "Al Jazeera Mubasher | الجزيرة مباشر",
    "https://live-hls-web-ajm.getaj.net/AJM/index.m3u8",
    "https://qna.org.qa/en/live-streaming-channel-page/",
    "",
    "news"
  ],
  [
    "cnbc-arabiya",
    "CNBC Arabia | سي إن بي سي عربية",
    "https://cnbc-live.akamaized.net/cnbc/master.m3u8",
    "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ae.m3u",
    "",
    "news"
  ]
]
# v0.5: broadcaster/FAST CDN candidates; only publish new entries with a reachable HD rendition.
HD_EXPANSION = [
  [
    "asharq-discovery",
    "Asharq Discovery | الشرق ديسكفري",
    "https://svs.itworkscdn.net/asharqdiscoverylive/asharqd.smil/playlist_dvr.m3u8",
    "https://www.asharqdiscovery.com/",
    "",
    "arabic"
  ],
  [
    "asharq-documentary",
    "Asharq Documentary | الشرق الوثائقية",
    "https://svs.itworkscdn.net/asharqdocumentarylive/asharqdocumentary.smil/playlist_dvr.m3u8",
    "https://www.asharqdocumentary.com/",
    "",
    "arabic"
  ],
  [
    "rotana-cinema-ksa",
    "Rotana Cinema KSA | روتانا سينما",
    "https://bcovlive-a.akamaihd.net/9527a892aeaf43019fd9eeb77ad1516e/eu-central-1/6057955906001/playlist.m3u8",
    "https://rotana.net/en/live-hd",
    "",
    "arabic"
  ],
  [
    "rotana-classic",
    "Rotana Classic | روتانا كلاسيك",
    "https://bcovlive-a.akamaihd.net/0debf5648e584e5fb795c3611c5c0252/eu-central-1/6057955906001/playlist.m3u8",
    "https://rotana.net/en/live-hd",
    "",
    "arabic"
  ],
  [
    "jordan-tv",
    "Jordan TV | التلفزيون الأردني",
    "https://jrtv-live.ercdn.net/jordanhd/jordanhd.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "amman-tv",
    "Amman TV | عمان TV",
    "https://ammantv-live.ercdn.net/ammantvhd/ammantvhd.m3u8",
    "https://www.jordanmediacity.com/en/news/?ID=316",
    "",
    "arabic"
  ],
  [
    "jordan-drama",
    "Jordan Drama | الأردن دراما",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/Drama/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "jordan-comedy",
    "Jordan Comedy | الأردن كوميدي",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/Comedy/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "jordan-archive",
    "Jordan Archive | أرشيف الأردن",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/Archive/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "jordan-kitchen",
    "Jordan Kitchen | مطبخ الأردن",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/cooking/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "jordan-tourism",
    "Jordan Tourism | الأردن السياحية",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/Tourism/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ],
  [
    "jordan-songs",
    "Jordan Songs | أغاني الأردن",
    "https://playlist.fasttvcdn.com/pl/cc0blorawy1ibohhrupraa/Song/playlist.m3u8",
    "https://www.jrtv.gov.jo/ar/home",
    "",
    "arabic"
  ]
]
# v0.6: public broadcaster domains and corroborated broadcaster CDN feeds.
HD_EXPANSION += [
  [
    "arabiya-english",
    "Al Arabiya English",
    "https://live.alarabiya.net/alarabiapublish/english/playlist_dvr.m3u8",
    "https://english.alarabiya.net/",
    "",
    "news"
  ],
  [
    "arabiya-business",
    "Al Arabiya Business | العربية أعمال",
    "https://live.alarabiya.net/alarabiapublish/aswaaq.smil/playlist.m3u8",
    "https://www.alarabiya.net/aswaq",
    "",
    "news"
  ],
  [
    "arabiya-programs",
    "Al Arabiya Programs | العربية برامج",
    "https://live.alarabiya.net/alarabiapublish/aaprograms.smil/playlist.m3u8",
    "https://live.alarabiya.net/",
    "",
    "news"
  ],
  [
    "sharjah2",
    "Sharjah 2 | الشارقة 2",
    "https://svs.itworkscdn.net/smc2live/smc2tv.smil/playlist.m3u8",
    "https://smc.ae/en",
    "",
    "uae"
  ],
  [
    "sharqiya-kalba",
    "Al Sharqiya Kalba | الشرقية من كلباء",
    "https://svs.itworkscdn.net/kablatvlive/kabtv1.smil/playlist.m3u8",
    "https://smc.ae/en",
    "",
    "uae"
  ],
  [
    "alwousta",
    "Al Wousta | الوسطى",
    "https://svs.itworkscdn.net/alwoustalive/alwoustatv.smil/playlist.m3u8",
    "https://smc.ae/en",
    "",
    "uae"
  ],
  [
    "iraqia",
    "Al Iraqia | العراقية",
    "https://imn-live.esite-lab.com/hls/iraqia-general.m3u8",
    "https://imn.iq/en/channels",
    "",
    "arabic"
  ],
  [
    "trt1",
    "TRT 1",
    "https://tv-trt1.medya.trt.com.tr/master.m3u8",
    "https://www.trt.net.tr/yayin-akisi",
    "",
    "turkey"
  ],
  [
    "trt-haber",
    "TRT Haber",
    "https://tv-trthaber.medya.trt.com.tr/master.m3u8",
    "https://www.trt.net.tr/yayin-akisi",
    "",
    "turkey"
  ],
  [
    "trt-belgesel",
    "TRT Belgesel",
    "https://tv-trtbelgesel.medya.trt.com.tr/master.m3u8",
    "https://www.trt.net.tr/yayin-akisi",
    "",
    "turkey"
  ],
  [
    "trt-spor",
    "TRT Spor",
    "https://tv-trtspor1.medya.trt.com.tr/master.m3u8",
    "https://www.trt.net.tr/yayin-akisi",
    "",
    "turkey"
  ]
]
# Saudi entertainment expansion: publicly listed Rotana-branded CDN feeds.
# Only publish if the standard clear HD manifest and segment checks succeed.
HD_EXPANSION += [
    ["rotana-khalejia", "Rotana Khalejia | روتانا خليجية",
     "https://rotana.hibridcdn.net/rotananet/khaleejiya_net-7Y83PP5adWixDF93/playlist.m3u8",
     "https://rotana.net/en?tv=rotana-khaleejiya", "", "arabic"],
    ["rotana-comedy", "Rotana Comedy | روتانا كوميدي",
     "https://rotana.hibridcdn.net/rotananet/comedy_net-7Y83PP5adWixDF93/playlist.m3u8",
     "https://rotana.net/en/live-hd", "", "arabic"],
]
HD_REQUIRED = {row[0] for row in HD_EXPANSION}
EXPANSION += HD_EXPANSION
GROUPS = {row[0]: row[5] for row in EXPANSION}
for row in EXPANSION:
    CHANNELS.append(tuple(row[:4]))
    LOGOS[row[0]] = row[4]
GROUP_NAMES = {"news":"Arabic News", "bahrain":"Bahrain TV", "kuwait":"Kuwait TV", "oman":"Oman TV", "uae":"UAE TV", "qatar":"Qatar TV", "arabic":"Arabic Entertainment", "turkey":"Turkish TV"}
PREFIX = "n1live:"
CATALOG = "saudi-live"
ALLOWED_HOSTS = {"live.alarabiya.net", "cdn-globecast.akamaized.net"} | {urlparse(row[2]).hostname for row in EXPANSION}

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

def hd_rendition(url, loader=fetch):
    """Return maximum advertised height of a reachable clear HD rendition.
    Unknown resolution, protected feeds and inaccessible renditions are held.
    Master resolution is metadata, not decoded picture or native source quality.
    """
    import re
    raw, final_url = loader(url)
    lines = raw.decode("utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "#EXTM3U":
        return 0
    if any(x.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")) and "METHOD=NONE" not in x for x in lines):
        return 0
    variants = []
    for i, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF:"):
            continue
        match = re.search(r"(?:^|,)RESOLUTION=(\d+)x(\d+)(?:,|$)", line.split(":", 1)[1])
        if not match or i + 1 >= len(lines):
            continue
        width, height = map(int, match.groups())
        target = lines[i + 1].strip()
        if width >= 1280 and height >= 720 and target and not target.startswith("#"):
            variants.append((height, width, urljoin(final_url, target)))
    for height, _, target in sorted(variants, reverse=True):
        try:
            if verify_hls(target, loader):
                return height
        except Exception:
            continue
    return 0

def verify_dash(url, loader=fetch, min_height=720):
    """Validate an unprotected dynamic MPD and an explicit recent video segment.
    Only finite SegmentList/SegmentTimeline layouts are supported. No credentials,
    license requests, token extraction, proxying or decryption.
    """
    import re
    import xml.etree.ElementTree as ET
    raw, final_url = loader(url)
    if len(raw) > 1024 * 1024 or re.search(br"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I):
        return 0
    root = ET.fromstring(raw)
    def tag(node):
        return node.tag.rsplit("}", 1)[-1]
    def children(node, name):
        return [n for n in node if tag(n) == name]
    def first(node, name):
        return next(iter(children(node, name)), None)
    if tag(root) != "MPD" or root.get("type") != "dynamic":
        return 0
    if any(tag(n) in {"ContentProtection", "Laurl", "license", "pssh"} for n in root.iter()):
        return 0
    def base(parent, node):
        b = first(node, "BaseURL")
        return urljoin(parent, b.text.strip()) if b is not None and b.text else parent
    candidates = []
    for period in children(root, "Period")[-1:]:
        for adapt in children(period, "AdaptationSet"):
            for rep in children(adapt, "Representation"):
                mime = rep.get("mimeType", adapt.get("mimeType", ""))
                kind = rep.get("contentType", adapt.get("contentType", ""))
                if kind != "video" and not mime.startswith("video/"):
                    continue
                height = int(rep.get("height", adapt.get("height", "0")))
                if height < min_height or height <= 0:
                    continue
                rep_base = base(base(base(base(final_url, root), period), adapt), rep)
                media = None
                segment_list = next((x for n in (rep, adapt, period) if (x := first(n, "SegmentList")) is not None), None)
                if segment_list is not None:
                    entries = children(segment_list, "SegmentURL")
                    if entries:
                        media = entries[-1].get("media")
                else:
                    templates = [x for n in (period, adapt, rep) if (x := first(n, "SegmentTemplate")) is not None]
                    attrs = {}
                    timeline = None
                    for template in templates:
                        attrs.update(template.attrib)
                        t = first(template, "SegmentTimeline")
                        if t is not None:
                            timeline = t
                    if timeline is not None and attrs.get("media"):
                        current = None
                        number = int(attrs.get("startNumber", "1"))
                        last_time = last_number = None
                        for s in children(timeline, "S"):
                            d = int(s.get("d", "0"))
                            r = int(s.get("r", "0"))
                            current = int(s.get("t")) if "t" in s.attrib else current
                            if current is None or d <= 0 or r < 0 or r > 100000:
                                last_time = None
                                break
                            last_time, last_number = current + d * r, number + r
                            current += d * (r + 1)
                            number += r + 1
                        if last_time is not None:
                            values = {"RepresentationID": rep.get("id"), "Bandwidth": rep.get("bandwidth"),
                                      "Time": str(last_time), "Number": str(last_number)}
                            def substitute(match):
                                value = values.get(match.group(1))
                                if value is None:
                                    raise ValueError("Missing DASH template value")
                                width = match.group(2)
                                return value.zfill(int(width)) if width else value
                            try:
                                media = re.sub(r"\$(RepresentationID|Bandwidth|Time|Number)(?:%0([1-9][0-9]?)d)?\$", substitute, attrs["media"])
                                if "$" in media:
                                    media = None
                            except ValueError:
                                media = None
                if media:
                    candidates.append((height, urljoin(rep_base, media)))
    for height, segment in sorted(candidates, reverse=True)[:12]:
        try:
            data, _ = loader(segment, 1024, True)
            if data and not data.lstrip().lower().startswith((b"<", b"{", b"#extm3u")):
                return height
        except Exception:
            continue
    return 0

# Only manually approved direct manifest URLs are resolved. MBC can be accepted
# at any advertised resolution once a permitted clear source is identified.
SD_ALLOWED = set()

def check_dash(channel):
    slug, _, url, _ = channel
    height = verify_dash(url, min_height=1 if slug in SD_ALLOWED else 720)
    return "dash_segment_reachable_" + str(height) if height else "held_dash_not_confirmed"

def passed(state):
    return state == "playlist_and_segment_reachable" or state.startswith(("playlist_and_segment_reachable_hd_", "dash_segment_reachable_"))

def check(channel):
    try:
        if urlparse(channel[2]).path.lower().endswith(".mpd"):
            return channel, check_dash(channel)
        if channel[0] in HD_REQUIRED:
            height = hd_rendition(channel[2])
            return channel, f"playlist_and_segment_reachable_hd_{height}" if height else "held_hd_not_confirmed"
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

def tv_poster(root, base_url):
    """Landscape artwork for existing Nuvio collection cover URL."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1920, 1080), "#101010")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=216)
    text = "LIVE TV"
    bounds = draw.textbbox((0, 0), text, font=font)
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    diameter, gap = 96, 72
    left = (1920 - diameter - gap - width) // 2
    draw.ellipse((left, 540 - diameter // 2, left + diameter, 540 + diameter // 2), fill="#ff3030")
    draw.text((left + diameter + gap - bounds[0], 540 - height // 2 - bounds[1]), text,
              font=font, fill="#ffffff", stroke_width=3, stroke_fill="#ffffff")
    target = root / "logos" / "tv.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, optimize=True)
    return base_url.rstrip("/") + "/logos/tv.png"

def write_json(root, path, data):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

PUBLISHED_BASE = "https://n1-live-tv.onrender.com/saudi-live"
RETAINED_STATE = "retained_from_published_release_recheck_failed"

def published_channels(loader=None):
    """Read only the prior published selector and match it to known channel URLs.
    Never use arbitrary URLs from the deployed response as new sources.
    """
    endpoint = PUBLISHED_BASE + "/stream/tv/n1live:tv.json"
    if loader is None:
        def loader(url):
            with urlopen(Request(url, headers={"User-Agent": "N1-Live-Build/1.0", "Cache-Control": "no-cache"}), timeout=10) as response:
                if urlparse(response.geturl()).hostname != "n1-live-tv.onrender.com":
                    raise ValueError("Unexpected snapshot redirect")
                return json.loads(response.read(1024 * 1024))
    payload = loader(endpoint)
    existing = {ch[2]: ch[0] for ch in CHANNELS}
    matched = {existing[s["url"]] for s in payload["streams"] if s.get("url") in existing}
    if len(matched) < 39:
        raise RuntimeError("Published baseline snapshot incomplete; keeping current deployment")
    return matched

def preserve_published(results, previous):
    return [(ch, RETAINED_STATE if ch[0] in previous and not passed(state) else state)
            for ch, state in results]

# Presentation only: do not change channel identifiers, URLs or validation.
SELECTOR_GROUPS = {"saudi": 0, "news": 1, "arabic": 2, "turkey": 3,
                   "uae": 4, "kuwait": 5, "bahrain": 6, "qatar": 7, "oman": 8}
SELECTOR_ORDER = (
    "saudi-tv ekhbariya quran sunnah "
    "arabiya hadath arabiya-business arabiya-programs arabiya-english "
    "aljazeera aj-mubasher aljazeera-en asharq alaraby sky-ar cnbc-arabiya "
    "france24-ar dw-ar cgtn-ar trt-arabi "
    "rotana-khalejia rotana-cinema-ksa rotana-comedy rotana-classic asharq-discovery asharq-documentary "
    "roya jordan-tv amman-tv jordan-drama jordan-comedy jordan-archive "
    "jordan-kitchen jordan-tourism jordan-songs iraqia "
    "atv trt1 trt-haber trt-belgesel trt-spor "
    "dubai-tv sama-dubai dubai-one dubai-zaman dubai-sports1 dubai-sports2 "
    "dubai-racing1 dubai-racing2 sharjah sharjah2 sharqiya-kalba alwousta "
    "ktv1 ktv2 ktv-arabi ktv-ethraa bahrain-tv bahrain-int bahrain-sport1 bahrain-quran "
    "qatar-tv1 qatar-tv2 alrayyan alrayyan-old alkass1 alkass2 oman-tv oman-culture"
).split()
SELECTOR_RANK = {slug: i for i, slug in enumerate(SELECTOR_ORDER)}
SELECTOR_NAMES = {"saudi-tv": "Saudi TV", "ekhbariya": "Al Ekhbariya",
                  "quran": "Quran TV", "sunnah": "Sunnah TV",
                  "france24-ar": "France 24 Arabic", "dw-ar": "DW Arabic",
                  "ktv1": "Kuwait TV 1", "ktv2": "Kuwait TV 2",
                  "ktv-arabi": "Kuwait Al Arabi", "ktv-ethraa": "Kuwait Ethraa",
                  "bahrain-sport1": "Bahrain Sports 1",
                  "atv": "ATV Türkiye (Test)"}

def format_selector(entries):
    """Sort (slug, stream) pairs and number visible entries without gaps."""
    def key(entry):
        slug, _ = entry
        group = "turkey" if slug == "atv" else "news" if slug in {"arabiya", "hadath"} else GROUPS.get(slug, "saudi")
        return SELECTOR_GROUPS.get(group, 99), SELECTOR_RANK.get(slug, 999), slug
    result = []
    for number, (slug, stream) in enumerate(sorted(entries, key=key), 1):
        name = SELECTOR_NAMES.get(slug, stream["title"].split(" | ", 1)[0])
        label = f"{number:02d} | {name}"
        result.append(dict(stream, name=label, title=label))
    return result

# Official Aloula public live API; no login or credentials.
ALOULA_SLUGS = {"saudi-tv": "saudiatv", "ekhbariya": "alekhbariya",
                "quran": "qurantvsa", "sunnah": "sunnatvsa"}
def aloula_hd_probe():
    """Find potential HD upgrades without publishing time-limited URLs."""
    def api(path):
        url = "https://aloula.faulio.com/api/" + path
        req = Request(url, headers={"User-Agent": "N1-Live-Health/1.0", "Origin": "https://www.aloula.sa",
                                     "Referer": "https://www.aloula.sa/"})
        with urlopen(req, timeout=7) as response:
            if urlparse(response.geturl()).hostname != "aloula.faulio.com":
                raise ValueError("Unexpected API redirect")
            return json.loads(response.read(1024 * 1024))
    try:
        channels = api("v1/channels")
        if not isinstance(channels, list):
            raise ValueError("Unexpected channel catalog")
    except Exception as exc:
        return [{"slug": s, "state": "api_unavailable_" + type(exc).__name__} for s in ALOULA_SLUGS]
    def probe(entry):
        slug, page = entry
        try:
            match = next(ch for ch in channels if ch.get("url") == page and ch.get("has_live") is True and type(ch.get("id")) is int)
            payload = api(f"v1.1/channels/{match['id']}/player")
            url = payload["streams"]["hls"]
            parsed = urlparse(url)
            if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
                return {"slug": slug, "state": "host_not_yet_approved"}
            height = hd_rendition(url)
            return {"slug": slug, "state": "hd_reachable" if height else "hd_not_confirmed",
                    "advertised_height": height, "stable_url_not_certified": True}
        except Exception as exc:
            return {"slug": slug, "state": "held_" + type(exc).__name__}
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(probe, ALOULA_SLUGS.items()))

def build(root=Path("site/saudi-live"), checker=check, artwork=None):
    import os
    base_url = os.environ.get("PAGE_URL", "https://titanlll.github.io/my-nuvio-n1").rstrip("/") + "/saudi-live"
    if artwork is None:
        artwork = logo_card if checker is check else lambda slug, root, base_url: LOGOS[slug]
    # Read the live baseline before probing so transient CDN failures cannot erase
    # existing entries. Review builds remain independent of production availability.
    previous = set()
    if checker is check and base_url == PUBLISHED_BASE:
        previous = published_channels()
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(checker, CHANNELS))
        # Retry a transient source failure once on real builds.
        if checker is check:
            failed = [i for i, (_, state) in enumerate(results) if not passed(state)]
            for i, result in zip(failed, pool.map(checker, [CHANNELS[i] for i in failed])):
                results[i] = result
    if previous:
        results = preserve_published(results, previous)
    retained_count = sum(state == RETAINED_STATE for _, state in results)
    aloula_report = aloula_hd_probe() if checker is check and base_url == PUBLISHED_BASE else []
    for row in aloula_report:
        print("Aloula HD probe:", json.dumps(row, ensure_ascii=False))
    active = []
    channel_streams = []
    playlist = ["#EXTM3U"]
    status = []
    for channel, state in results:
        slug, name, url, source = channel
        status.append({"name": name, "source": source, "state": state})
        if not passed(state) and state != RETAINED_STATE:
            continue
        item = {"id": PREFIX + slug, "type": "tv", "name": name,
                "description": "Free-to-air live channel; network availability may vary."}
        try:
            if not LOGOS.get(slug):
                raise ValueError("No verified artwork URL")
            card = artwork(slug, root, base_url)
            item.update({"poster": card, "posterShape": "landscape", "logo": LOGOS[slug]})
            status[-1]["artwork"] = "available"
        except Exception as exc:
            status[-1]["artwork"] = "held_" + type(exc).__name__
        active.append(item)
        group = GROUPS.get(slug, "saudi")
        quality = state.rsplit("_", 1)[-1] + "p max" if state.startswith(("playlist_and_segment_reachable_hd_", "dash_segment_reachable_")) else ""
        if quality:
            status[-1]["advertised_hd"] = quality
        format_name = "DASH" if urlparse(url).path.lower().endswith(".mpd") else "HLS"
        status[-1]["format"] = format_name
        description = GROUP_NAMES.get("news" if slug in {"arabiya", "hadath"} else group, "Saudi Live TV")
        if quality:
            description += " | " + quality
        if format_name == "DASH":
            description += " | DASH"
        channel_streams.append((slug, {"name": name, "title": name, "description": description, "url": url, "behaviorHints": {"notWebReady": True}}))
        label = GROUP_NAMES.get(group, "Saudi Live TV")
        logo = item.get("poster", "")
        playlist.extend([f'#EXTINF:-1 tvg-id="{slug}" tvg-logo="{logo}" group-title="{label}",{name}', url])
        write_json(root, "meta/tv/" + item["id"] + ".json", {"meta": item})
        write_json(root, "stream/tv/" + item["id"] + ".json",
                   {"streams": [{"name": "Live " + format_name, "title": name, "url": url,
                                  "behaviorHints": {"notWebReady": True}}]})
    # Keep individual stream routes for previously saved channel items, but expose
    # exactly one browse item with all passing channels as alternative sources.
    tv_id = PREFIX + "tv"
    catalogs = []
    tv_items = []
    if channel_streams:
        poster = tv_poster(root, base_url)
        tv_item = {"id": tv_id, "type": "tv", "name": "TV",
                   "poster": poster, "posterShape": "landscape",
                   "description": "Live channels. Open the player source selector to switch channels."}
        tv_items.append(tv_item)
        write_json(root, "meta/tv/" + tv_id + ".json", {"meta": tv_item})
        # Keep verified direct streams unchanged. ATV is a separately labelled
        # official YouTube source; Nuvio's client resolves ytId when supported.
        # Do not count it as a validated direct feed or export it to M3U.
        atv_trial = {"name": "ATV Türkiye | Official YouTube (Test)",
                     "title": "ATV Türkiye | Official YouTube (Test)",
                     "description": "Official live broadcast; native YouTube resolution requires a compatible Nuvio build.",
                     "ytId": "tUjC5Z1X96Q"}
        write_json(root, "stream/tv/" + tv_id + ".json", {"streams": format_selector(channel_streams + [("atv", atv_trial)])})
        catalogs = [{"type": "tv", "id": CATALOG, "name": "Live TV"}]
    write_json(root, "catalog/tv/" + CATALOG + ".json", {"metas": tv_items})
    assert len(channel_streams) == len(active)
    assert len(tv_items) <= 1
    (root / "channels.m3u").write_text("\n".join(playlist) + "\n", encoding="utf-8")
    write_json(root, "manifest.json", {
        "id": "com.n1.saudi-live", "version": "0.7.3",
        "name": "N1 Live TV", "description": "Free-to-air channels with build-time HLS and clear DASH checks.",
        "types": ["tv"], "resources": ["catalog", "meta", "stream"],
        "idPrefixes": [PREFIX],
        "catalogs": catalogs
    })
    write_json(root, "status.json", {"checked_at": datetime.now(timezone.utc).isoformat(),
                                    "active": len(active), "aloula_hd_probe": aloula_report, "retained_unverified": retained_count, "catalog_items": len(tv_items), "mode": "single_tv_channel_selector", "channels": status, "experimental_sources": [{"name": "ATV Türkiye", "type": "ytId", "state": "client_playback_unverified"}] if channel_streams else [],
                                    "limitation": "New feeds require reachable advertised 720p+ HLS or supported clear DASH rendition; existing feeds retained without HD certification. No decoded-resolution, native-quality, device-playback or rights certification."})
    print("Saudi live pilot:", len(active) - retained_count, "freshly passed;", retained_count, "retained from published release;", len(active), "total")
    for row in status:
        if row.get("advertised_hd"):
            print("HD feed:", row["name"], row["advertised_hd"])

def build_shahid_bridge(root=Path("site/shahid-bridge")):
    """Isolated experimental external destinations; never direct video URLs."""
    channels = [
        ("MBC 1", "https://shahid.mbc.net/en/livestream/MBC1/livechannel-387248"),
        ("MBC Action", "https://shahid.mbc.net/en/livestream/MBC-Action/livechannel-400921"),
        ("MBC Max", "https://shahid.mbc.net/ar/livestream/mbc-max/livechannel-400924"),
        ("MBC Drama", "https://shahid.mbc.net/en/livestream/mbc-drama/livechannel-816781"),
        ("MBC Masr", "https://shahid.mbc.net/en/livestream/MBC-Masr/livechannel-816776"),
    ]
    # Separate catalog and prefix avoid changing the working N1 selector.
    bridge_id = "n1shahid:tv"
    meta = {"id": bridge_id, "type": "tv", "name": "Shahid Live TV (Test)",
            "description": "Official Shahid channel pages open externally. App routing and playback depend on your device and Shahid access. VIP may be required."}
    streams = [{"name": name + " | Open Shahid", "title": name,
                "description": "Official external destination; not direct ExoPlayer playback",
                "externalUrl": url} for name, url in channels]
    assert all(urlparse(s["externalUrl"]).hostname == "shahid.mbc.net" and "url" not in s for s in streams)
    write_json(root, "manifest.json", {
        "id": "com.n1.shahid-bridge", "version": "0.1.0", "name": "N1 Shahid Bridge (Test)",
        "description": "Open official Shahid live channel pages; no embedded streams.",
        "types": ["tv"], "resources": ["catalog", "meta", "stream"],
        "idPrefixes": ["n1shahid:"], "catalogs": [{"type": "tv", "id": "shahid-live", "name": "Shahid Live TV (Test)"}]})
    write_json(root, "catalog/tv/shahid-live.json", {"metas": [meta]})
    write_json(root, "meta/tv/" + bridge_id + ".json", {"meta": meta})
    write_json(root, "stream/tv/" + bridge_id + ".json", {"streams": streams})
    print("Shahid bridge:", len(streams), "official external destinations; device test required")

if __name__ == "__main__":
    build()
    build_shahid_bridge()
