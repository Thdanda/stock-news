"""Collect market headlines from RSS feeds and GDELT. Standard library only."""
import argparse, hashlib, html, json, re, sys, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from html.parser import HTMLParser
from urllib.robotparser import RobotFileParser
import shutil
import photos
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "data" / "archive"      # one file per day, kept forever
OUT = ROOT / "_site"                     # what gets published
IST = timezone(timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (compatible; MarketNewsBot/1.0)"
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(5_000_000)

def clean(text, limit):
    text = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(text or "")))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."

def parse_date(text):
    if not text:
        return None
    text = text.strip()
    for parse in (parsedate_to_datetime,
                  lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")),
                  lambda s: datetime.strptime(s, "%Y%m%dT%H%M%SZ")):
        try:
            d = parse(text)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass
    return None

def item(title, link, summary, published, source, region):
    title, link = clean(title, 250), (link or "").strip()
    if not title or not link.startswith(("http://", "https://")):
        return None
    now = datetime.now(timezone.utc)
    d = min(published or now, now)       # never show a time in the future
    return {"id": hashlib.sha1(link.split("#")[0].encode()).hexdigest()[:16],
            "title": title, "link": link, "summary": clean(summary, 300),
            "published": d.astimezone(IST).isoformat(timespec="seconds"),
            "source": source, "region": region}

def parse_rss(raw, source, region):
    atom = "{http://www.w3.org/2005/Atom}"
    root = ET.fromstring(raw)
    out = []
    for e in list(root.iter("item")) + list(root.iter(atom + "entry")):
        link = e.findtext("link")
        if not link:
            node = e.find(atom + "link")
            link = node.get("href") if node is not None else ""
        out.append(item(
            e.findtext("title") or e.findtext(atom + "title"), link,
            e.findtext("description") or e.findtext(atom + "summary"),
            parse_date(e.findtext("pubDate") or e.findtext(atom + "published")
                       or e.findtext(atom + "updated")),
            source, region))
    return [x for x in out if x]

def fetch_gdelt(cfg, **window):
    params = {"query": cfg["query"], "mode": "artlist", "format": "json",
              "maxrecords": 100, "sort": "datedesc", **window}
    data = json.loads(get(GDELT_URL + "?" + urllib.parse.urlencode(params)))
    out = [item(a.get("title"), a.get("url"), "", parse_date(a.get("seendate")),
                a.get("domain") or cfg["name"], cfg["region"])
           for a in data.get("articles", [])]
    return [x for x in out if x]

def day_file(day):
    return ARCHIVE / f"{day}.jsonl"

def read_day(day):
    f = day_file(day)
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l]

def title_key(x):
    return re.sub(r"\W+", "", x["title"].lower())

def save(items):
    """Merge new items into the daily files, skipping duplicates."""
    oldest = (datetime.now(IST) - timedelta(days=100)).date().isoformat()
    items = [x for x in items if x["published"][:10] >= oldest]
    cache, added = {}, 0
    for x in sorted(items, key=lambda x: x["published"]):
        day = x["published"][:10]
        d = datetime.fromisoformat(day).date()
        near = [(d + timedelta(days=n)).isoformat() for n in (-1, 0, 1)]
        for n in near:
            cache.setdefault(n, read_day(n))
        if any(o["id"] == x["id"] or title_key(o) == title_key(x)
               for n in near for o in cache[n]):
            continue
        cache[day].append(x)
        added += 1
        with day_file(day).open("a", encoding="utf-8") as f:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    return added

class Description(HTMLParser):
    """Reads the description a page publishes for link previews."""
    def __init__(self):
        super().__init__()
        self.found = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            a = dict(attrs)
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:description", "description", "twitter:description"):
                self.found.setdefault(key, a.get("content") or "")

@lru_cache(maxsize=None)
def robots(site):
    rules = RobotFileParser()
    try:
        rules.parse(get(site + "/robots.txt").decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        if e.code != 404:
            rules.disallow_all = True
        else:
            rules.allow_all = True
    except Exception:
        rules.disallow_all = True
    return rules

def describe(x):
    try:
        u = urllib.parse.urlsplit(x["link"])
        if not robots(f"{u.scheme}://{u.netloc}").can_fetch(UA, x["link"]):
            return ""
        page = Description()
        page.feed(get(x["link"])[:400_000].decode("utf-8", "replace"))
        for key in ("og:description", "description", "twitter:description"):
            text = clean(page.found.get(key), 300)
            if len(text) >= 40 and text.lower() != x["title"].lower():
                return text
    except Exception:
        pass
    return ""

def enrich(limit=150):
    """Fill missing summaries, newest first. Each story is tried only once."""
    for f in sorted(ARCHIVE.glob("*.jsonl"), reverse=True):
        if limit <= 0:
            break
        rows = read_day(f.stem)
        todo = [x for x in reversed(rows) if not x["summary"] and not x.get("tried")][:limit]
        if not todo:
            continue
        with ThreadPoolExecutor(8) as pool:
            for x, text in zip(todo, pool.map(describe, todo)):
                x["summary"], x["tried"] = text, True
        limit -= len(todo)
        f.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows),
                     encoding="utf-8")

def build(status):
    """Create the folder that GitHub Pages publishes."""
    (OUT / "data").mkdir(parents=True, exist_ok=True)
    lib = photos.library()
    shutil.copytree(photos.FOLDER, OUT / "data" / "photos", dirs_exist_ok=True)
    days = sorted((f.stem for f in ARCHIVE.glob("*.jsonl")), reverse=True)
    newest = lambda xs: sorted(xs, key=lambda x: x["published"], reverse=True)
    latest = []
    for day in days:
        latest += newest(read_day(day))
        if len(latest) >= 500:
            break
    for day in days:
        dump(f"data/{day}.json", photos.decorate(newest(read_day(day)), lib))
    dump("data/latest.json", photos.decorate(latest[:500], lib))
    dump("data/index.json", {"updated": datetime.now(IST).isoformat(timespec="seconds"),
                             "days": days, "sources": status})
    (OUT / "index.html").write_bytes((ROOT / "site" / "index.html").read_bytes())

def dump(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", type=int, default=0, help="days of old news (max 90)")
    args = ap.parse_args()
    cfg = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    items, status = [], {}

    def run(name, fn):
        try:
            got = fn()
            items.extend(got)
            status[name] = len(got)
        except Exception as e:           # one broken source must not stop the rest
            status[name] = "failed"
            print(f"WARNING {name}: {e}", file=sys.stderr)

    for s in cfg["rss"]:
        run(s["name"], lambda: parse_rss(get(s["url"]), s["name"], s["region"]))
    g = cfg.get("gdelt")
    if g:
        run(g["name"], lambda: fetch_gdelt(g, timespan="2h"))
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0)
        for n in range(1, min(args.backfill, 90) + 1):
            time.sleep(6)                # GDELT asks for about 1 request per 5s
            start = today - timedelta(days=n)
            run(f"{g['name']} {start:%Y-%m-%d}", lambda: fetch_gdelt(
                g, startdatetime=f"{start:%Y%m%d}000000",
                enddatetime=f"{start:%Y%m%d}235959"))

    print("added", save(items), "| sources:", status)
    enrich()
    build(status)
    if all(v == "failed" for v in status.values()):
        sys.exit("Every source failed")

if __name__ == "__main__":
    main()
