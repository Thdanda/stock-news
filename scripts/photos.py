"""Illustrative photos for stories, matched by topic, from Pixabay.
Photos are downloaded once into data/photos/ (Pixabay does not allow permanent hotlinking)."""
import json, os, re, sys, urllib.parse, urllib.request, zlib
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "data" / "photos"
PER_TOPIC = 10

# topic: (what to search on Pixabay, words in the news that mean this topic)
TOPICS = {
    "gold":     ("gold bars",           r"gold|silver|bullion|jewell?ery"),
    "oil":      ("oil refinery",        r"oil|crude|opec|petroleum|gas|refiner\w*"),
    "crypto":   ("bitcoin coin",        r"crypto\w*|bitcoin|ethereum"),
    "currency": ("currency banknotes",  r"rupee|dollar|forex|currenc\w+|yen|euro"),
    "bank":     ("bank building",       r"banks?|banking|rbi|fed|loans?|lender|repo|rate (cut|hike)|inflation"),
    "tech":     ("circuit board chip",  r"tech|it stocks|software|chips?|semiconductors?|ai|cyber\w*|data"),
    "auto":     ("car factory",         r"auto\w*|cars?|vehicles?|ev|motors?|tyres?"),
    "pharma":   ("medicine pills",      r"pharma\w*|drugs?|health\w*|hospitals?|vaccines?|biotech"),
    "aviation": ("airplane airport",    r"airlines?|aviation|airports?|aircraft"),
    "realty":   ("construction cranes", r"realty|real estate|housing|property|construction|cement|infra\w*"),
    "metals":   ("steel factory",       r"steel|metals?|mining|copper|alumini?um|coal"),
    "energy":   ("solar panels",        r"power|energy|solar|renewables?|electricity"),
    "retail":   ("supermarket shelves", r"retail\w*|fmcg|consumer|shopping|e-?commerce"),
    "telecom":  ("telecom tower",       r"telecom|5g|spectrum|broadband"),
    "market":   ("stock market chart",  r""),
}

def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; MarketNewsBot/1.0)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(3_000_000)

def library():
    """Return {topic: [photo, ...]}, downloading any topic that is still missing."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    index = FOLDER / "index.json"
    lib = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
    key = os.environ.get("PIXABAY_KEY", "").strip()
    if not key:
        print("No PIXABAY_KEY: no new photos downloaded", file=sys.stderr)
        return lib
    for topic, (query, _) in TOPICS.items():
        if lib.get(topic):
            continue
        try:
            params = urllib.parse.urlencode({"key": key, "q": query, "image_type": "photo",
                "orientation": "horizontal", "safesearch": "true", "per_page": PER_TOPIC})
            hits = json.loads(download("https://pixabay.com/api/?" + params))["hits"]
            photos = []
            for h in hits:
                name = f"{topic}-{int(h['id'])}.jpg"
                (FOLDER / name).write_bytes(download(h["webformatURL"]))
                photos.append({"file": name, "by": h["user"], "page": h["pageURL"]})
            if photos:
                lib[topic] = photos
        except Exception as e:      # never print the URL: it contains the key
            print(f"WARNING photos {topic}: {type(e).__name__}", file=sys.stderr)
    index.write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")
    return lib

def topic_of(story):
    for text in (story["title"], story.get("summary", "")):
        for topic, (_, words) in TOPICS.items():
            if words and re.search(rf"\b(?:{words})\b", text, re.I):
                return topic
    return "market"

def decorate(rows, lib):
    """Add a matching photo to each story. The same story always gets the same photo."""
    for x in rows:
        photos = lib.get(topic_of(x)) or lib.get("market")
        if photos:
            p = photos[zlib.crc32(x["id"].encode()) % len(photos)]
            x.update(image="photos/" + p["file"], photo_by=p["by"], photo_page=p["page"])
    return rows
