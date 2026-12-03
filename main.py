#!/usr/bin/env python3
"""Hamro Chitwan - automatic news video bot
Sources: Onlinekhabar + Setopati RSS | Topics: politics, accident, international, sports (main news only)
Voice: Gemini TTS (AI Studio voice, news-anchor style) with free edge-tts as fallback.
Output: 1920x1080 video, posted (scheduled) to Facebook at 7 AM / 7 PM Nepal time.
"""
import asyncio, base64, glob, html, json, os, re, subprocess, sys, time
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
VOICE = env("TTS_VOICE", "ne-NP-SagarNeural")   # fallback voice (edge-tts); female: ne-NP-HemkalaNeural
VOICE_RATE = env("TTS_RATE", "+25%")            # fallback voice speed
MUSIC_VOL = float(env("MUSIC_VOLUME", "0.045"))
WHOOSH_VOL = float(env("WHOOSH_VOLUME", "0.5"))
TRANSITIONS = ["fade", "circleopen", "radial", "zoomin", "dissolve", "fadeblack"]  # photo never slides here
TRANS_SEC = 0.8
IMG_CROP = float(env("IMG_CROP", "0.05"))
GEMINI_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")
TTS_MODEL = env("TTS_MODEL", "gemini-3.8-flash-tts")        # Gemini voice model (AI Studio "Generate speech")
GEMINI_VOICE = env("GEMINI_VOICE", "Cruz")                  # voice name chosen in AI Studio
TTS_STYLE = env("TTS_STYLE", "Professional Nepali television news anchor: formal, authoritative and crisp, "
                             "clear pure Nepali pronunciation, brisk confident news-reading pace, no emotion")
TTS_CHUNK = int(env("TTS_CHUNK", "5"))                      # stories per Gemini voice request (free tier = few requests/day)
USE_EDGE = env("USE_EDGE", "0") == "1"                      # 1 = skip Gemini voice, use free edge-tts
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
                items.append({
                    "title": clean(e.get("title", "")),
                    "summary": clean(e.get("summary", "")),
                    "link": e.get("link", ""),
                    "time": dt, "tags": tags, "src": src, "img": feed_image(e),
                    "body_html": e["content"][0].get("value", "") if e.get("content") else "",
                })
                n += 1
            log(f"feed ok   {url}  total={len(fp.entries)} in-window={n}")
        except Exception as ex:
            log(f"feed FAIL {url}: {ex}")
    return items


JUNK_RE = re.compile(
    r"(फलो|फोलो|शेयर|सेयर|लाइक|कमेन्ट|सब्सक्राइब)\s*(गर्नुहोस्|गरौं|गर्नु\s*होला|गर्न)|प्रतिक्रिया|यो पनि पढ्नुहोस्|पनि पढ्नुहोस्|थप पढ्नुहोस्|"
    r"क्लिक गर्नुहोस्|युट्युब|यूट्युब|फेसबुक पेज|ट्विटरमा|इन्स्टाग्राम|टिकटक|SHARES|Share|Comment|Follow|Subscribe|ADVERTISEMENT|"
    r"https?:|www\.|@|#|Copyright|साभार|फोटो:|तस्बिर:|तस्वीर:|स्रोत:|अनलाइनखबर संवाददाता")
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


# ------------------------------------------------------------------ text (Gemini)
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
_PLACE_AGENCY_RE = re.compile(rf"^\s*(?:{PLACES})\s*\([^()]{{2,25}}\)\s*(?:{SEP}\s*)*")
_DATE_RE = re.compile(rf"^\s*[\(\[]?\s*{DATE}\s*(?:[\)\]]\s*)?(?:{SEP}\s*)+")
_PAREN_RE = re.compile(rf"^\s*\([^()]{{2,25}}\)\s*(?:{SEP}\s*)*")
_SEP_RE = re.compile(rf"^\s*(?:{SEP}\s*)+")
_HEAD_RE = re.compile(r"^\s*([^।–—:]{3,50}?)\s*[।–—:]\s*(.+)$", re.S)


def strip_dateline(t):
    """Drop leading place / date / agency ('वीरगञ्ज, १६ मंसिर –', '(रासस)') so the news starts at the real news."""
    t = clean(t)
    for _ in range(3):
        before = t
        for rx in (_PLACE_AGENCY_RE, _PLACE_RE, _DATE_RE, _PAREN_RE, _SEP_RE):
            t2 = rx.sub("", t, count=1)
            if t2 != t and len(t2) > 12:
                t = t2
        if t == before:
            break
    m = _HEAD_RE.match(t)
    if m and (re.search(MONTHS, m.group(1)) or "(" in m.group(1)) and len(m.group(2)) > 12:
        t = m.group(2)
    return t.strip()


def complete_text(text, max_words=70, max_sent=6):
    """Only whole sentences, no cut-off ending: the 2 lead paragraphs, up to ~70 words."""
    text = strip_dateline(text)
    sents = [x.strip() for x in re.split(r"(?<=[।?!])\s+", text) if x.strip()]
    sents = [x for x in sents if "…" not in x and "..." not in x and "[" not in x and not JUNK_RE.search(x)]
    out, words = [], 0
    for sn in sents:
        n = len(sn.split())
        if out and (words + n > max_words or len(out) >= max_sent):
            break
        out.append(sn)
        words += n
    res = " ".join(out) if out else " ".join(text.split()[:max_words])
    if res and res[-1] not in "।?!":
        res += "।"
    return res


def short_headline(t, limit=34):
    """Fallback (no Gemini): keep headline complete; use first full clause only if title is too long."""
    t = strip_dateline(t)
    if len(t) <= limit:
        return t
    for p in re.split(r"[,:–—|]", t):
        p = p.strip()
        if 18 <= len(p) <= limit:
            return p
    return t[:limit].rsplit(" ", 1)[0]


def fallback_text(it):
    return short_headline(it["title"]), complete_text(it["summary"] or it["title"])


def body_paragraphs(html_text):
    """First 2 real paragraphs of the article BODY (from the dateline paragraph on).
    AI-summary box, standfirst, share/comment/follow/ads text are skipped."""
    page = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_text or "")
    paras = []
    for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", page):
        p = clean(p)
        if JUNK_RE.search(p):  # drop only the junk sentences, keep the real news sentences
            p = " ".join(x for x in re.split(r"(?<=[।?!])\s+", p) if not JUNK_RE.search(x))
        if len(p) >= 60 and len(p.split()) >= 8:
            paras.append(p)
    start = next((k for k, p in enumerate(paras) if strip_dateline(p) != p), 0)  # body starts at the dateline paragraph
    return " ".join(paras[start:start + 2])[:1800]


def article_text(link):
    try:
        r = requests.get(link, headers=UA, timeout=30)
        return body_paragraphs(r.text)
    except Exception:
        return ""


def drop_title_sentences(text, title):
    """Never read the headline: drop a sentence that is (almost) the same as the news title."""
    tt = tokens(title)
    sents = [x for x in re.split(r"(?<=[।?!])\s+", text) if x.strip()]
    keep = [x for x in sents if jaccard(tokens(x), tt) < 0.75]
    return " ".join(keep) if keep else text


def write_scripts(stories):
    if GEMINI_KEY:
        prompt = (
            "तिमी नेपाली टेलिभिजनका समाचार सम्पादक हौ। तलका प्रत्येक समाचारको 'headline' र 'script' लेख।\n\n"
            "HEADLINE नियम: अति छोटो (१६-२८ अक्षर), एक लाइनमा, तर शीर्षक पढेर मात्र पूरा समाचार बुझिने: "
            "कसले + के भयो + मुख्य सङ्ख्या/नतिजा (छोटा शब्दमा)। मीठो र सरल, अधुरो होइन। "
            "मिति, ठाउँ, एजेन्सी, विरामचिह्न (, । ...) नलेख।\n"
            "SCRIPT नियम: शुद्ध औपचारिक नेपाली समाचार वाचनको भाषा; अङ्ग्रेजी अक्षर नलेख (नाम र संस्थाहरू देवनागरीमा)। "
            "दिइएको समाचारका २ अनुच्छेदका वाक्यहरू नै प्रयोग गर, तथ्य र शब्द धेरै नफेर; पूर्ण वाक्य मात्र (जम्मा ४०-६५ शब्द), "
            "प्रत्येक वाक्य '।' ले टुङ्गिने। सुरुको मिति/ठाउँ (जस्तै '१६ मंसिर, काठमाडौं ।'), (रासस) र स्रोतको नाम हटाएर "
            "सिधै समाचारको मुख्य कुराबाट सुरु गर। शीर्षक नदोहोर्याऊ; शेयर/कमेन्ट/फलो/प्रतिक्रिया जस्ता कुरा कदापि नलेख। "
            "नयाँ तथ्य नथप, अधुरो वाक्य नराख।\n\n"
            "उदाहरण १:\n"
            "समाचार: '१६ मंसिर, काठमाडौं । आईसीसी क्रिकेट विश्वकप छनोट प्लेअफ आउँदो शुक्रबारदेखि काठमाडौंमा सुरु हुँदैछ । "
            "आठ टोली सहभागी प्रतियोगितामा खेल्ने नेपालसहित सबै राष्ट्रको अन्तिम टोली घोषणा भइसकेको छ। "
            "आईसीसी क्रिकेट विश्वकप लिग २ को पुछारका चार टोली अनि च्यालेन्ज लिगबाट आएका शीर्ष ४ टोलीले खेल्ने प्लेअफमा "
            "नेपालले सात फरक परिवेशका टोलीसँग प्रतिस्पर्धा गर्दैछ ।'\n"
            "headline: 'विश्व कप प्लेअफ खेल्दै नेपाल'\n"
            "script: 'आईसीसी क्रिकेट विश्वकप छनोट प्लेअफ आउँदो शुक्रबारदेखि काठमाडौंमा सुरु हुँदैछ । आठ टोली सहभागी प्रतियोगितामा "
            "खेल्ने नेपालसहित सबै राष्ट्रको अन्तिम टोली घोषणा भइसकेको छ। आईसीसी क्रिकेट विश्वकप लिग २ को पुछारका चार टोली अनि "
            "च्यालेन्ज लिगबाट आएका शीर्ष ४ टोलीले खेल्ने प्लेअफमा नेपालले सात फरक परिवेशका टोलीसँग प्रतिस्पर्धा गर्दैछ ।'\n\n"
            "उदाहरण २:\n"
            "समाचार: '१७ मंसिर, काठमाडौं । रुसले युक्रेनका विभिन्न क्षेत्रमा गरेको भीषण ड्रोन आक्रमणमा कम्तीमा २५ जनाको मृत्यु भएको छ । "
            "आक्रमणका क्रममा राजधानी किभस्थित जर्मन दूतावासको भवनमा समेत क्षति पुगेको छ । "
            "युक्रेनी अधिकारीहरूका अनुसार आक्रमणमा ९० जनाभन्दा बढी घाइते भएका छन् । तीमध्ये ५० जना राजधानी किभका छन् । "
            "किभमा मात्रै कम्तीमा १० जनाको मृत्यु भएको छ ।'\n"
            "headline: 'रुसी ड्रोनबाट २५ जनाको मृत्यु'\n"
            "script: 'रुसले युक्रेनका विभिन्न क्षेत्रमा गरेको भीषण ड्रोन आक्रमणमा कम्तीमा २५ जनाको मृत्यु भएको छ । आक्रमणका क्रममा राजधानी "
            "किभस्थित जर्मन दूतावासको भवनमा समेत क्षति पुगेको छ । युक्रेनी अधिकारीहरूका अनुसार आक्रमणमा ९० जनाभन्दा बढी घाइते भएका छन् । "
            "तीमध्ये ५० जना राजधानी किभका छन् । किभमा मात्रै कम्तीमा १० जनाको मृत्यु भएको छ ।'\n\n"
            "केवल JSON array फर्कार: [{\"headline\":\"..\",\"script\":\"..\"}, ...] उही क्रममा।\n\n"
        )
        for i, s in enumerate(stories, 1):
            prompt += f"{i}. शीर्षक: {s['title']}\n   समाचार: {s['summary'][:1500]}\n"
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
                        h = strip_dateline(clean(a.get("headline", ""))).strip(" ,।.…-–")
                        s["headline"] = h if 8 <= len(h) <= 36 else fh
                        sc = complete_text(a.get("script", ""), max_words=75) if a.get("script") else ""
                        s["script"] = sc if len(sc.split()) >= 12 else fs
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


def find_logo_path():
    """LOGO_FILE env > file with 'new' in its name > Logo.png > any other *logo*.png"""
    forced = env("LOGO_FILE")
    if forced and os.path.exists(forced):
        return forced
    cands = [p for p in glob.glob("**/*", recursive=True)
             if p.lower().endswith((".png", ".webp")) and "logo" in os.path.basename(p).lower()
             and not p.startswith(WORK) and "/." not in p]
    if not cands:
        return None
    cands.sort(key=lambda p: (0 if "new" in os.path.basename(p).lower() else 1,
                              0 if os.path.basename(p).lower() == "logo.png" else 1, p))
    return cands[0]


def load_logo():
    path = find_logo_path()
    if not path:
        log("no logo file found (name must contain 'logo', e.g. Logo.png)")
        return None
    log("logo file:", path)
    import numpy as np
    im = Image.open(path).convert("RGBA")
    arr = np.asarray(im).astype("float32")
    if arr[..., 3].min() >= 250:  # opaque: remove a plain background (black / white / any single colour)
        k = max(2, min(im.width, im.height) // 40)
        corners = [arr[:k, :k, :3], arr[:k, -k:, :3], arr[-k:, :k, :3], arr[-k:, -k:, :3]]
        means = [c.reshape(-1, 3).mean(axis=0) for c in corners]
        bg = np.mean(means, axis=0)
        if max(np.abs(m - bg).max() for m in means) < 30:  # corners agree -> plain background
            dist = np.abs(arr[..., :3] - bg).max(axis=2)
            arr[..., 3] = np.clip((dist - 14) * 6, 0, 255)
            im = Image.fromarray(arr.astype("uint8"), "RGBA")
    bbox = im.getbbox()
    return im.crop(bbox) if bbox else im


def fit_logo(logo, max_w, max_h):
    r = min(max_w / logo.width, max_h / logo.height)
    return logo.resize((max(1, int(logo.width * r)), max(1, int(logo.height * r))), Image.LANCZOS)


def logo_overlay(logo, max_w=420, max_h=170):
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if logo is not None:
        lg = fit_logo(logo, max_w, max_h)
        canvas.alpha_composite(lg, (W - lg.width - 40, 28))
    return canvas


BAR = dict(x0=330, x1=1590, y0=925, y1=1050, panel=230)
CHEV_FRAMES = 24
PALETTE = [(226, 28, 36), (247, 148, 29), (255, 212, 0)]


def fit_text(draw, text, fontpath, max_w, start=76, minimum=44):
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
    """Headline bar + white panel (chevrons are animated separately)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    x0, x1, y0, y1, pw = BAR["x0"], BAR["x1"], BAR["y0"], BAR["y1"], BAR["panel"]
    bh = y1 - y0
    grad = Image.new("RGBA", (x1 - x0, bh))
    gd = ImageDraw.Draw(grad)
    for x in range(x1 - x0):
        t = x / (x1 - x0)
        gd.line([(x, 0), (x, bh)], fill=(int(120 + 115 * min(1, t * 1.6)), int(5 + 10 * t), int(15 + 15 * t), 255))
    img.paste(grad, (x0, y0))
    d = ImageDraw.Draw(img)
    d.rectangle([x0, y0, x1, y0 + 4], fill=(255, 255, 255, 90))  # thin highlight
    d.polygon([(x0, y0), (x0 + pw, y0), (x0 + pw - 40, y1), (x0, y1)], fill=(244, 240, 236, 255))
    tx0, tx1 = x0 + pw + 18, x1 - 20
    f, text = fit_text(d, headline, fontpath, tx1 - tx0 - 10)
    tw = d.textlength(text, font=f)
    tx, ty = tx0 + (tx1 - tx0 - tw) / 2, y0 + bh / 2
    d.text((tx + 3, ty + 4), text, font=f, fill=(0, 0, 0, 130), anchor="lm")
    d.text((tx, ty), text, font=f, fill=(255, 255, 255, 255), anchor="lm")
    return img


def _mix(c1, c2, f):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * f) for i in range(3))


def make_chevron_frames():
    """Looping animation of the 3 arrows: colours flow red -> orange -> yellow."""
    x0, y0, y1 = BAR["x0"], BAR["y0"], BAR["y1"]
    ymid = (y0 + y1) // 2
    for fr in range(CHEV_FRAMES):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for i in range(3):
            u = i * 0.75 + fr / CHEV_FRAMES * 3
            k = int(u) % 3
            col = _mix(PALETTE[k], PALETTE[(k + 1) % 3], u - int(u))
            ox = x0 + 26 + i * 54
            t, dep = 32, 32
            d.polygon([(ox, y0 + 28), (ox + t, y0 + 28), (ox + t + dep, ymid), (ox + t, y1 - 28),
                       (ox, y1 - 28), (ox + dep, ymid)], fill=col + (255,))
        img.save(f"{WORK}/chev_{fr:02d}.png")


def sweep_image():
    """Branded blue+red slanted panel that sweeps across the screen on every transition."""
    pw = 760
    im = Image.new("RGBA", (pw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    sl = 220

    def band(x0, x1, col):
        d.polygon([(x0 + sl, 0), (x1 + sl, 0), (x1, H), (x0, H)], fill=col)

    band(0, 60, (255, 255, 255, 235))
    band(60, 380, (10, 60, 215, 245))
    band(380, 420, (255, 255, 255, 235))
    band(420, 640, (226, 0, 27, 245))
    band(640, 680, (255, 212, 0, 245))
    return im


def download_image(url):
    try:
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        path = f"{WORK}/dl_{abs(hash(url))}.img"
        open(path, "wb").write(r.content)
        im = Image.open(path)
        im.load()
        if im.width < 480 or im.height < 270:
            return None
        return im.convert("RGB")
    except Exception as ex:
        log("image fail:", str(ex)[:80])
        return None


IMG_BAD = re.compile(r"logo|icon|avatar|sprite|banner|advert|placeholder|favicon|\.svg|\.gif|gravatar|author|/ads?/", re.I)


def article_images(link):
    """og:image first, then other large-looking images inside the article page."""
    from urllib.parse import urljoin
    urls = []
    try:
        r = requests.get(link, headers=UA, timeout=30)
        page = r.text
        m = re.search(r'property=["\']og:image["\'][^>]*content=["\']([^"\']+)', page) or \
            re.search(r'content=["\']([^"\']+)["\'][^>]*property=["\']og:image', page)
        if m:
            urls.append(html.unescape(m.group(1)))
        for u in re.findall(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)', page):
            u = urljoin(link, html.unescape(u))
            if u.startswith("http") and not IMG_BAD.search(u):
                urls.append(u)
    except Exception:
        pass
    return urls[:10]


def phash(im):
    px = list(im.convert("L").resize((8, 8)).getdata())
    avg = sum(px) / 64
    return [p > avg for p in px]


def collect_images(st, max_n=3):
    """Up to 3 different photos of the same news (1 photo is fine)."""
    cands = []
    art = article_images(st["link"]) if st.get("link") else []
    cands += art[:1]
    if st.get("img"):
        cands.append(st["img"])
    cands += art[1:]
    seen, imgs, hashes = set(), [], []
    for u in cands[:9]:
        if not u or u in seen:
            continue
        seen.add(u)
        im = download_image(u)
        if im is None or im.width < 640:
            continue
        h = phash(im)
        if any(sum(a != b for a, b in zip(h, x)) < 8 for x in hashes):
            continue
        hashes.append(h)
        imgs.append(im)
        if len(imgs) >= max_n:
            break
    return imgs


def make_base_frame(im, path, logo):
    if im is None:  # no photo: blue background with big logo
        bg = Image.new("RGB", (W, H), (8, 20, 60))
        d = ImageDraw.Draw(bg)
        for y in range(H):
            d.line([(0, y), (W, y)], fill=(8, 20 + int(40 * y / H), 60 + int(70 * y / H)))
        if logo is not None:
            lg = fit_logo(logo, 1000, 420)
            bg = bg.convert("RGBA")
            bg.alpha_composite(lg, ((W - lg.width) // 2, (H - lg.height) // 2 - 60))
            bg = bg.convert("RGB")
        bg.save(path)
        return
    cw, ch = im.size
    cx, cy = int(cw * IMG_CROP), int(ch * IMG_CROP)
    im = im.crop((cx, cy, cw - cx, ch - cy))
    ar = im.width / im.height
    if 1.2 <= ar <= 2.2:
        base = ImageOps.fit(im, (W, H), Image.LANCZOS, centering=(0.5, 0.4))
    else:
        base = ImageOps.fit(im, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
        base = Image.eval(base, lambda v: int(v * 0.55))
        fg = ImageOps.contain(im, (W, int(H * 0.9)), Image.LANCZOS)
        base.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2 - 30))
    base.save(path, quality=95)


# ------------------------------------------------------------------ audio
async def _tts(text, out):
    import edge_tts
    await edge_tts.Communicate(
        text,
        VOICE,
        rate=VOICE_RATE
    ).save(out)


def tts(text, out):
    """Edge TTS with clean retries and audio validation."""

    for attempt in range(4):
        try:
            if os.path.exists(out):
                os.remove(out)

            asyncio.run(_tts(text, out))

            if os.path.isfile(out) and os.path.getsize(out) > 2000:
                return

            log("Edge TTS returned empty audio")

        except Exception as ex:
            log(f"tts attempt {attempt + 1} failed: {ex}")

        time.sleep(3 * (attempt + 1))

    raise RuntimeError("Edge TTS failed after 4 attempts")

class QuotaError(Exception):
    pass


TTS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def resolve_voice():
    """AI Studio shows 'Cruz'; the API wants the voice id from the voice library (falls back to the plain name)."""
    name = GEMINI_VOICE
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/voices",
                         headers={"x-goog-api-key": GEMINI_KEY}, params={"search": name, "page_size": 50}, timeout=30)
        for v in r.json().get("voices", []) or []:
            if any(isinstance(x, str) and x.lower() == name.lower() for x in v.values()):
                return v.get("id") or v.get("voice") or v.get("name") or name
    except Exception as ex:
        log("voice lookup failed:", str(ex)[:100])
    return name


def gemini_tts(text, out_wav, voices):
    """One Gemini TTS request -> 24kHz mono wav. Raises QuotaError when the free quota is used up."""
    hdr = {"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"}
    err = ""
    for voice in voices:
        body = {
            "model": TTS_MODEL,
            "input": [{"type": "user_input", "content": [{
                "type": "text", "text": text,
                "annotations": [{"type": "speech_metadata", "style": TTS_STYLE}]}]}],
            "response_format": {"type": "audio", "mime_type": "audio/l16", "sample_rate": 24000},
            "generation_config": {"speech_config": [{"voice": voice}]},
        }
        for attempt in range(2):
            try:
                r = requests.post(TTS_URL, headers=hdr, json=body, timeout=300)
            except Exception as ex:
                err = str(ex)
                time.sleep(5)
                continue
            if r.status_code == 429:
                if attempt == 0:
                    log("gemini tts 429 - waiting 40s")
                    time.sleep(40)
                    continue
                raise QuotaError(r.text[:200])
            if r.status_code in (400, 404):
                err = r.text[:200]
                break  # bad voice name -> try the next candidate
            if not r.ok:
                err = f"{r.status_code} {r.text[:150]}"
                time.sleep(8)
                continue
            b64 = None
            for step in r.json().get("steps", []) or []:
                for c in step.get("content", []) or []:
                    if c.get("type") == "audio" and c.get("data"):
                        b64 = c["data"]
            if not b64:
                err = "no audio in response"
                continue
            raw = base64.b64decode(b64)
            if raw[:4] == b"RIFF":
                open(out_wav, "wb").write(raw)
            else:
                open(out_wav + ".pcm", "wb").write(raw)
                run(["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", out_wav + ".pcm", out_wav])
            return
    raise RuntimeError("gemini tts failed: " + err)


POLISH = ("silenceremove=start_periods=1:start_duration=0:start_threshold=-42dB:start_silence=0.06,areverse,"
          "silenceremove=start_periods=1:start_duration=0:start_threshold=-42dB:start_silence=0.06,areverse,"
          "loudnorm=I=-16:TP=-1.5:LRA=11")

def polish(src, dst, a=None, b=None):
    """Safely extract an audio segment and normalize it."""
    cmd = ["ffmpeg", "-y"]

    if a is not None and b is not None:
        start = max(0.0, float(a))
        end = max(start, float(b))
        length = end - start

        if length < 0.25:
            raise RuntimeError(
                f"Invalid audio segment: start={start:.3f}, end={end:.3f}"
            )

        cmd += ["-ss", f"{start:.3f}", "-i", src,
                "-t", f"{length:.3f}"]
    else:
        cmd += ["-i", src]

    run(cmd + [
        "-af", POLISH,
        "-ar", "24000",
        "-ac", "1",
        dst
    ])

    if not os.path.exists(dst) or os.path.getsize(dst) < 1000:
        raise RuntimeError("Audio segment is empty")

    return dst


def split_narration(raw, texts):
    """Split Gemini audio without duplicate or zero-length boundaries."""

    n = len(texts)
    total = duration(raw)

    if total <= 0:
        raise RuntimeError("Gemini returned invalid audio duration")

    tag = abs(hash(raw)) % 10**6

    if n == 1:
        return [polish(raw, f"{WORK}/n_{tag}_0.wav")]

    sil = [
        (a, b)
        for a, b in silences(raw)
        if b > a and a > 0.1 and b < total - 0.1
    ]

    sil.sort(key=lambda x: x[0])

    weights = [max(1, len(t)) for t in texts]
    total_weight = sum(weights)

    avg = total / n
    cuts = []
    cumulative = 0
    previous = 0.0

    for i, weight in enumerate(weights[:-1]):

        cumulative += weight
        guess = cumulative / total_weight * total

        min_cut = previous + max(0.5, avg * 0.20)
        max_cut = total - (n - i - 1) * max(0.5, avg * 0.20)

        if max_cut <= min_cut:
            raise RuntimeError("Not enough audio duration to split stories")

        candidates = [
            ((a + b) / 2, b - a)
            for a, b in sil
            if min_cut <= (a + b) / 2 <= max_cut
            and abs((a + b) / 2 - guess) <= avg * 0.65
        ]

        if candidates:
            cut = min(
                candidates,
                key=lambda x: (abs(x[0] - guess), -x[1])
            )[0]
        else:
            cut = min(max(guess, min_cut), max_cut)

        cuts.append(cut)
        previous = cut

    edges = [0.0] + cuts + [total]

    outputs = []

    for i in range(n):
        start = edges[i]
        end = edges[i + 1]

        if end - start < 0.25:
            raise RuntimeError(
                f"Invalid split for story {i + 1}: "
                f"{start:.3f} - {end:.3f}"
            )

        dst = f"{WORK}/n_{tag}_{i}.wav"

        outputs.append(polish(raw, dst, start, end))

    return outputs


def make_silence(out):
    """Last-resort audio so the video pipeline can continue."""

    run([
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "anullsrc=r=24000:cl=mono",
        "-t", "1.0",
        "-c:a", "pcm_s16le",
        out
    ])

    return out


def make_narration(texts):
    """Gemini first, Edge fallback, silence as final safety."""

    n = len(texts)
    outs = [None] * n

    use_gemini = bool(GEMINI_KEY) and not USE_EDGE

    voices = []

    if use_gemini:
        voices = list(dict.fromkeys([
            resolve_voice(),
            GEMINI_VOICE,
            "Kore"
        ]))

        log("gemini voice candidates:", voices)

    for c0 in range(0, n, TTS_CHUNK):

        idxs = list(range(c0, min(n, c0 + TTS_CHUNK)))
        done = False

        if use_gemini:
            try:
                if c0 > 0:
                    time.sleep(25)

                joined = " <long pause> <long pause> ".join(
                    texts[i] for i in idxs
                )

                raw = f"{WORK}/gem_{c0}.wav"

                gemini_tts(joined, raw, voices)

                split_files = split_narration(
                    raw,
                    [texts[i] for i in idxs]
                )

                if len(split_files) != len(idxs):
                    raise RuntimeError("Incorrect Gemini split count")

                for i, p in zip(idxs, split_files):
                    outs[i] = p

                done = True

                log(
                    f"gemini voice ok for stories "
                    f"{idxs[0] + 1}-{idxs[-1] + 1}"
                )

            except QuotaError as ex:

                log("Gemini quota exhausted:", str(ex)[:150])
                use_gemini = False

            except Exception as ex:

                log(
                    "Gemini voice failed -> Edge fallback:",
                    str(ex)[:200]
                )

        if not done:

            for i in idxs:

                mp3 = f"{WORK}/e_{i}.mp3"
                wav = f"{WORK}/n_e{i}.wav"

                try:
                    tts(texts[i], mp3)

                    polish(mp3, wav)

                    outs[i] = wav

                    log(f"Edge TTS successful: story {i + 1}")

                except Exception as ex:

                    log(
                        f"All TTS failed for story {i + 1}:",
                        str(ex)[:150]
                    )

                    outs[i] = make_silence(
                        f"{WORK}/silent_{i}.wav"
                    )

    if any(x is None for x in outs):
        raise RuntimeError("Narration output incomplete")

    return outs

def split_narration(raw, texts):
    """One audio of N stories (separated by long pauses) -> N files. Cut at the longest silence near the expected spot."""
    n = len(texts)
    total = duration(raw)
    tag = abs(hash(raw)) % 10 ** 6
    if n == 1:
        return [polish(raw, f"{WORK}/n_{tag}_0.wav")]
    sil = [(a, b) for a, b in silences(raw) if a > 0.3 and b < total - 0.2]
    tot_chars = sum(len(t) for t in texts)
    avg = total / n
    cuts, cum = [], 0
    for t in texts[:-1]:
        cum += len(t)
        guess = cum / tot_chars * total
        near = [(b - a, (a + b) / 2) for a, b in sil if abs((a + b) / 2 - guess) <= 0.45 * avg]
        cuts.append(max(near)[1] if near else guess)
    edges = [0.0] + sorted(cuts) + [total]
    return [polish(raw, f"{WORK}/n_{tag}_{i}.wav", edges[i], edges[i + 1]) for i in range(n)]


def make_narration(texts):
    """Gemini voice (few requests: TTS_CHUNK stories each). If quota/error -> free edge-tts for that part."""
    n = len(texts)
    outs = [None] * n
    use_gemini = bool(GEMINI_KEY) and not USE_EDGE
    voices = []
    if use_gemini:
        voices = list(dict.fromkeys([resolve_voice(), GEMINI_VOICE, "Kore"]))
        log("gemini voice candidates:", voices)
    for c0 in range(0, n, TTS_CHUNK):
        idxs = list(range(c0, min(n, c0 + TTS_CHUNK)))
        done = False
        if use_gemini:
            try:
                if c0 > 0:
                    time.sleep(25)   # free tier allows only ~3 requests per minute
                joined = " <long pause> <long pause> ".join(texts[i] for i in idxs)
                raw = f"{WORK}/gem_{c0}.wav"
                gemini_tts(joined, raw, voices)
                for i, p in zip(idxs, split_narration(raw, [texts[i] for i in idxs])):
                    outs[i] = p
                done = True
                log(f"gemini voice ok for stories {idxs[0] + 1}-{idxs[-1] + 1}")
            except QuotaError as ex:
                log("Gemini voice quota used up -> edge-tts for the rest:", str(ex)[:120])
                use_gemini = False
            except Exception as ex:
                log("Gemini voice failed -> edge-tts for this part:", str(ex)[:160])
        if not done:
            for i in idxs:
                mp3 = f"{WORK}/e_{i}.mp3"
                tts(texts[i], mp3)
                outs[i] = polish(mp3, f"{WORK}/n_e{i}.wav")
    return outs


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log(" ".join(cmd)[:400])
        log(r.stderr[-1500:])
        raise RuntimeError("ffmpeg failed")


# ------------------------------------------------------------------ video
MOTIONS = ["zoomin", "panleft", "zoomout", "panright"]


def render_bg_clip(base, dur, motion, out):
    frames = max(1, int(dur * FPS))
    y = "ih/2-(ih/zoom/2)"
    if motion == "zoomin":
        z, x = f"1+0.12*on/{frames}", "iw/2-(iw/zoom/2)"
    elif motion == "zoomout":
        z, x = f"1.12-0.12*on/{frames}", "iw/2-(iw/zoom/2)"
    elif motion == "panleft":      # picture slides to the left
        z, x = "1.18", f"(iw-iw/zoom)*on/{frames}"
    else:                          # panright: picture slides to the right
        z, x = "1.18", f"(iw-iw/zoom)*(1-on/{frames})"
    fc = f"[0:v]scale=2880:-1,zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS},format=yuv420p[v]"
    run(["ffmpeg", "-y", "-i", base, "-filter_complex", fc, "-map", "[v]", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", out])


def render_segment(i, bases, bar_png, logo_png, dur, motion_start=0, last=False):
    out = f"{WORK}/seg_{i}.mp4"
    n = len(bases)
    clip_d = dur / n
    clips = []
    for j, b in enumerate(bases):
        cd = clip_d if j < n - 1 else dur - clip_d * (n - 1)
        c = f"{WORK}/bg_{i}_{j}.mp4"
        render_bg_clip(b, cd, MOTIONS[(motion_start + j) % len(MOTIONS)], c)
        clips.append(c)
    if n > 1:
        lst = f"{WORK}/list_{i}.txt"
        open(lst, "w").write("".join(f"file '{os.path.abspath(c)}'\n" for c in clips))
        bg = f"{WORK}/bg_{i}.mp4"
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", bg])
    else:
        bg = clips[0]
    t_in = 0.15 if i == 0 else TRANS_SEC + 0.05          # headline bar slides in AFTER the transition is over
    t_out = dur - TRANS_SEC - 0.4                         # and slides out before the next transition starts
    slide = f"-W*pow(1-clip((t-{t_in:.2f})/0.5,0,1),2)"
    if not last:
        slide += f"-W*pow(clip((t-{t_out:.2f})/0.35,0,1),2)"
    fc = (
        f"[0:v][1:v]overlay=x='{slide}':y=0:format=auto[b1];"
        f"[b1][2:v]overlay=x='{slide}':y=0:format=auto[b2];"
        f"[b2][3:v]overlay=0:0:format=auto,format=yuv420p[v]"
    )
    run(["ffmpeg", "-y", "-i", bg,
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", bar_png,
         "-loop", "1", "-framerate", str(FPS), "-i", f"{WORK}/chev_%02d.png",
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", logo_png,
         "-filter_complex", fc, "-map", "[v]", "-t", f"{dur:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", out])
    return out


def build_video(segs, durs):
    inputs = []
    for s in segs:
        inputs += ["-i", s]
    sweep_path = f"{WORK}/sweep.png"
    sweep_image().save(sweep_path)
    inputs += ["-loop", "1", "-framerate", str(FPS), "-i", sweep_path]
    sw = len(segs)
    fc, prev, length = "", "[0:v]", durs[0]
    offs = []
    for k in range(1, len(segs)):
        off = length - TRANS_SEC
        offs.append(off)
        tr = TRANSITIONS[(k - 1) % len(TRANSITIONS)]
        fc += f"{prev}[{k}:v]xfade=transition={tr}:duration={TRANS_SEC}:offset={off:.3f}[x{k}];"
        prev = f"[x{k}]"
        length = length + durs[k] - TRANS_SEC
    for j, off in enumerate(offs):  # branded sweep panel over every transition
        fc += (f"{prev}[{sw}:v]overlay=x='W-(W+w)*(t-{off:.3f})/{TRANS_SEC + 0.1:.3f}':y=0:"
               f"enable='between(t,{off:.3f},{off + TRANS_SEC + 0.1:.3f})':format=auto[s{j}];")
        prev = f"[s{j}]"
    fc += f"{prev}format=yuv420p[vout]"
    out = f"{WORK}/video_only.mp4"
    run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[vout]", "-t", f"{length:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", out])
    return out, length


def mix_audio(narr, durs, total):
    starts = [0.0]
    for k in range(1, len(durs)):
        starts.append(starts[-1] + durs[k - 1] - TRANS_SEC)
    music_candidates = [
    "for news .mp3",
    "for news.mp3",
    "News background.mp3"
]

music = next(
    (p for p in music_candidates if os.path.isfile(p)),
    None
)

if music is None:
    music = next(
        (
            p for p in glob.glob("*.mp3")
            if "whoosh" not in p.lower()
        ),
        None
    )

log("background music:", music or "NOT FOUND")
    whoosh = next((p for p in glob.glob("*.mp3") if "whoosh" in p.lower()), None)
    inputs, parts, labels, idx = [], [], [], 0
    for k, a in enumerate(narr):
        inputs += ["-i", a]
        ms = int((starts[k] + 0.3) * 1000)
        parts.append(f"[{idx}:a]aresample=44100,adelay={ms}|{ms},volume=1.0[n{k}]")
        labels.append(f"[n{k}]")
        idx += 1
    if whoosh:
        for k in range(1, len(durs)):
            inputs += ["-i", whoosh]
            ms = int(max(0, starts[k] - 0.1) * 1000)
            parts.append(f"[{idx}:a]aresample=44100,atrim=0:1.2,adelay={ms}|{ms},volume={WHOOSH_VOL}[w{k}]")
            labels.append(f"[w{k}]")
            idx += 1
    if music:
        inputs += ["-stream_loop", "-1", "-i", music]
        parts.append(f"[{idx}:a]aresample=44100,volume={MUSIC_VOL},atrim=0:{total:.2f},"
                     f"afade=t=out:st={max(0, total - 2.5):.2f}:d=2.5[m]")
        labels.append("[m]")
    mix = "".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,atrim=0:{total:.2f}[a]"
    out = f"{WORK}/audio.m4a"
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(parts) + ";" + mix, "-map", "[a]",
         "-c:a", "aac", "-b:a", "160k", out])
    return out


# ------------------------------------------------------------------ facebook
def next_slot_time(now_npt):
    for h in (7, 19):
        t = now_npt.replace(hour=h, minute=0, second=0, microsecond=0)
        if t > now_npt:
            return t
    return (now_npt + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)


def post_facebook(video, title, caption, publish_at_npt):
    if not (FB_PAGE_ID and FB_TOKEN):
        log("FB secrets missing - skipping post")
        return
    url = f"https://graph-video.facebook.com/{FB_VERSION}/{FB_PAGE_ID}/videos"
    secs = (publish_at_npt - datetime.now(NPT)).total_seconds()
    data = {"access_token": FB_TOKEN, "title": title, "description": caption}
    scheduled = secs >= 11 * 60
    if scheduled:
        data.update({"published": "false", "scheduled_publish_time": str(int(publish_at_npt.timestamp()))})
        log(f"scheduling for {publish_at_npt:%Y-%m-%d %H:%M} NPT")
    else:
        log("too close to publish time - posting now")
    for attempt in (1, 2):
        with open(video, "rb") as f:
            r = requests.post(url, data=data, files={"source": f}, timeout=1800)
        log("facebook:", r.status_code, r.text[:300])
        if r.ok:
            return
        if scheduled and attempt == 1:  # scheduling rejected -> publish now
            data.pop("published", None)
            data.pop("scheduled_publish_time", None)
            scheduled = False
            continue
        break
    raise RuntimeError("Facebook upload failed")


# ------------------------------------------------------------------ main
def main():
    now_utc = datetime.now(timezone.utc)
    now_npt = now_utc.astimezone(NPT)
    slot = SLOT_OVERRIDE or ("morning" if now_npt.hour < 12 else "evening")
    log(f"now {now_npt:%Y-%m-%d %H:%M} NPT  slot={slot}")

    # 1) collect last-10-hours main news first
    stories = pick_stories(fetch_news(now_utc), now_utc)
    log(f"picked {len(stories)} stories (target {MAX_STORIES}, last {HOURS:g} hours)")
    if len(stories) < 3:
        log("Too few stories found - stopping (nothing posted).")
        sys.exit(0)
    for st in stories:  # first 2 paragraphs of the article body (RSS full text first, then the page)
        full = body_paragraphs(st.get("body_html", ""))
        if len(full) < 80 and st.get("link"):
            full = article_text(st["link"])
        if len(full) >= 80:
            st["summary"] = full
    # 2) then Gemini makes the short headline + news script
    write_scripts(stories)
    make_chevron_frames()

    fontpath = find_font("ExtraBold")
    logo = load_logo()
    logo_png = f"{WORK}/logo_overlay.png"
    logo_overlay(logo).save(logo_png)

    label = "बिहानका" if slot == "morning" else "साँझका"

    # 3) voice: real news only (no headline / date / place / share / comment), read continuously
    spoken = [complete_text(drop_title_sentences(st["script"], st["title"]), max_words=75) for st in stories]
    narr_files = make_narration(spoken)

    segs, durs, narr = [], [], []
    motion_counter = 0
    for i, st in enumerate(stories):
        log(f"[{i + 1}/{len(stories)}] {st['cat']:8s} {st['headline']}")
        imgs = collect_images(st)
        log(f"    photos found: {len(imgs)}")
        bar_png = f"{WORK}/bar_{i}.png"
        bar_image(st["headline"], fontpath).save(bar_png)
        mp3 = narr_files[i]
        nl = duration(mp3)
        last = i == len(stories) - 1
        d = max(4.5, nl + (1.5 if last else TRANS_SEC + 0.12))
        n = min(max(1, len(imgs)), max(1, int(d // 4.5)))   # photos used: at least 4.5 s each
        bases = []
        for j, im in enumerate((imgs or [None])[:n]):
            base = f"{WORK}/base_{i}_{j}.jpg"
            make_base_frame(im, base, logo)
            bases.append(base)
        segs.append(render_segment(i, bases, bar_png, logo_png, d, motion_counter, last=last))
        motion_counter += len(bases)
        durs.append(d)
        narr.append(mp3)

    video, total = build_video(segs, durs)
    audio = mix_audio(narr, durs, total)
    final = f"{WORK}/final.mp4"
    run(["ffmpeg", "-y", "-i", video, "-i", audio, "-c:v", "copy", "-c:a", "copy", "-shortest",
         "-movflags", "+faststart", final])
    log(f"video ready: {total:.0f}s, {os.path.getsize(final) / 1e6:.1f} MB")

    title = f"{label} मुख्य समाचार | हाम्रो चितवन"
    lines = "\n".join(f"• {s['headline']}" for s in stories)
    caption = f"{title}\n\n{lines}\n\n#हाम्रो_चितवन #नेपाल #समाचार #ताजा_खबर"
    if NO_POST:
        log("NO_POST=1 - not uploading")
        return
    post_facebook(final, title, caption, next_slot_time(now_npt))


if __name__ == "__main__":
    main()
