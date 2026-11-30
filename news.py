import re, html, io, requests, feedparser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup
from PIL import Image

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "ne,en;q=0.8"}
FEEDS = [("अनलाइनखबर", "https://www.onlinekhabar.com/feed", "onlinekhabar.com"),
         ("सेतोपाटी", "https://www.setopati.com/feed", "setopati.com")]
WINDOW_HOURS = 8


def _clean(t):
    return re.sub(r"\s+", " ", html.unescape(BeautifulSoup(t or "", "html.parser").get_text(" "))).strip()


def _feed_image(e):
    for m in list(e.get("media_content", [])) + list(e.get("media_thumbnail", [])):
        if m.get("url"):
            return m["url"]
    for l in e.get("links", []):
        if l.get("type", "").startswith("image") and l.get("href"):
            return l["href"]
    blob = e.get("summary", "") + "".join(c.get("value", "") for c in e.get("content", []))
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', blob)
    return m.group(1) if m else None


def _og_image(url):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        s = BeautifulSoup(r.text, "html.parser")
        t = s.find("meta", property="og:image") or s.find("meta", attrs={"name": "twitter:image"})
        return t["content"] if t and t.get("content") else None
    except Exception:
        return None


def fetch_candidates():
    """News from the last 8 hours only, and only items that have a photo."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=WINDOW_HOURS)
    items = []
    for name, url, dom in FEEDS:
        try:
            feed = feedparser.parse(requests.get(url, headers=UA, timeout=25).content)
        except Exception as ex:
            print("feed error", name, ex)
            continue
        n = 0
        for e in feed.entries:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            if not ts:
                continue
            dt = datetime(*ts[:6], tzinfo=timezone.utc)
            if dt < cutoff:
                continue
            items.append(dict(source=name, domain=dom, title=_clean(e.get("title")), link=e.get("link"),
                              summary=_clean(e.get("summary"))[:400], published=dt, image=_feed_image(e)))
            n += 1
        print(name, "fresh items:", n)
    items.sort(key=lambda x: x["published"], reverse=True)
    items = [i for i in items if i["title"]]
    # keep at most 20 per source
    keep, cnt = [], {}
    for i in items:
        cnt[i["source"]] = cnt.get(i["source"], 0) + 1
        if cnt[i["source"]] <= 20:
            keep.append(i)

    def fill(i):
        if not i["image"]:
            i["image"] = _og_image(i["link"])
        return i
    with ThreadPoolExecutor(8) as ex:
        keep = list(ex.map(fill, keep))
    keep = [i for i in keep if i["image"]]  # no photo -> no news
    print("candidates with photo:", len(keep))
    return keep


def download_photo(url, path):
    try:
        r = requests.get(url, headers=UA, timeout=25)
        if r.status_code != 200 or len(r.content) < 15000:
            return False
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        if im.width < 500 or im.height < 280:
            return False
        im.save(path, quality=95)
        return True
    except Exception:
        return False
