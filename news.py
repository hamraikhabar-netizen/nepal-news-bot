#!/usr/bin/env python3
"""Hamro Chitwan - automatic news video bot
Sources: Onlinekhabar + Setopati RSS | Topics: politics, accident, international, sports (main news only)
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
TRANSITIONS = ["fade", "circleopen", "radial", "zoomin", "dissolve", "fadeblack"]  # photo never slides here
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


FEATURE_RE = re.compile(r"कसरी|फोटो फिचर|तस्बिरमा|भिडियो|सुन्नुहोस्|हेर्नुहोस्|राशिफल|संस्मरण|अन्तर्वार्ता|सम्पादकीय|टिप्स|जान्नुहोस्|रोचक|कथा|उपाय")


def classify(it, relaxed=False):
    """Only main news: politics, accident, international, sports. Features/lifestyle/opinion are dropped.
    relaxed=True also counts keywords found in the first part of the summary (used only to fill up to 10 stories)."""
    if FEATURE_RE.search(it["title"]):
        return None
    tagtxt = " ".join(it["tags"])
    if any(sk in tagtxt for sk in SKIP_TAGS):
        return None
    for k, v in TAG_MAP.items():
        if k in tagtxt:
            return v
    summ = it["summary"][:300]
    scores = {cat: sum(2 if w in it["title"] else (1 if relaxed and w in summ else 0) for w in words)
              for cat, words in KW.items()}
    best = max(scores.values())
    if best == 0:
        return None
    for cat in ["accident", "sports", "politics", "intl"]:
        if scores[cat] == best:
            return cat


def pick_stories(items, now_utc):
    for it in items:
        it["cat"] = classify(it)
        it["relaxed"] = False
        it["tok"] = tokens(it["title"])
    if sum(1 for i in items if i["cat"]) < MAX_STORIES + 3:   # not enough main news -> relax to reach 10
        for it in items:
            if not it["cat"]:
                c = classify(it, relaxed=True)
                if c:
                    it["cat"], it["relaxed"] = c, True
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
        if it["relaxed"]:
            s -= 2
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
MONTHS = ("बैशाख|वैशाख|जेठ|असार|असाढ|साउन|श्रावण|भदौ|भाद्र|असोज|आश्विन|कात्तिक|कार्तिक|मंसिर|मङ्सिर|मंसीर|"
          "पुस|पुष|पौष|माघ|फागुन|फाल्गुन|चैत्र|चैत")
PLACES = ("काठमाडौं|काठमाण्डौं|पोखरा|विराटनगर|बिराटनगर|वीरगञ्ज|वीरगंज|बीरगञ्ज|बीरगंज|बुटवल|भैरहवा|नेपालगञ्ज|धनगढी|"
          "महेन्द्रनगर|जनकपुरधाम|जनकपुर|हेटौँडा|हेटौंडा|भरतपुर|धरान|इटहरी|दमक|बिर्तामोड|तुलसीपुर|घोराही|"
          "वीरेन्द्रनगर|बनेपा|धुलिखेल|ताप्लेजुङ|पाँचथर|इलाम|झापा|मोरङ|सुनसरी|धनकुटा|तेह्रथुम|भोजपुर|खोटाङ|सोलुखुम्बु|"
          "ओखलढुंगा|उदयपुर|सप्तरी|सिराहा|धनुषा|महोत्तरी|सर्लाही|रौतहट|बारा|पर्सा|सिन्धुली|रामेछाप|दोलखा|"
          "सिन्धुपाल्चोक|काभ्रेपलाञ्चोक|ललितपुर|भक्तपुर|नुवाकोट|रसुवा|धादिङ|मकवानपुर|चितवन|गोरखा|लमजुङ|तनहुँ|कास्की|"
          "मनाङ|मुस्ताङ|म्याग्दी|पर्वत|बागलुङ|गुल्मी|पाल्पा|नवलपरासी|रुपन्देही|कपिलवस्तु|अर्घाखाँची|प्युठान|रोल्पा|"
          "रुकुम|सल्यान|दाङ|बाँके|बर्दिया|सुर्खेत|दैलेख|जाजरकोट|डोल्पा|जुम्ला|कालिकोट|मुगु|हुम्ला|बाजुरा|बझाङ|अछाम|"
          "डोटी|कैलाली|कञ्चनपुर|डडेल्धुरा|बैतडी|दार्चुला|सेतोपाटी|अनलाइनखबर|रासस|हिमालखबर")
PLACE = r"[\u0900-\u097F]{2,20}(?:\s[\u0900-\u097F]{2,20})?"
DATE = rf"(?:\d{{1,2}}\s*(?:{MONTHS})(?:\s*गते)?|(?:{MONTHS})\s*\d{{1,2}}(?:\s*गते)?)"
SEP = r"[।–—:\-|,]"
_PLACE_RE = re.compile(rf"^\s*(?:{PLACES})(?:बाट)?\s*(?:{SEP}\s*)+")
_PLACE_AGENCY_RE = re.compile(rf"^\s*(?:{PLACES})\s*\([^()]{{2,25}
