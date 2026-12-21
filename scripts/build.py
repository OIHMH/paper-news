"""Daily paper newspaper builder.

Fetches recent works for the tracked authors (and their frequent co-authors)
from OpenAlex, filters them against the research keywords, keeps a small
JSON store of what has already been published, and writes a static
newspaper page to docs/ for GitHub Pages.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
DOCS = ROOT / "docs"

API = "https://api.openalex.org"
API_KEY = os.environ.get("OPENALEX_API_KEY", "").strip()
KST = dt.timezone(dt.timedelta(hours=9))
TODAY = dt.datetime.now(KST).date()

LOOKBACK_DAYS = 30          # publication-date window for "new" papers
ARCHIVE_DAYS = 30           # how long items stay on the "recent" list
COAUTHOR_YEARS = 3          # co-author graph built from this many years
COAUTHORS_PER_SEED = 4      # frequent co-authors added per tracked author
COAUTHOR_MIN_PAPERS = 3     # a co-author must share at least this many papers
CACHE_DAYS = 7              # rebuild co-author / classics cache weekly
WORK_FIELDS = ",".join([
    "id", "doi", "display_name", "publication_date", "authorships",
    "primary_location", "abstract_inverted_index", "cited_by_count", "type",
])

SECTIONS = [
    ("headline", "오늘의 헤드라인", "핵심 저자(A 그룹)의 새 논문"),
    ("tracked", "관심 저자 소식", "B·C 그룹 저자의 새 논문 중 연구주제와 맞는 것"),
    ("hop", "한두 다리 건너", "추적 저자의 단골 공저자가 낸 관련 논문"),
    ("radar", "주제 레이더", "저자와 무관하게 핵심 키워드로 잡힌 새 논문"),
]


# ---------------------------------------------------------------- OpenAlex

def api_get(path: str, params: dict) -> dict:
    params = dict(params)
    if API_KEY:
        params["api_key"] = API_KEY
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paper-news/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            body = err.read()[:500].decode("utf-8", "replace")
            raise RuntimeError(f"OpenAlex {err.code} for {path}: {body}") from None
        except urllib.error.URLError:
            if attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            raise
    raise RuntimeError("unreachable")


def fetch_works(filters: list[str], sort: str = "publication_date:desc",
                per_page: int = 100, pages: int = 1, search: str | None = None) -> list[dict]:
    out: list[dict] = []
    for page in range(1, pages + 1):
        params = {
            "filter": ",".join(filters),
            "sort": sort,
            "per-page": per_page,
            "select": WORK_FIELDS,
            "page": page,
        }
        if search:
            params["search"] = search
        data = api_get("works", params)
        results = data.get("results", [])
        out.extend(results)
        if len(results) < per_page:
            break
    return out


def chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def short_id(openalex_id: str | None) -> str:
    return (openalex_id or "").rsplit("/", 1)[-1]


# ---------------------------------------------------------------- text + scoring

SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻₀₁₂₃₄₅₆₇₈₉", "0123456789+-0123456789")


def normalize(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    text = unicodedata.normalize("NFKC", text.translate(SUP))
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return text.lower()


def abstract_text(inv: dict | None) -> str:
    if not inv:
        return ""
    pos: dict[int, str] = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def compile_keywords(words: list[str]) -> list[tuple[str, re.Pattern]]:
    pats = []
    for raw in words:
        kw = normalize(str(raw)).strip()
        prefix = kw.endswith("*")
        kw = kw.rstrip("*")
        start = r"\b" if kw[:1].isalnum() else ""
        if prefix:
            end = ""
        elif kw[-1:].isalnum():
            end = r"(?:s|es)?\b"
        else:
            end = ""
        pats.append((kw, re.compile(start + re.escape(kw) + end)))
    return pats


class Scorer:
    def __init__(self, cfg: dict):
        self.core = compile_keywords(cfg.get("core", []))
        self.material = compile_keywords(cfg.get("material", []))
        self.application = compile_keywords(cfg.get("application", []))

    def score(self, text: str) -> tuple[int, int, list[str]]:
        t = normalize(text)
        hits: list[str] = []
        core = 0
        total = 0
        for kw, pat in self.core:
            if pat.search(t) and kw not in hits:
                core += 1
                total += 3
                hits.append(kw)
        for group in (self.material, self.application):
            for kw, pat in group:
                if pat.search(t) and kw not in hits:
                    total += 1
                    hits.append(kw)
        return total, core, hits


# ---------------------------------------------------------------- store

def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def cache_fresh(cache: dict) -> bool:
    built = cache.get("built")
    if not built:
        return False
    return (TODAY - dt.date.fromisoformat(built)).days < CACHE_DAYS


# ---------------------------------------------------------------- pipeline

def to_item(work: dict, seed_names: dict[str, str], scorer: Scorer) -> dict:
    abstract = abstract_text(work.get("abstract_inverted_index"))
    title = work.get("display_name") or "(제목 없음)"
    score, core, hits = scorer.score(title + " " + abstract)
    loc = work.get("primary_location") or {}
    source = (loc.get("source") or {}).get("display_name") or ""
    authors = []
    for a in work.get("authorships", []):
        aid = short_id(a["author"].get("id"))
        authors.append({"name": a["author"].get("display_name") or "",
                        "tracked": aid in seed_names})
    doi = work.get("doi") or ""
    link = doi if doi else (loc.get("landing_page_url") or work.get("id"))
    return {
        "id": short_id(work["id"]),
        "title": title,
        "date": work.get("publication_date") or "",
        "journal": source,
        "authors": authors,
        "abstract": abstract,
        "link": link,
        "score": score,
        "core": core,
        "hits": hits,
        "type": work.get("type") or "",
    }


def build_coauthors(authors: list[dict], seed_ids: set[str]) -> dict:
    since = (TODAY - dt.timedelta(days=365 * COAUTHOR_YEARS)).isoformat()
    result = {}
    for a in authors:
        ids = "|".join(a["openalex"])
        works = fetch_works([f"author.id:{ids}", f"from_publication_date:{since}"],
                            per_page=200, pages=2)
        counts: Counter = Counter()
        names: dict[str, str] = {}
        for w in works:
            for au in w.get("authorships", []):
                aid = short_id(au["author"].get("id"))
                if not aid or aid in seed_ids:
                    continue
                counts[aid] += 1
                names[aid] = au["author"].get("display_name") or aid
        top = [(aid, n) for aid, n in counts.most_common(COAUTHORS_PER_SEED)
               if n >= COAUTHOR_MIN_PAPERS]
        result[a["name"]] = [{"id": aid, "name": names[aid], "shared": n} for aid, n in top]
        print(f"  coauthors of {a['name']}: {[c['name'] for c in result[a['name']]]}")
    return {"built": TODAY.isoformat(), "by_seed": result}


def build_classics(authors: list[dict], scorer: Scorer, seed_names: dict) -> dict:
    pool = []
    for a in authors:
        ids = "|".join(a["openalex"])
        works = fetch_works([f"author.id:{ids}", "type:article|review"],
                            sort="cited_by_count:desc", per_page=40)
        for w in works:
            item = to_item(w, seed_names, scorer)
            if item["core"] >= 1:
                item["cited_by"] = w.get("cited_by_count", 0)
                item["seed"] = a["name"]
                pool.append(item)
    pool.sort(key=lambda x: -x["cited_by"])
    uniq, seen = [], set()
    for it in pool:
        if it["id"] not in seen:
            seen.add(it["id"])
            uniq.append(it)
    return {"built": TODAY.isoformat(), "pool": uniq}


def main() -> int:
    if not API_KEY:
        print("warning: OPENALEX_API_KEY not set; using the keyless daily budget", file=sys.stderr)

    authors = yaml.safe_load((CONFIG / "authors.yaml").read_text(encoding="utf-8"))["authors"]
    kwcfg = yaml.safe_load((CONFIG / "keywords.yaml").read_text(encoding="utf-8"))
    scorer = Scorer(kwcfg)

    seed_names = {aid: a["name"] for a in authors for aid in a["openalex"]}
    seed_group = {aid: a["group"] for a in authors for aid in a["openalex"]}
    seed_ids = set(seed_names)

    store = load_json(DATA / "papers.json", {"items": {}})
    items: dict = store["items"]
    since = (TODAY - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    base = [f"from_publication_date:{since}", f"to_publication_date:{(TODAY + dt.timedelta(days=60)).isoformat()}",
            "type:article|review|preprint|letter"]

    fresh: dict[str, dict] = {}

    def dedupe_key(item: dict) -> str:
        return re.sub(r"[^a-z0-9]", "", normalize(item["title"]))[:120]

    known = {dedupe_key(v) for v in items.values()}
    known |= {v["link"] for v in items.values() if v.get("link")}

    def offer(item: dict, section: str, via: str = "") -> None:
        key = dedupe_key(item)
        if item["id"] in items or item["id"] in fresh or key in known or item["link"] in known:
            return
        known.add(key)
        known.add(item["link"])
        item["section"] = section
        item["via"] = via
        item["first_seen"] = TODAY.isoformat()
        fresh[item["id"]] = item

    # 1) tracked authors
    print("fetching tracked authors")
    for batch in chunks(sorted(seed_ids), 50):
        for w in fetch_works([f"author.id:{'|'.join(batch)}"] + base, pages=3, per_page=200):
            item = to_item(w, seed_names, scorer)
            ids_here = {short_id(a["author"].get("id")) for a in w.get("authorships", [])}
            groups = {seed_group[i] for i in ids_here if i in seed_group}
            via = ", ".join(sorted({seed_names[i] for i in ids_here if i in seed_names}))
            if "A" in groups:
                offer(item, "headline", via)
            elif item["score"] >= 2:
                offer(item, "tracked", via)

    # 2) one-two hops: frequent co-authors of tracked authors
    co_cache = load_json(DATA / "coauthors.json", {})
    if not cache_fresh(co_cache):
        print("rebuilding co-author cache")
        co_cache = build_coauthors(authors, seed_ids)
        save_json(DATA / "coauthors.json", co_cache)
    hop_names: dict[str, str] = {}
    for seed, lst in co_cache.get("by_seed", {}).items():
        for c in lst:
            hop_names.setdefault(c["id"], f"{c['name']} (← {seed})")
    print(f"fetching {len(hop_names)} co-authors")
    for batch in chunks(sorted(hop_names), 50):
        for w in fetch_works([f"author.id:{'|'.join(batch)}"] + base, pages=2, per_page=200):
            item = to_item(w, seed_names, scorer)
            if item["core"] < 1:
                continue
            ids_here = {short_id(a["author"].get("id")) for a in w.get("authorships", [])}
            via = "; ".join(sorted({hop_names[i] for i in ids_here if i in hop_names}))
            offer(item, "hop", via)

    # 3) topic radar
    print("topic radar")
    for q in kwcfg.get("radar_queries", []):
        for w in fetch_works(base, sort="relevance_score:desc", per_page=25, search=q):
            item = to_item(w, seed_names, scorer)
            if item["core"] >= 1:
                offer(item, "radar", f"검색어: {q}")

    # 4) classic of the day
    cl_cache = load_json(DATA / "classics.json", {})
    if not cache_fresh(cl_cache):
        print("rebuilding classics cache")
        old_featured = cl_cache.get("featured", [])
        cl_cache = build_classics(authors, scorer, seed_names)
        cl_cache["featured"] = old_featured
    featured = cl_cache.setdefault("featured", [])
    pool = cl_cache.get("pool", [])
    by_id = {c["id"]: c for c in pool}
    today_classic = next((by_id.get(f["id"]) for f in featured
                          if f["date"] == TODAY.isoformat()), None)
    if today_classic is None and pool:
        done = {f["id"] for f in featured}
        today_classic = next((c for c in pool if c["id"] not in done), None)
        if today_classic is None:          # every classic shown once: start over
            featured.clear()
            today_classic = pool[0]
        featured.append({"id": today_classic["id"], "date": TODAY.isoformat()})
    save_json(DATA / "classics.json", cl_cache)

    # store + prune
    items.update(fresh)
    cutoff = (TODAY - dt.timedelta(days=ARCHIVE_DAYS)).isoformat()
    store["items"] = {k: v for k, v in items.items() if v["first_seen"] >= cutoff}
    store["last_run"] = TODAY.isoformat()
    save_json(DATA / "papers.json", store)

    todays = [v for v in store["items"].values() if v["first_seen"] == TODAY.isoformat()]
    recent = [v for v in store["items"].values() if v["first_seen"] < TODAY.isoformat()]
    print(f"today: {len(todays)} new, recent: {len(recent)}")

    from render import render_page  # noqa: E402  (same folder)
    page = render_page(TODAY, SECTIONS, todays, recent, today_classic, authors)
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(page, encoding="utf-8")
    arch = DOCS / "archive"
    arch.mkdir(exist_ok=True)
    (arch / f"{TODAY.isoformat()}.html").write_text(page, encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
