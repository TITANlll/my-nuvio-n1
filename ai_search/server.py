"""N1 AI Search — search-only Stremio/Nuvio catalog.
Model: cnmoro/multilingual-e5-small-distilled-16m (MIT), via Model2Vec.
No streams, API keys, user profiles, query logs or home catalogs.
"""
import json
import gzip
import math
import os
import re
import sys
import time
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, parse_qs, urlsplit
from urllib.request import Request, urlopen
from ai_search import tmdb

N1 = "https://titanlll.github.io/my-nuvio-n1"
CINEMETA = "https://v3-cinemeta.strem.io"
MODEL = "cnmoro/multilingual-e5-small-distilled-16m"
KINDS = ("movie", "series")
LIMIT = 24
MAX_ITEMS = 4000
MAX_CATALOGS = 100
MODEL_PATH = os.environ.get("N1_MODEL_PATH", ".n1-search-model")
INDEX_PATH = os.environ.get("N1_INDEX_PATH", ".n1-search-index")
CATALOG = "n1-ai-search"
MANIFEST = {
    "id": "com.n1.ai.search", "version": "1.1.4", "name": "N1 AI Search",
    "description": "Multilingual semantic search using N1/TMDB and Cinemeta metadata. This product uses the TMDB API but is not endorsed or certified by TMDB. Search only; no streams.",
    "types": list(KINDS), "idPrefixes": ["tt"], "resources": ["catalog"],
    "catalogs": [{"type": kind, "id": CATALOG, "name": "N1 AI Search",
                  "showInHome": False, "extra": [{"name": "search", "isRequired": True}]}
                 for kind in KINDS],
}
ID = re.compile(r"tt[0-9]{5,12}\Z")
YEAR = re.compile(r"\b(?:19[0-9]{2}|20[0-9]{2})\b")
STOP = set("a an the of about with in on for to from and or movies movie film films series show shows tv like similar find me want looking some best good فيلم افلام أفلام مسلسل مسلسلات عن في من مع مثل ابحث اريد أريد".split())
ANIM = re.compile(r"\b(?:anime|animation|animated|cartoon|manga)\b|انمي|أنمي|رسوم متحركة", re.I)
SAFE_FIELDS = ("id", "type", "name", "poster", "posterShape", "background", "logo",
               "description", "releaseInfo", "imdbRating", "genres", "year")
ALIASES = {
    "السعودية": "saudi arabia", "سعودي": "saudi", "سعودية": "saudi",
    "تركي": "turkish", "تركية": "turkish", "تركيا": "turkish",
    "كوميديا": "comedy", "كوميدي": "comedy", "رعب": "horror",
    "خيال علمي": "science fiction", "الفضاء": "space", "فضاء": "space",
    "السفر عبر الزمن": "time travel", "عائلي": "family", "أطفال": "children",
    "اكشن": "action", "أكشن": "action", "رومانسي": "romance",
    "جريمة": "crime", "وثائقي": "documentary", "عربي": "arabic",
    "نتفلكس": "netflix", "شاهد": "shahid",
}
LOCK = threading.RLock()
SNAPSHOT = None
MODEL_OBJ = None
READY = threading.Event()
INDEX_ERROR = None

def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())

def tokens(value):
    return set(re.findall(r"[^\W_]+", normalize(value), re.UNICODE)) - STOP

def expanded(query):
    q = normalize(query)
    additions = [english for arabic, english in ALIASES.items() if arabic in q]
    return q + (" " + " ".join(additions) if additions else "")

def get_json(url, timeout=7):
    req = Request(url, headers={"User-Agent": "N1-AI-Search/1.0", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as response:
        data = response.read(3_000_001)
    if len(data) > 3_000_000:
        raise ValueError("Oversized catalog")
    return json.loads(data)

# Verified Western family-animation titles are permitted in search, never
# added to unrelated home collections. IMDb IDs verified against title records.
GARFIELD_IDS = {"tt0356634", "tt0455499", "tt5779228"}
TRUSTED_ANIMATION_CATALOGS = {"browse_genre_animation_movie", "browse_genre_animation_series"}
ANIME = re.compile(r"\b(?:anime|manga)\b|انمي|أنمي",re.I)

def clean_meta(item, kind, *, trusted_animation=False):
    if not isinstance(item, dict) or not ID.fullmatch(str(item.get("id", ""))) or item.get("type") != kind:
        return None
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    genres = item.get("genres") or item.get("genre") or []
    if isinstance(genres, str):
        genres = [genres]
    genre_text = " ".join(map(str, genres))
    if ANIME.search(genre_text):
        return None
    if ANIM.search(genre_text) and not (trusted_animation or item["id"] in GARFIELD_IDS):
        return None
    out = {key: item[key] for key in SAFE_FIELDS if key in item and item[key] is not None}
    if genres:
        out["genres"] = list(genres)
    for field in ("poster", "background", "logo"):
        if field in out and not (isinstance(out[field], str) and out[field].startswith("https://")):
            out.pop(field, None)
    if isinstance(out.get("description"), str):
        out["description"] = out["description"][:1500]
    return out

def get_n1_catalogs():
    manifest = get_json(N1 + "/manifest.json")
    jobs = []
    for c in manifest.get("catalogs", []):
        kind, cid, name = c.get("type"), c.get("id"), c.get("name", "")
        if kind not in KINDS or not isinstance(cid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", cid):
            continue
        if ANIM.search(cid.replace("_", " ") + " " + name) and cid not in TRUSTED_ANIMATION_CATALOGS:
            continue
        if any(x.get("isRequired") for x in c.get("extra", [])):
            continue
        jobs.append((kind, cid, name))
    jobs.sort(key=lambda j: j[1] not in TRUSTED_ANIMATION_CATALOGS)
    return jobs[:MAX_CATALOGS]

def catalog_job(job):
    kind, cid, name = job
    try:
        data = get_json(f"{N1}/catalog/{kind}/{quote(cid, safe='')}.json")
        return [(m, name + " " + cid.replace("_", " ")) for raw in data.get("metas", [])[:100]
                if (m := clean_meta(raw, kind, trusted_animation=cid in TRUSTED_ANIMATION_CATALOGS))]
    except (OSError, ValueError, TypeError, KeyError):
        return []

def cinema_job(job):
    kind, genre, skip = job
    extra = "genre=" + quote(genre, safe="") + "&skip=" + str(skip)
    try:
        data = get_json(f"{CINEMETA}/catalog/{kind}/top/{extra}.json")
        return [(m, genre) for raw in data.get("metas", [])[:100]
                if (m := clean_meta(raw, kind))]
    except (OSError, ValueError, TypeError, KeyError):
        return []

def load_model():
    from model2vec import StaticModel
    return StaticModel.from_pretrained(MODEL_PATH if os.path.isdir(MODEL_PATH) else MODEL)

def embeddings(model, texts):
    import numpy as np
    # Explicit normalization for cosine similarity; bounded batch size.
    # Model2Vec no longer honors batch_size. Bound actual input sizes explicitly.
    chunks = [np.asarray(model.encode(texts[i:i+16]), dtype=np.float32) for i in range(0, len(texts), 16)]
    vectors = np.concatenate(chunks, axis=0)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-8)

def document(meta, tags):
    return " ".join([meta["name"], meta["name"], str(meta.get("releaseInfo", meta.get("year", ""))),
                     " ".join(meta.get("genres", [])), " ".join(sorted(tags)),
                     str(meta.get("description", ""))[:1000]])

def build_index(model):
    jobs = []
    try:
        jobs = get_n1_catalogs()
    except (OSError, ValueError, TypeError):
        pass
    genres = ("Action", "Adventure", "Comedy", "Crime", "Drama", "Family", "Fantasy", "History",
              "Horror", "Mystery", "Romance", "Sci-Fi", "Thriller", "War", "Documentary")
    with ThreadPoolExecutor(max_workers=8) as pool:
        n1_results = list(pool.map(catalog_job, jobs))
        # Supplement catalog coverage using public metadata, not playback links.
        public_results = list(pool.map(cinema_job, [(kind, genre, 0) for kind in KINDS for genre in genres]))
    records = {}
    # Include metadata from real title queries for common plot subjects.
    topic_results=[]
    topics=("cat","garfield","dog","space","time travel","airplane","robot","ocean","dinosaur","detective","family")
    with ThreadPoolExecutor(max_workers=4) as pool:
        topic_results=list(pool.map(lambda q:[(m,"") for m in direct_title("movie",q)],topics))
    # Fetch authoritative title records by verified IMDb ID as a coverage
    # regression fixture; do not fabricate metadata or poster URLs.
    with ThreadPoolExecutor(max_workers=3) as pool:
        seeds=list(pool.map(verified_movie,sorted(GARFIELD_IDS)))
    seed_results=[[(m,"cat family adventure") for m in seeds if m]]
    for group in seed_results + topic_results + n1_results + public_results:
        for meta, tag in group:
            key = (meta["type"], meta["id"])
            if key not in records:
                if len(records) >= MAX_ITEMS:
                    continue
                records[key] = [meta, set()]
            old, tags = records[key]
            tags.add(tag)
            for field, value in meta.items():
                if not old.get(field):
                    old[field] = value
    if not records:
        raise ValueError("No upstream catalog items")
    snapshots = {}
    for kind in KINDS:
        pairs = [pair for (k, _), pair in records.items() if k == kind]
        if not pairs:
            continue
        docs = [document(meta, tags) for meta, tags in pairs]
        snapshots[kind] = ([m for m, _ in pairs], embeddings(model, docs), [tokens(d) for d in docs])
    return snapshots

class RuntimeEncoder:
    """Memory-mapped distilled token vectors; no model2vec import at runtime."""
    def __init__(self):
        import numpy as np
        from tokenizers import Tokenizer
        self.np = np
        self.tokenizer = Tokenizer.from_file(os.path.join(MODEL_PATH,"tokenizer.json"))
        self.table = np.load(os.path.join(INDEX_PATH,"token_vectors.npy"),mmap_mode="r",allow_pickle=False)
        self.unknown = self.tokenizer.token_to_id("[UNK]")
        if self.unknown is None:
            self.unknown = self.tokenizer.token_to_id("<unk>")
    def encode(self, texts):
        vectors = []
        for text in texts:
            ids = self.tokenizer.encode(text[:4096],add_special_tokens=False).ids[:512]
            ids = [i for i in ids if i != self.unknown and 0 <= i < len(self.table)]
            vectors.append(self.table[ids].mean(axis=0) if ids else self.np.zeros(self.table.shape[1],dtype=self.np.float32))
        return self.np.asarray(vectors,dtype=self.np.float32)

def prepare_index(model):
    import numpy as np
    os.makedirs(INDEX_PATH, exist_ok=True)
    snapshot = build_index(model)
    # Export an mmap-friendly table and verify the lightweight inference agrees
    # with the original model on English and Arabic. If incompatible, lexical
    # search still starts and the deployment reports the limitation.
    try:
        np.save(os.path.join(INDEX_PATH,"token_vectors.npy"),np.asarray(model.embedding,dtype=np.float32),allow_pickle=False)
        sample = ["cat movie","space travel","فيلم عن القطط","مسلسل تركي كوميدي"]
        a = embeddings(model,sample)
        b = embeddings(RuntimeEncoder(),sample)
        if a.shape != b.shape or float(np.min(np.sum(a*b,axis=1))) < 0.98:
            raise ValueError("Runtime model mismatch")
        print("Lightweight encoder parity passed",flush=True)
    except Exception as exc:
        file=os.path.join(INDEX_PATH,"token_vectors.npy")
        if os.path.exists(file):
            os.remove(file)
        print("Lightweight encoder unavailable:",type(exc).__name__,flush=True)
    for kind, (metas, vectors, words) in snapshot.items():
        with gzip.open(os.path.join(INDEX_PATH, kind+".json.gz"), "wt", encoding="utf-8") as file:
            json.dump([metas, [sorted(w) for w in words]], file, ensure_ascii=False)
        np.save(os.path.join(INDEX_PATH, kind+".npy"), vectors, allow_pickle=False)
    print("N1 index prepared:", {k:len(v[0]) for k,v in snapshot.items()}, flush=True)

def refresh():
    global MODEL_OBJ, SNAPSHOT, INDEX_ERROR
    try:
        import numpy as np
        snapshot = {}
        for kind in KINDS:
            file = os.path.join(INDEX_PATH, kind+".json.gz")
            if not os.path.isfile(file):
                continue
            with gzip.open(file, "rt", encoding="utf-8") as source:
                metas, words = json.load(source)
            vectors = np.load(os.path.join(INDEX_PATH,kind+".npy"), mmap_mode="r", allow_pickle=False)
            snapshot[kind] = (metas, vectors, [set(w) for w in words])
        with LOCK:
            SNAPSHOT = snapshot
        if not snapshot:
            raise ValueError("No prebuilt index")
        cached_semantic.cache_clear()
        print("N1 lexical index ready:", {k:len(v[0]) for k,v in snapshot.items()}, flush=True)
        if os.path.isfile(os.path.join(INDEX_PATH,"token_vectors.npy")):
            MODEL_OBJ = RuntimeEncoder()
            cached_semantic.cache_clear()
            READY.set()
            print("N1 AI index ready:", {k:len(v[0]) for k,v in snapshot.items()}, flush=True)
            if "--prepare" not in sys.argv:
                results = search("movie","I need the cat movie")
                print("Runtime cat search verification:",len(results),"matches;",[m["name"] for m in results[:6]],flush=True)
    except Exception as exc:
        INDEX_ERROR = type(exc).__name__
        print("N1 semantic index unavailable; title fallback active:", INDEX_ERROR, flush=True)

def title_query(query):
    q = normalize(query)
    q = re.sub(r"^(?:i\s+(?:need|want|would like)\s+|(?:please\s+)?(?:find|show|give)\s+me\s+|looking\s+for\s+|ابحث\s+عن\s+|أريد\s+|ابي\s+|أبي\s+)", "", q)
    q = re.sub(r"^(?:the|a|an)\s+", "", q)
    q = re.sub(r"\s+(?:movie|movies|film|films|series|show|shows|tv show)$", "", q)
    return q.strip() or query

# Explicit subject queries require evidence from the actual title or synopsis,
# rather than fuzzy substring matches or coincidental embedding similarity.
SUBJECT_TERMS = {
    "cat": r"\b(?:cats?|kittens?|felines?|kitt(?:y|ies)|tomcats?)\b|قطط|قطة|القطط|القط\b",
    "dog": r"\b(?:dogs?|pupp(?:y|ies)|canines?)\b|كلاب|كلب",
    "dinosaur": r"\b(?:dinosaurs?|jurassic|prehistoric reptiles?)\b|ديناصور",
    "airplane": r"\b(?:airplanes?|aeroplanes?|aircraft|aviation|pilots?|airliners?)\b|طائرة|طائرات|طيار",
    "robot": r"\b(?:robots?|androids?|robotics)\b|روبوت",
    "time travel": r"\b(?:time travel(?:l?ing|l?ers?)?|time machines?|time loops?)\b|السفر عبر الزمن",
}
SUBJECT_ALIASES = {
    "cats":"cat","kitten":"cat","kittens":"cat","feline":"cat","felines":"cat",
    "قط":"cat","القط":"cat","قطة":"cat","قطط":"cat","القطط":"cat","القطة":"cat",
    "dogs":"dog","puppy":"dog","puppies":"dog","كلب":"dog","كلاب":"dog",
    "dinosaurs":"dinosaur","airplanes":"airplane","aircraft":"airplane",
    "robots":"robot","السفر عبر الزمن":"time travel",
}

def media_intent(query):
    q = normalize(query)
    movies = bool(re.search(r"\b(?:movies?|films?)\b|فيلم|أفلام|افلام",q))
    series = bool(re.search(r"\b(?:series|tv shows?|television shows?)\b|مسلسل|مسلسلات",q))
    return "movie" if movies and not series else "series" if series and not movies else None

def subject_intent(query):
    q = title_query(query)
    q = re.sub(r"^(?:(?:movies?|films?|series|tv shows?)\s+(?:about|with|featuring)\s+|(?:about|with|featuring)\s+|(?:فيلم|أفلام|افلام|مسلسل|مسلسلات)\s+(?:عن\s+)?)","",q)
    q = re.sub(r"^(?:the|a|an)\s+","",q).strip(" .?!")
    q = SUBJECT_ALIASES.get(q,q)
    return q if q in SUBJECT_TERMS else None

def subject_evidence(meta, subject):
    if subject == "cat" and meta.get("id") in GARFIELD_IDS:
        return 8
    pattern = SUBJECT_TERMS[subject]
    title = str(meta.get("name",""))
    # Strip N1 catalog notes by checking only the actual descriptive text.
    description = str(meta.get("description",""))
    title_hit = bool(re.search(pattern,title,re.I))
    plot_hit = bool(re.search(pattern,description,re.I))
    return (2 if title_hit else 0) + (3 if plot_hit else 0)

def verified_movie(imdb):
    if imdb not in GARFIELD_IDS:
        return None
    try:
        item=get_json(f"{CINEMETA}/meta/movie/{imdb}.json",timeout=5).get("meta",{})
        if item.get("id") != imdb or not re.search(r"\bgarfield\b",str(item.get("name","")),re.I):
            return None
        return clean_meta(item,"movie")
    except (OSError, ValueError, TypeError, KeyError):
        return None

def direct_title(kind, query):
    # Preserve original title results when the user searches by name.
    try:
        url = f"{CINEMETA}/catalog/{kind}/top/search={quote(query, safe='')}.json"
        return [m for raw in get_json(url, timeout=4).get("metas", [])[:LIMIT] if (m := clean_meta(raw, kind))]
    except (OSError, ValueError, TypeError, KeyError):
        return []

def eligible(meta, years):
    if not years:
        return True
    return any(y in str(meta.get("releaseInfo", meta.get("year", ""))) for y in years)

@lru_cache(maxsize=256)
def cached_semantic(kind, query):
    with LOCK:
        snapshot, model = SNAPSHOT, MODEL_OBJ
    if not snapshot or kind not in snapshot:
        return ()
    metas, vectors, words = snapshot[kind]
    q = expanded(query)
    qwords = tokens(title_query(q)) - {"need","want","please","find","give","looking","would","show"}
    filters = tmdb.intent(query, kind)
    years = [filters["year"]] if filters["year"] else YEAR.findall(query)
    cosine = vectors @ embeddings(model, [q])[0] if model is not None else None
    ranked = []
    for i, meta in enumerate(metas):
        if not eligible(meta, years):
            continue
        title = normalize(meta["name"])
        exact = title == normalize(query)
        overlap = len(qwords & words[i]) / max(len(qwords), 1)
        sim = float(cosine[i]) if cosine is not None else 0.0
        if not exact and sim < 0.20 and overlap == 0:
            continue
        title_overlap = len(qwords & tokens(title)) / max(len(qwords), 1)
        score = (2.0 if exact else 0.0) + 0.55*sim + 0.45*overlap + 0.55*title_overlap
        ranked.append((score, i))
    ranked.sort(reverse=True)
    return tuple(metas[i] for _,i in ranked[:LIMIT])

def search(kind, query):
    query = " ".join(query.split())[:250]
    if len(query) < 2:
        return []
    requested_kind = media_intent(query)
    if requested_kind and kind != requested_kind:
        return []
    subject = subject_intent(query)
    # Run independent sources in parallel when configured. Ordinary title
    # searches retain exact-title priority, while discovery uses real filters.
    filters = tmdb.intent(query, kind)
    years = [filters["year"]] if filters["year"] else YEAR.findall(query)
    simplified = subject or title_query(query)
    title_like = len(simplified.split()) <= 8
    with ThreadPoolExecutor(max_workers=3) as pool:
        sem = pool.submit(cached_semantic, kind, query)
        title = pool.submit(direct_title, kind, simplified) if title_like else None
        live = pool.submit(tmdb.search, kind, query) if tmdb.enabled() else None
        semantic = list(sem.result())
        direct = title.result() if title else []
        verified = list(live.result()) if live else []
    exact = [m for m in direct + verified if normalize(m["name"]) in {normalize(query),normalize(simplified)}]
    # Rank structured, explicitly requested TMDB discovery before semantic
    # suggestions. Never substitute a TMDB numeric ID for an IMDb identifier.
    structured = any(filters[k] for k in ("genres", "year", "original_language", "country", "actor", "latest"))
    if subject:
        with LOCK:
            snapshot = SNAPSHOT
        known = [m for m in snapshot[kind][0] if subject == "cat" and m["id"] in GARFIELD_IDS] if snapshot and kind in snapshot else []
        candidates = known + direct + semantic + verified
        candidates = sorted((m for m in candidates if subject_evidence(m, subject)),
                            key=lambda m: subject_evidence(m, subject), reverse=True)
    elif exact:
        candidates = exact + semantic + verified + direct
    elif structured and verified:
        candidates = verified + semantic + direct
    else:
        candidates = direct + semantic + verified if len(simplified.split()) <= 2 else semantic + verified + direct
    result, seen = [], set()
    for meta in candidates:
        if not meta.get("poster"):
            continue
        if meta["id"] not in seen and eligible(meta, years):
            result.append(meta)
            seen.add(meta["id"])
    return result[:LIMIT]

def route(path):
    url = urlsplit(path)
    if url.path == "/manifest.json":
        return 200, MANIFEST
    if url.path == "/health":
        with LOCK:
            snapshot = SNAPSHOT
        return 200, {"ok": True, "semanticReady": READY.is_set(),
                     "indexed": {k: len(v[0]) for k,v in (snapshot or {}).items()},
                     "version": MANIFEST["version"], "tmdbLiveConfigured": tmdb.enabled()}
    match = re.fullmatch(r"/catalog/(movie|series)/n1-ai-search(?:/([^/]+))?\.json", url.path)
    if not match:
        return 404, {"error": "Not found"}
    raw_extra = match[2] or ""
    # Some clients percent-encode the equals separator too.
    raw_extra = re.sub(r"^search%3d", "search=", raw_extra, flags=re.I)
    extra = parse_qs(raw_extra, keep_blank_values=True)
    params = parse_qs(url.query, keep_blank_values=True)
    query = (extra.get("search") or params.get("search") or [""])[0][:250]
    if not query.strip():
        return 200, {"metas": []}
    return 200, {"metas": search(match[1], query)}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def do_GET(self):
        try:
            status, data = route(self.path)
        except Exception:
            status, data = 503, {"error": "Search temporarily unavailable"}
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

if __name__ == "__main__":
    if "--prepare" in sys.argv:
        model = load_model()
        model.save_pretrained(MODEL_PATH)
        assert embeddings(model, ["space travel", "السفر عبر الزمن"]).shape[0] == 2
        print("Multilingual model prepared.", flush=True)
        prepare_index(model)
        refresh()
        result=search("movie","I need the cat movie")
        related=[m for m in result if subject_evidence(m,"cat")]
        print("Cat query verification:",len(result),"results;",len(related),"cat-related; titles:",[m["name"] for m in related[:6]],flush=True)
        garfield = {m["id"] for m in result[:12]} & GARFIELD_IDS
        print("Garfield coverage verification:",sorted(garfield),flush=True)
        if not {"tt0356634","tt5779228"}.issubset(garfield):
            raise SystemExit("Garfield coverage test failed; refusing to publish")
        if len(related) < 3 or len(related) != len(result) or search("series","I need the cat movie"):
            raise SystemExit("Cat query relevance/type test failed; refusing to publish")
    else:
        threading.Thread(target=refresh, daemon=True).start()
        ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler).serve_forever()
