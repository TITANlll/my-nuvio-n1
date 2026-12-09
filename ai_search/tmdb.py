"""Official TMDB API integration; credentials are server environment variables only."""
import json
import os
import re
from datetime import date
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"
IMDB = re.compile(r"tt[0-9]{5,12}\Z")
GENRES = {
    "action": (28,10759), "adventure": (12,10759), "comedy": (35,35),
    "crime": (80,80), "documentary": (99,99), "drama": (18,18),
    "family": (10751,10751), "fantasy": (14,10765), "history": (36,None),
    "horror": (27,None), "mystery": (9648,9648), "romance": (10749,None),
    "science fiction": (878,10765), "sci fi": (878,10765), "thriller": (53,None),
    "war": (10752,10768), "western": (37,37)
}
GENRE_AR = {"اكشن":"action","أكشن":"action","مغامرات":"adventure","كوميديا":"comedy",
            "كوميدي":"comedy","جريمة":"crime","وثائقي":"documentary","دراما":"drama",
            "عائلي":"family","رعب":"horror","غموض":"mystery","رومانسي":"romance",
            "خيال علمي":"science fiction","حرب":"war"}
LANG = {"turkish":"tr","تركي":"tr","تركية":"tr","arabic":"ar","عربي":"ar","عربية":"ar",
        "french":"fr","فرنسي":"fr","فرنسية":"fr","spanish":"es","اسباني":"es","إسباني":"es",
        "korean":"ko","كوري":"ko","japanese":"ja","ياباني":"ja","german":"de","ألماني":"de",
        "italian":"it","إيطالي":"it","hindi":"hi","هندي":"hi"}
COUNTRY = {"saudi":"SA","سعودي":"SA","سعودية":"SA","السعودية":"SA",
           "egyptian":"EG","مصري":"EG","مصرية":"EG","kuwaiti":"KW","كويتي":"KW",
           "emirati":"AE","إماراتي":"AE","syrian":"SY","سوري":"SY","lebanese":"LB","لبناني":"LB"}
GENRE_NAMES = {28:"Action",12:"Adventure",35:"Comedy",80:"Crime",99:"Documentary",
               18:"Drama",10751:"Family",14:"Fantasy",36:"History",27:"Horror",
               9648:"Mystery",10749:"Romance",878:"Science Fiction",53:"Thriller",
               10752:"War",37:"Western",10759:"Action & Adventure",10765:"Sci-Fi & Fantasy",
               10768:"War & Politics"}

def enabled():
    return bool(os.getenv("TMDB_BEARER_TOKEN") or os.getenv("TMDB_API_KEY"))

def request(path, **params):
    token = os.getenv("TMDB_BEARER_TOKEN")
    key = os.getenv("TMDB_API_KEY")
    if not token and not key:
        return {}
    headers = {"Accept":"application/json","User-Agent":"N1-AI-Search/1.1"}
    if token:
        headers["Authorization"] = "Bearer " + token
    else:
        params["api_key"] = key
    req = Request(API + path + ("?" + urlencode(params) if params else ""),headers=headers)
    try:
        with urlopen(req,timeout=4) as response:
            data = response.read(2_000_001)
        if len(data)>2_000_000:
            return {}
        return json.loads(data)
    except (OSError, ValueError):
        return {}

def phrase(q, p):
    return bool(re.search(r"(?<!\w)"+re.escape(p)+r"(?!\w)", q))

def intent(query, kind):
    q = " ".join(query.casefold().replace("-"," ").split())
    ix = 0 if kind=="movie" else 1
    genres = {g[ix] for name,g in GENRES.items() if g[ix] and phrase(q,name)}
    genres |= {GENRES[name][ix] for ar,name in GENRE_AR.items()
               if GENRES[name][ix] and phrase(q,ar)}
    years = re.findall(r"\b(?:19\d{2}|20\d{2})\b",q)
    if not years and any(phrase(q,p) for p in ("this year","released this year","هذه السنة","هذا العام","السنة الحالية")):
        years = [str(date.today().year)]
    if not years and any(phrase(q,p) for p in ("last year","العام الماضي","السنة الماضية")):
        years = [str(date.today().year-1)]
    lang = next((v for p,v in LANG.items() if phrase(q,p)),None)
    country = next((v for p,v in COUNTRY.items() if phrase(q,p)),None)
    actor = re.search(r"(?:\bstarring\b|\bfeaturing\b|بطولة)\s+(.{2,80})$",query,re.I)
    language = "ar-SA" if re.search(r"[\u0600-\u06ff]",query) else "en-US"
    return {"genres":sorted(genres),"year":years[0] if len(years)==1 else None,
            "language":language,"original_language":lang,"country":country,
            "actor":actor.group(1).strip() if actor else None,
            "latest":any(phrase(q,p) for p in ("latest","new releases","recent","أحدث","جديد","جديدة"))}

@lru_cache(maxsize=4096)
def external_id(kind, number):
    value = request(f"/{kind}/{number}/external_ids").get("imdb_id")
    return value if isinstance(value,str) and IMDB.fullmatch(value) else None

def preview(kind, item):
    if item.get("adult") or 16 in item.get("genre_ids",[]) or not isinstance(item.get("id"),int):
        return None
    imdb = external_id(kind,item["id"])
    title = item.get("title" if kind=="movie" else "name")
    if not imdb or not title:
        return None
    out = {"id":imdb,"type":"movie" if kind=="movie" else "series","name":title,
           "description":item.get("overview") or "",
           "releaseInfo":str(item.get("release_date" if kind=="movie" else "first_air_date") or "")[:4],
           "genres":[GENRE_NAMES[g] for g in item.get("genre_ids",[]) if g in GENRE_NAMES]}
    for field, source, size in (("poster","poster_path","w500"),("background","backdrop_path","w780")):
        value=item.get(source)
        if isinstance(value,str) and re.fullmatch(r"/[A-Za-z0-9_.-]+\.(?:jpg|png|webp)",value):
            out[field]=IMG+size+value
    return out

@lru_cache(maxsize=128)
def search(kind, query):
    if not enabled():
        return ()
    t = "movie" if kind=="movie" else "tv"
    filters = intent(query,kind)
    params={"language":filters["language"],"include_adult":"false"}
    year_field="primary_release_year" if t=="movie" else "first_air_date_year"
    if filters["year"]:
        params[year_field]=filters["year"]
    candidates=[]
    if len(query.split())<=8:
        candidates.extend(request("/search/"+t,query=query,**params).get("results",[])[:12])
    discover=dict(params)
    if filters["genres"]:
        discover["with_genres"]=",".join(map(str,filters["genres"]))
    if filters["original_language"]:
        discover["with_original_language"]=filters["original_language"]
    if filters["country"]:
        discover["with_origin_country"]=filters["country"]
    if filters["actor"] and t=="movie":
        people=request("/search/person",query=filters["actor"],language=filters["language"],include_adult="false").get("results",[])
        if people and people[0].get("id"):
            discover["with_cast"]=people[0]["id"]
    if filters["latest"]:
        discover["sort_by"]="primary_release_date.desc" if t=="movie" else "first_air_date.desc"
        discover["primary_release_date.lte" if t=="movie" else "first_air_date.lte"]=date.today().isoformat()
        discover["vote_count.gte"]=5
    if len(discover)>len(params) or filters["year"]:
        discover["without_genres"]="16"
        candidates.extend(request("/discover/"+t,**discover).get("results",[])[:12])
    unique={}
    for row in candidates:
        if isinstance(row,dict) and type(row.get("id")) is int:
            unique.setdefault(row["id"],row)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return tuple(m for m in pool.map(lambda row:preview(t,row),list(unique.values())[:16]) if m)
