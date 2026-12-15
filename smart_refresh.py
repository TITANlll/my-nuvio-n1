"""Persistent, credential-free TMDB response cache and daily request budget."""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path
from threading import Lock, RLock
from urllib.error import HTTPError

DAY = 86400
SAUDI = timezone(timedelta(hours=3))

class BudgetExceeded(RuntimeError):
    pass

class AuthenticationFailed(RuntimeError):
    pass

class SmartRefresh:
    def __init__(self, root, budget=0, rate=0):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.budget = int(budget)
        self.rate = float(rate)
        self.configured_rate = self.rate
        if self.budget < 0 or self.rate < 0:
            raise ValueError("Invalid TMDB request limits")
        self.db = sqlite3.connect(self.root / "tmdb.sqlite3", check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS responses (
              key TEXT PRIMARY KEY, stored REAL NOT NULL, body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS usage (
              day TEXT NOT NULL, metric TEXT NOT NULL, count INTEGER NOT NULL,
              PRIMARY KEY(day, metric)
            );
        """)
        self.lock = RLock()
        self.pacer = Lock()
        self.key_locks = {}
        self.next_request = 0.
        self.blocked_until = 0.
        self.auth_failed = False

    @staticmethod
    def day():
        return datetime.now(SAUDI).date().isoformat()

    def _bump(self, metric, day=None):
        self.db.execute(
            "INSERT INTO usage VALUES(?,?,1) ON CONFLICT(day,metric) "
            "DO UPDATE SET count=count+1", (day or self.day(), metric))

    def _count(self, metric):
        row = self.db.execute("SELECT count FROM usage WHERE day=? AND metric=?",
                              (self.day(), metric)).fetchone()
        return row[0] if row else 0

    def remaining(self):
        with self.lock:
            return max(0, self.budget - self._count("requests")) if self.budget else None

    def report(self):
        with self.lock:
            metrics = dict(self.db.execute("SELECT metric,count FROM usage WHERE day=?",
                                           (self.day(),)).fetchall())
        return {"date_saudi": self.day(), "budget": self.budget or None,
                "configured_rate": self.configured_rate or None,
                "requests": metrics.get("requests", 0),
                "remaining": max(0, self.budget - metrics.get("requests", 0)) if self.budget else None,
                "cache_hits": metrics.get("cache_hits", 0),
                "http_429": metrics.get("http_429", 0),
                "metrics": metrics}

    @staticmethod
    def ttl(path, deep):
        if path.startswith("/discover/"):
            return (7 if deep else 1) * DAY
        if path.endswith("/external_ids") or path.startswith(("/find/", "/person/")):
            return 30 * DAY
        if path.endswith(("/images", "/videos", "/credits")):
            return 7 * DAY
        if path.startswith("/tv/") and ("/season/" in path or path.count("/") == 2):
            return DAY
        if path.startswith("/movie/") and path.count("/") == 2:
            return (7 if deep else 30) * DAY
        return DAY

    def _reserve(self, endpoint):
        with self.pacer:
            delay = max(self.next_request, self.blocked_until) - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            with self.lock, self.db:
                if self.auth_failed:
                    raise AuthenticationFailed("TMDB authentication rejected")
                if self.budget and self._count("requests") >= self.budget:
                    raise BudgetExceeded("Daily TMDB request budget reached")
                day = self.day()
                self._bump("requests", day)
                self._bump("endpoint:" + endpoint, day)
            self.next_request = time.monotonic() + (1 / self.rate if self.rate else 0)
            return day

    def _result(self, metric, day):
        with self.lock, self.db:
            self._bump(metric, day)

    def _backoff(self, err, attempt):
        delay = float(2 ** attempt)
        if err.headers:
            value = err.headers.get("Retry-After", "")
            try:
                delay = max(delay, float(value))
            except ValueError:
                try:
                    delay = max(delay, parsedate_to_datetime(value).timestamp() - time.time())
                except (ValueError, TypeError, OverflowError):
                    pass
        with self.pacer:
            if self.rate:
                self.rate = max(1., self.rate / 2)
            self.blocked_until = max(self.blocked_until, time.monotonic() + delay)
        # Do not wait out very long upstream limits in a scheduled build.
        if delay > 60:
            raise err

    def request(self, path, query, send, *, deep=False):
        # Do not store credentials, full authenticated URLs, or request headers.
        query = {k: v for k, v in query.items() if k.lower() not in
                 ("api_key", "access_token", "token")}
        key = hashlib.sha256(json.dumps([path, query], sort_keys=True,
                                        separators=(",", ":")).encode()).hexdigest()
        with self.lock:
            key_lock = self.key_locks.setdefault(key, Lock())
        with key_lock:
            with self.lock, self.db:
                row = self.db.execute("SELECT stored,body FROM responses WHERE key=?",
                                      (key,)).fetchone()
                if row and time.time() - row[0] < self.ttl(path, deep):
                    self._bump("cache_hits")
                    return json.loads(row[1])
            endpoint = path.strip("/").split("/")[0]
            for attempt in range(3):
                day = self._reserve(endpoint)
                try:
                    raw = send()
                except HTTPError as err:
                    self._result("http_" + str(err.code), day)
                    if err.code in (401, 403):
                        with self.lock:
                            self.auth_failed = True
                        raise AuthenticationFailed("TMDB authentication rejected") from None
                    if err.code == 429:
                        self._backoff(err, attempt)
                    elif err.code not in (408, 500, 502, 503, 504):
                        raise
                    elif attempt < 2:
                        time.sleep(2 ** attempt)
                    if attempt == 2:
                        raise
                except (OSError, IncompleteRead):
                    self._result("network_error", day)
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)
                else:
                    self._result("http_200", day)
                    value = json.loads(raw)
                    with self.lock, self.db:
                        self.db.execute("INSERT OR REPLACE INTO responses VALUES(?,?,?)",
                                        (key, time.time(), json.dumps(value, separators=(",", ":"))))
                    return value

    def close(self):
        with self.lock, self.db:
            # Bound growth while retaining enough data to warm up a cold cache.
            self.db.execute("DELETE FROM responses WHERE stored < ?", (time.time() - 45*DAY,))
            self.db.execute("DELETE FROM usage WHERE day < ?",
                            ((datetime.now(SAUDI).date()-timedelta(days=90)).isoformat(),))
        self.db.close()


def retain_genre(previous, stage, spec, detail_ids, *, overdue=False):
    """Reuse a complete, previously generated genre including its pagination and detail routes."""
    previous, stage = Path(previous), Path(stage)
    kind, ident = spec["type"], spec["id"]
    try:
        manifest = json.loads((previous/"manifest.json").read_text())
        status = json.loads((previous/"status.json").read_text())
        record = next(s for s in status["catalogs"] if s["id"] == ident and s["type"] == kind)
        source_time = record.get("source_built_utc", status["built_utc"])
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(source_time)).total_seconds()
        if not overdue and age >= 7*DAY:
            return None
        if record["status"] != "active":
            return None
        entry = next(c for c in manifest["catalogs"] if c["id"] == ident and c["type"] == kind)
        root = previous/"catalog"/kind
        first = root/(ident+".json")
        paginated = root/ident
        total = int(record["entries"])
        first_items = json.loads(first.read_text())["metas"]
        if total < 1 or len(first_items) != min(100,total):
            return None
        page_names = ["skip="+str(i)+".json" for i in range(100,total,100)]
        page_names += ["skip="+str(total)+".json"]
        rounded = ((total+99)//100)*100
        if rounded != total:
            page_names += ["skip="+str(rounded)+".json"]
        if any(not (paginated/name).is_file() for name in page_names):
            return None
        details = set()
        if ident == "browse_genre_action_movie":
            advertised = {i for resource in manifest["resources"]
                          if isinstance(resource,dict) and resource.get("name")=="meta"
                          and kind in resource.get("types",[])
                          for i in resource.get("idPrefixes",[]) if i.startswith("tt")}
            items = first_items[:]
            for name in page_names:
                items.extend(json.loads((paginated/name).read_text())["metas"])
            details = {m["id"] for m in items if m["id"] in advertised}
            if any(not (previous/"meta"/kind/(i+".json")).is_file() for i in details):
                return None
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None
    target = stage/"catalog"/kind
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(first,target/first.name)
    shutil.copytree(paginated,target/ident,dirs_exist_ok=True)
    for item in details-detail_ids[kind]:
        meta = stage/"meta"/kind/(item+".json")
        meta.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(previous/"meta"/kind/meta.name,meta)
        detail_ids[kind].add(item)
    return entry, dict(record, source_built_utc=source_time,
                       refresh_state="budget_deferred" if overdue else "retained_weekly")


def snapshot(root, source):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    target=root/"previous"
    temp=root/"previous.new"
    old=root/"previous.old"
    if temp.exists():
        shutil.rmtree(temp)
    shutil.copytree(source,temp)
    if old.exists():
        shutil.rmtree(old)
    if target.exists():
        target.rename(old)
    try:
        temp.rename(target)
    except Exception:
        if old.exists():
            old.rename(target)
        raise
    if old.exists():
        shutil.rmtree(old)


if __name__ == "__main__":
    root = os.environ["N1_REFRESH_STATE"]
    if len(sys.argv)>1 and sys.argv[1]=="snapshot":
        snapshot(root,sys.argv[2])
    else:
        state=SmartRefresh(root,os.getenv("TMDB_DAILY_BUDGET","0"),
                           os.getenv("TMDB_REQUESTS_PER_SECOND","0"))
        report=json.dumps(state.report(),indent=2)
        print(report)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
                f.write("## TMDB usage (Saudi calendar day)\n\n" + "\n".join(
                    f"- **{k}**: {v}" for k,v in state.report().items() if k!="metrics") + "\n")
        state.close()
