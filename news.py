"""Onlinekhabar + Setopati bata news (photo bhayeko matra) tanne."""
import os, io, re, time, calendar, datetime as dt
import feedparser, requests
from bs4 import BeautifulSoup
from PIL import Image

NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

SOURCES = [
    {"name": "अनलाइनखबर", "feeds": ["https://www.onlinekhabar.com/feed"]},
    {"name": "सेतोपाटी", "feeds": ["https://www.setopati.com/feed", "https://www.setopati.com/rss"]},
]


def _get(url, **kw):
    return requests.get(url, headers=UA, timeout=30, **kw)


def _entry_time(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    if not t:
        return None
    return dt.datetime.fromtimestamp(calendar.timegm(t), tz=dt.timezone.utc)


def _read_feed(src):
    for url in src["feeds"]:
        try:
            r = _get(url)
            fp = feedparser.parse(r.content)
            if fp.entries:
                return fp.entries
        except Exception as ex:
            print("feed error", url, ex)
    return []


def _page_info(url):
    """article page bata og:image ra text nikalne"""
    try:
        r = _get(url)
        soup = BeautifulSoup(r.text, "html.parser")
    except Exception as ex:
        print("page error", url, ex)
        return None, ""
    img = None
    m = soup.find("meta", property="og:image")
    if m and m.get("content"):
        img = m["content"]
    paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    text = " ".join(p for p in paras if len(p) > 40)[:1800]
    return img, text


def _download_photo(url, path):
    try:
        r = _get(url)
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as ex:
        print("img error", url, ex)
        return False
    w, h = im.size
    if w < 480 or h < 270:
        return False
    # logo/watermark hatauna: tala 8%, dayan-bayan 3% crop
    im = im.crop((int(w * 0.03), 0, int(w * 0.97), int(h * 0.92)))
    im.save(path, quality=92)
    return True


def get_stories(since_utc, limit, workdir):
    os.makedirs(workdir, exist_ok=True)
    pools = []
    for src in SOURCES:
        items = []
        for e in _read_feed(src):
            t = _entry_time(e)
            if t and t >= since_utc:
                items.append((t, src["name"], e))
        items.sort(key=lambda x: x[0], reverse=True)
        pools.append(items)
        print(src["name"], "window ma news:", len(items))

    # duita source lai mix garne (round robin)
    order = []
    for i in range(max((len(p) for p in pools), default=0)):
        for p in pools:
            if i < len(p):
                order.append(p[i])

    stories, seen = [], set()
    for t, name, e in order:
        if len(stories) >= limit:
            break
        title = re.sub(r"\s+", " ", e.get("title", "")).strip()
        key = re.sub(r"\W+", "", title)[:25]
        if not title or key in seen:
            continue
        link = e.get("link")
        img, text = _page_info(link)
        if not img:
            for mc in e.get("media_content", []) or []:
                img = mc.get("url")
        if not img:
            continue
        path = os.path.join(workdir, f"photo_{len(stories):02d}.jpg")
        if not _download_photo(img, path):
            continue
        if not text:
            text = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ", strip=True)
        seen.add(key)
        stories.append({"title": title, "text": text, "source": name, "photo": path,
                        "link": link, "time": t.astimezone(NPT)})
        time.sleep(0.5)
    print("photo sahit news:", len(stories))
    return stories
