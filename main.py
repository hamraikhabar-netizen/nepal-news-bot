#!/usr/bin/env python3
"""Hamro Chitwan - automatic news video bot
Sources: Onlinekhabar + Setopati RSS | Topics: politics, accident, international, sports
Output: 1920x1080 video, posted (scheduled) to Facebook at 7 AM / 7 PM Nepal time.
"""
import asyncio, glob, html, json, os, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone

import feedparser
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H, FPS = 1920, 1080, 30
NPT = timezone(timedelta(hours=5, minutes=45))
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def env(name, default=""):
    v = os.getenv(name)
    return v.strip() if v and v.strip() else default


HOURS = float(env("MAX_AGE_HOURS", "10"))
MAX_STORIES = int(env("MAX_STORIES", "10"))
FEEDS = [u for u in env("FEEDS", "https://www.onlinekhabar.com/feed,https://www.setopati.com/feed").split(",") if u]
VOICE = env("TTS_VOICE", "ne-NP-SagarNeural")   # female: ne-NP-HemkalaNeural
VOICE_RATE = env("TTS_RATE", "+25%")
MUSIC_VOL = float(env("MUSIC_VOLUME", "0.045"))
WHOOSH_VOL = float(env("WHOOSH_VOLUME", "0.5"))
TRANSITIONS = ["smoothleft", "circleopen", "slideleft", "diagtl", "wipeleft", "horzopen", "smoothright", "radial"]
TRANS_SEC = 0.8
IMG_CROP = float(env("IMG_CROP", "0.05"))
GEMINI_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")
FB_PAGE_ID = env("FB_PAGE_ID")
FB_TOKEN = env("FB_PAGE_TOKEN")
FB_VERSION = env("FB_API_VERSION", "v24.0")
NO_POST = env("NO_POST", "0") == "1"
SLOT_OVERRIDE = env("SLOT")

WORK = "work"
os.makedirs(WORK, exist_ok=True)


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ topics
CAT_ORDER = ["politics", "accident", "intl", "sports"]
CAT_QUOTA = {"politics": 4, "accident": 2, "intl": 2, "sports": 2}

KW = {
    "politics": ["प्रधानमन्त्री", "प्रधानमन्त्रि", "मन्त्री", "मन्त्रिपरिषद", "सरकार", "संसद", "प्रतिनिधिसभा",
                 "राष्ट्रिय सभा", "कांग्रेस", "एमाले", "माओवादी", "रास्वपा", "राप्रपा", "निर्वाचन", "चुनाव",
                 "राष्ट्रपति", "उपराष्ट्रपति", "सभामुख", "सर्वोच्च", "संविधान", "विधेयक", "बजेट", "दल", "नेता",
                 "अध्यक्ष", "सांसद", "आयोग", "मन्त्रालय", "प्रदेश सरकार", "मुख्यमन्त्री", "समाजवादी", "ओली",
                 "देउवा", "प्रचण्ड", "बालेन", "स्थानीय तह"],
    "accident": ["दुर्घटना", "ट्रक", "बस ", "खसेर", "आगलागी", "आगलागि", "बाढी", "पहिरो", "भूकम्प", "मृत्यु",
                 "मृत", "घाइते", "बेपत्ता", "उद्धार", "डुबेर", "विस्फोट", "ज्यान गुमाए", "ज्यान गयो",
                 "हेलिकप्टर", "विमान दुर्घटना", "भिडन्त", "सर्पदंश", "चट्याङ"],
    "intl": ["अमेरिका", "ट्रम्प", "चीन", "भारत", "रुस", "युक्रेन", "इजरायल", "गाजा", "इरान", "पाकिस्तान",
             "बंगलादेश", "संयुक्त राष्ट्र", "युरोप", "जापान", "बेलायत", "फ्रान्स", "जर्मनी", "उत्तर कोरिया",
             "पुटिन", "जेलेन्स्की", "नेटो", "अफगानिस्तान", "साउदी", "अन्तर्राष्ट्रिय", "विश्व", "बाइडेन",
             "मोदी", "सी जिनपिङ", "लेबनान", "सिरिया", "ताइवान", "कोरिया", "श्रीलंका", "भुटान"],
    "sports": ["क्रिकेट", "फुटबल", "खेलकुद", "खेलाडी", "च्याम्पियन", "लिग", "विश्वकप", "गोल", "म्याच", "एशिया कप",
               "पदक", "टी-२०", "टी२०", "ओडीआई", "टेस्ट", "एन्फा", "रोनाल्डो", "मेस्सी", "विराट", "रोहित",
               "प्रिमियर", "चेल्सी", "लिभरपुल", "म्यानचेस्टर", "बार्सिलोना", "रियल म्याड्रिड", "टोली",
               "प्रतियोगिता", "ट्रफी", "फाइनल", "सेमिफाइनल", "ओलम्पिक", "सागखेल", "टेनिस", "भलिबल"],
}
TAG_MAP = {"राजनीति": "politics", "दुर्घटना": "accident", "अन्तर्राष्ट्रिय": "intl", "विश्व": "intl",
           "खेलकुद": "sports", "खेल": "sports", "politics": "politics", "sports": "sports", "world": "intl"}
SKIP_TAGS = ["विचार", "अन्तर्वार्ता", "मनोरञ्जन", "जीवनशैली", "स्वास्थ्य", "फोटो फिचर", "ब्लग", "रेसिपी",
             "प्रविधि", "कला", "साहित्य", "राशिफल", "फिचर"]
BOOST = ["प्रधानमन्त्री", "मृत्यु", "ज्यान गुमाए", "राष्ट्रपति", "भूकम्प", "बाढी", "पहिरो", "सर्वोच्च", "नेपाल"]


def clean(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def tokens(t):
    return {w for w in re.findall(r"[\u0900-\u097F\w]+", t) if len(w) > 2}


def jaccard(a, b):
    return len(a & b) / max(1, len(a | b))


# ------------------------------------------------------------------ fetch
def feed_image(e):
    for key in ("media_content", "media_thumbnail"):
        for m in e.get(key, []) or []:
            if m.get("url"):
                return m["url"]
    for l in e.get("links", []) or []:
        if l.get("type", "").startswith("image") and l.get("href"):
            return l["href"]
    body = ""
    if e.get("content"):
        body = e["content"][0].get("value", "")
    body += e.get("summary", "")
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', body)
    return m.group(1) if m else None


def fetch_news(now_utc):
    cutoff = now_utc - timedelta(hours=HOURS)
    items = []
    for url in FEEDS:
        try:
            r = requests.get(url, headers=UA, timeout=30)
            fp = feedparser.parse(r.content)
            src = "setopati" if "setopati" in url else "onlinekhabar" if "onlinekhabar" in url else url
            n = 0
            for e in fp.entries:
                ts = e.get("published_parsed") or e.get("updated_parsed")
                if not ts:
                    continue
                dt = datetime(*ts[:6], tzinfo=timezone.utc)
                if dt < cutoff:
                    continue
                tags = [t.get("term", "") for t in e.get("tags", []) or []]
                items.append({"title": clean(e.get("title", "")), "summary": clean(e.get("summary", "")),
                              "link": e.get("link", ""), "time": dt, "tags": tags, "src": src,
                              "img": feed_image(e)})
                n += 1
            log(f"feed ok   {url}  total={len(fp.entries)} in-window={n}")
        except Exception as ex:
            log(f"feed FAIL {url}: {ex}")
    return items


def classify(it):
    tagtxt = " ".join(it["tags"])
    if any(s in tagtxt for s in SKIP_TAGS):
        return None
    for k, v in TAG_MAP.items():
        if k in tagtxt:
            return v
    scores = {}
    for cat, words in KW.items():
        s = 0
        for w in words:
            if w in it["title"]:
                s += 2
            elif w in it["summary"][:300]:
                s += 1
        scores[cat] = s
    best = max(scores.values())
    if best == 0:
        return None
    for cat in ["accident", "sports", "politics", "intl"]:
        if scores[cat] == best:
            return cat


def pick_stories(items, now_utc):
    for it in items:
        it["cat"] = classify(it)
        it["tok"] = tokens(it["title"])
    items = [i for i in items if i["cat"] and i["title"]]

    items.sort(key=lambda i: (i["img"] is None, -i["time"].timestamp()))
    uniq = []
    for it in items:
        if any(jaccard(it["tok"], u["tok"]) > 0.6 for u in uniq):
            continue
        uniq.append(it)
    items = uniq

    for it in items:  # "famous" score: covered by both sites counts most
        s = 0.0
        for o in items:
            if o is not it and o["src"] != it["src"] and jaccard(it["tok"], o["tok"]) >= 0.3:
                s += 4
                break
        s += sum(1 for b in BOOST if b in it["title"]) * 0.7
        s += 1.0 if it["img"] else 0
        age = (now_utc - it["time"]).total_seconds() / 3600
        s += max(0, 1 - age / HOURS)
        it["score"] = s
    items.sort(key=lambda i: -i["score"])
    final = []
    for it in items:
        if any(jaccard(it["tok"], f["tok"]) >= 0.3 and f["src"] != it["src"] for f in final):
            continue
        final.append(it)
    items = final

    chosen = []
    for cat in CAT_ORDER:
        chosen += [i for i in items if i["cat"] == cat][:CAT_QUOTA[cat]]
    if len(chosen) < MAX_STORIES:
        rest = [i for i in items if i not in chosen]
        chosen += rest[:MAX_STORIES - len(chosen)]
    chosen = chosen[:MAX_STORIES]
    chosen.sort(key=lambda i: (CAT_ORDER.index(i["cat"]), -i["score"]))
    return chosen


# ------------------------------------------------------------------ text (Gemini optional)
PLACE_RE = re.compile(r"^\s*[\u0900-\u097F]{3,15}(?:\s*,\s*[\u0900-\u097F]+\s*[\u0966-\u096F\d]*\s*(?:गते)?)?\s*(?:।|–|—|:|-)\s*")


def strip_dateline(t):
    """Remove leading 'काठमाडौं,' / 'काठमाडौं, मंसिर १७ –' datelines so the anchor never reads them."""
    t = clean(t)
    t2 = PLACE_RE.sub("", t, count=1)
    return t2 if len(t2) > 20 else t


def short_headline(t, limit=60):
    """Fallback (no Gemini): keep headline complete. Use first full clause only if title is too long."""
    t = clean(t)
    if len(t) <= limit:
        return t
    for p in re.split(r"[,:–—|]", t):
        p = p.strip()
        if 18 <= len(p) <= limit:
            return p
    return t[:limit].rsplit(" ", 1)[0]


def fallback_text(it):
    summ = strip_dateline(it["summary"])
    sents = [x for x in re.split(r"(?<=[।?!])\s+", summ) if x]
    body = " ".join(sents[:3]) or clean(it["title"])
    return short_headline(it["title"]), " ".join(body.split()[:55])


def write_scripts(stories):
    if GEMINI_KEY:
        prompt = (
            "तिमी नेपाली टेलिभिजनका समाचार वाचक हौ। तलका समाचारहरूको लागि प्रत्येकको 'headline' र 'script' लेख।\n"
            "नियम: शुद्ध औपचारिक नेपाली। "
            "headline: एक लाइनमा अट्ने ४०-५० अक्षरको पूर्ण वाक्यांश, क्रियापद/निष्कर्षसहित, पढ्दा आफैँ पूरा अर्थ बुझिने; "
            "बीचमै कटेको वा अधुरो नहोस्, '...' नलेख। "
            "script: सिधै समाचारबाट सुरु गर; शीर्षक दोहोर्याउन हुँदैन; ठाउँ वा मिति (काठमाडौं, मंसिर १७ आदि) सुरुमा नलेख; "
            "३ वाक्य, ४०-५५ शब्द, तथ्य मात्र, नयाँ तथ्य नथप; फोटो/स्रोतको नाम नलेख। "
            "केवल JSON array फर्कार: [{\"headline\":\"..\",\"script\":\"..\"}, ...] उही क्रममा।\n\n"
        )
        for i, s in enumerate(stories, 1):
            prompt += f"{i}. शीर्षक: {s['title']}\n   विवरण: {s['summary'][:600]}\n"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}"
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}
        for attempt in range(3):
            try:
                r = requests.post(url, json=body, timeout=120)
                r.raise_for_status()
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                arr = json.loads(re.sub(r"^```(?:json)?|```$", "", txt.strip()).strip())
                if len(arr) == len(stories):
                    for s, a in zip(stories, arr):
                        fh, fs = fallback_text(s)
                        h = clean(a.get("headline", "")).rstrip("….")
                        s["headline"] = h if 8 <= len(h) <= 62 else fh
                        s["script"] = strip_dateline(a.get("script", "")) if a.get("script") else fs
                    log("gemini ok")
                    return
                log("gemini wrong count, retry")
            except Exception as ex:
                log(f"gemini attempt {attempt + 1} failed: {ex}")
                time.sleep(5 * (attempt + 1))
    log("using plain RSS text (no Gemini)")
    for s in stories:
        s["headline"], s["script"] = fallback_text(s)


# ------------------------------------------------------------------ graphics
def find_font(weight="ExtraBold"):
    for p in glob.glob("**/*.ttf", recursive=True) + glob.glob("**/*.TTF", recursive=True):
        n = p.lower().replace(" ", "").replace("-", "").replace("_", "")
        if "mukta" in n and weight.lower() in n and WORK not in p:
            return p
    dst = f"{WORK}/Mukta-{weight}.ttf"
    if not os.path.exists(dst):
        r = requests.get(f"https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-{weight}.ttf",
                         headers=UA, timeout=60)
        r.raise_for_status()
        open(dst, "wb").write(r.content)
    return dst


def load_logo():
    path = next((p for p in ["Logo.png", "logo.png", "LOGO.png"] if os.path.exists(p)), None)
    if not path:
        return None
    im = Image.open(path).convert("RGBA")
    if im.getchannel("A").getextrema()[0] == 255:  # no transparency: make black background transparent
        import numpy as np
        a = np.asarray(im.convert("RGB")).max(axis=2).astype("float32")
        im.putalpha(Image.fromarray(np.clip((a - 12) * 6, 0, 255).astype("uint8")))
    bbox = im.getbbox()
    return im.crop(bbox) if bbox else im


def logo_overlay(logo, width=380):
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if logo is not None:
        h = int(logo.height * width / logo.width)
        canvas.alpha_composite(logo.resize((width, h), Image.LANCZOS), (W - width - 40, 28))
    return canvas


def fit_text(draw, text, fontpath, max_w, start=52, minimum=28):
    size = start
    while size >= minimum:
        f = ImageFont.truetype(fontpath, size)
        if draw.textlength(text, font=f) <= max_w:
            return f, text
        size -= 2
    f = ImageFont.truetype(fontpath, minimum)
    while draw.textlength(text + "…", font=f) > max_w and len(text) > 5:
        text = text[:-1]
    return f, text.rstrip() + "…"


def bar_image(headline, fontpath):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    x0, x1, y0, y1 = 267, 1622, 962, 1052
    bh = y1 - y0
    grad = Image.new("RGBA", (x1 - x0, bh))
    gd = ImageDraw.Draw(grad)
    for x in range(x1 - x0):
        t = x / (x1 - x0)
        gd.line([(x, 0), (x, bh)], fill=(int(120 + 115 * min(1, t * 1.6)), int(5 + 10 * t), int(15 + 15 * t), 255))
    img.paste(grad, (x0, y0))
    d = ImageDraw.Draw(img)
    d.polygon([(x0, y0), (x0 + 236, y0), (x0 + 196, y1), (x0, y1)], fill=(244, 240, 236, 255))
    for i, c in enumerate([(226, 28, 36), (247, 148, 29), (255, 212, 0)]):
        ox = x0 + 28 + i * 44
        d.polygon([(ox, y0 + 22), (ox + 24, y0 + 22), (ox + 48, y0 + bh // 2), (ox + 24, y1 - 22),
                   (ox, y1 - 22), (ox + 24, y0 + bh // 2)], fill=c + (255,))
    tx0, tx1 = x0 + 256, x1 - 20
    f, text = fit_text(d, headline, fontpath, tx1 - tx0 - 20)
    tw = d.textlength(text, font=f)
    tx, ty = tx0 + (tx1 - tx0 - tw) / 2, y0 + bh / 2
    d.text((tx + 2, ty + 3), text, font=f, fill=(0, 0, 0, 120), anchor="lm")
    d.text((tx, ty), text, font=f, fill=(255, 255, 255, 255), anchor="lm")
    return img


def sweep_image():
    """Branded blue+red slanted panel that sweeps across the screen on every transition."""
    pw = 760
    im = Image.new("RGBA", (pw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    sl = 220

    def band(x0, x1, col):
        d.polygon([(x0 + sl, 0), (x
