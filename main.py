#!/usr/bin/env python3
"""Hamro Chitwan - 7AM / 7PM news video bot (Onlinekhabar + Setopati -> Facebook)."""
import os, re, sys, glob, subprocess, calendar, datetime as dt
import numpy as np, cv2, requests
from PIL import Image, ImageDraw, ImageFont, features

# ------------------------------------------------------------------ config
W, H, FPS = 1920, 1080, 30
HOURS, N = 10, 10                     # pachhillo 10 ghanta, 10 ota news
QUOTA = {"politics": 4, "accident": 2, "world": 2, "sports": 2}   # video ko order pani yehi
MAX_CHARS = 650                       # ek news ko body kati samma padne (pura वाक्य मा रोकिन्छ)
MIN_SHOW, TRANS = 6.0, 0.8
NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))
OUT = "out"; os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) HamroChitwanBot"}
TEST = os.getenv("TEST") == "1"
VOICE = os.getenv("VOICE", "1") == "1"

FEEDS = {
    "अनलाइनखबर": ["https://www.onlinekhabar.com/feed"],
    "सेतोपाटी": ["https://www.setopati.com/feed"],
}
CATS = {   # keyword -> title ma 2/3 point, tags ma 3 point
    "politics": ["कांग्रेस", "एमाले", "माओवादी", "रास्वपा", "राप्रपा", "जसपा", "संसद", "प्रतिनिधिसभा",
                 "निर्वाचन", "सभामुख", "ओली", "देउवा", "प्रचण्ड", "बालेन", "लामिछाने", "मन्त्रिपरिषद्", "नेपाल सरकार"],
    "accident": ["दुर्घटना", "मृत्यु", "मृत", "घाइते", "आगलागी", "बाढी", "पहिरो", "भूकम्प", "हत्या", "बेपत्ता", "विमान"],
    "world": ["अमेरिका", "चीन", "भारत", "रुस", "युक्रेन", "इजरायल", "गाजा", "इरान", "बेलायत", "जापान",
              "ट्रम्प", "मोदी", "संयुक्त राष्ट्र", "पाकिस्तान", "बंगलादेश", "अन्तर्राष्ट्रिय", "पुटिन", "नेतान्याहु"],
    "sports": ["क्रिकेट", "फुटबल", "खेलाडी", "विश्वकप", "एसियन", "साफ", "गोल", "म्याच", "पदक", "स्वर्ण", "खेल"],
}
WEIGHT = {"politics": 2, "accident": 2, "world": 3, "sports": 2}
GENERIC_POL = ["सरकार", "मन्त्री", "प्रधानमन्त्री", "राष्ट्रपति", "दल", "नेता"]      # +1 matra
TAGHINT = {"politics": ["राजनीति"], "accident": ["दुर्घटना"], "world": ["अन्तर्राष्ट्रिय", "विश्व"], "sports": ["खेलकुद", "खेल"]}

# ------------------------------------------------------------------ fonts
def font(size):
    for p in ["fonts/Mukta-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(p):
            eng = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
            return ImageFont.truetype(p, size, layout_engine=eng)
    raise SystemExit("font bhetiyena")

# ------------------------------------------------------------------ text helpers
def toks(s): return set(re.findall(r"[\u0900-\u097F]{2,}", s))
def sim(a, b):
    x, y = toks(a), toks(b)
    return len(x & y) / max(1, len(x | y))

MONTHS = "बैशाख|वैशाख|जेठ|असार|साउन|श्रावण|भदौ|असोज|कात्तिक|कार्तिक|मंसिर|पुस|माघ|फागुन|चैत"
DATELINE = re.compile(rf"^\W*[^।\n]{{0,40}}?(?:{MONTHS})[^।\n–—]{{0,30}}?\s*[।–—]\s*")
def strip_dateline(t):
    """'२१ मंसिर, काठमाडौं ।' / 'काठमाडौं, मंसिर २१ –' jasto suruko thau+miti hataune."""
    t = t.strip(); m = DATELINE.match(t)
    if m and m.end() <= 60: return t[m.end():].strip()
    m = re.match(r"^[\(\[]?[^।\n,]{2,20}[\)\]]?\s*[–—]\s*", t) or re.match(r"^[^।\n,\s]{2,15}(?:\s[^।\n,\s]{2,15})?\s*।\s+(?=\S)", t)
    return t[m.end():].strip() if m else t

def trim(text):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= MAX_CHARS: return text
    cut = text[:MAX_CHARS]; k = cut.rfind("।")
    return cut[:k + 1] if k > 100 else cut

def short_headline(title, body):
    t = re.sub(r"\s*[|\-–—]\s*(अनलाइनखबर|सेतोपाटी|Onlinekhabar|Setopati).*$", "", title).strip()
    key = os.getenv("ANTHROPIC_API_KEY")
    if key and len(t) > 45:                       # optional: Claude le chhoto ra pura banaidinchha
        try:
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=30,
                headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": os.getenv("HEADLINE_MODEL", "claude-haiku-5-5"), "max_tokens": 100,
                      "messages": [{"role": "user", "content":
                          "यो नेपाली समाचारको हेडलाइन ४५ अक्षर भित्र, पूरा अर्थ दिने गरी छोटो बनाउनुहोस्। "
                          "हेडलाइन मात्र लेख्नुहोस्।\nहेडलाइन: " + t + "\nसमाचार: " + body[:400]}]})
            s = r.json()["content"][0]["text"].strip().strip('"“”')
            if 8 < len(s) <= 70: return s
        except Exception as e:
            print("shorten fail", e)
    return t

# ------------------------------------------------------------------ news
def fetch_news():
    import feedparser
    items = []
    for src, urls in FEEDS.items():
        for u in urls:
            try:
                d = feedparser.parse(requests.get(u, headers=UA, timeout=30).content)
            except Exception as e:
                print("feed fail", u, e); continue
            n = max(len(d.entries), 1)
            for i, e in enumerate(d.entries):
                if not e.get("published_parsed"): continue
                pub = dt.datetime.fromtimestamp(calendar.timegm(e.published_parsed), dt.timezone.utc)
                img = None
                for m in list(e.get("media_content", [])) + list(e.get("media_thumbnail", [])):
                    img = m.get("url") or img
                items.append(dict(src=src, title=re.sub(r"\s+", " ", e.title).strip(), link=e.link, pub=pub,
                                  tags=" ".join(t.get("term", "") for t in e.get("tags", [])), rss_img=img, pos=1 - i / n))
    return items

def classify(a):
    sc = {c: sum(WEIGHT[c] for w in ws if w in a["title"]) + sum(3 for w in ws if w in a["tags"]) for c, ws in CATS.items()}
    sc["politics"] += sum(1 for w in GENERIC_POL if w in a["title"])
    for c, hs in TAGHINT.items():
        if any(h in a["tags"] for h in hs): sc[c] += 5
    best = max(sc, key=lambda c: sc[c])
    return best if sc[best] > 0 else None

BAD = ("थप पढ्नुहोस्", "यो पनि पढ्नुहोस्", "सम्बन्धित समाचार", "फेसबुक", "ट्विटर", "ADVERTISEMENT", "तपाईंको प्रतिक्रिया", "सेयर")
def enrich(a):
    """photo + body dubai bhetiyo bhane True; natra news skip."""
    from bs4 import BeautifulSoup
    try:
        soup = BeautifulSoup(requests.get(a["link"], headers=UA, timeout=30).text, "html.parser")
    except Exception as e:
        print("page fail", a["link"], e); a["failed"] = True; return False
    box = None
    for sel in [".ok18-single-post-content-wrap", ".editor-box", ".news-content", ".post-content", "article"]:
        box = soup.select_one(sel)
        if box and box.find("p"): break
    ps = [p.get_text(" ", strip=True) for p in (box.find_all("p") if box else [])]
    ps = [p for p in ps if len(p) > 25 and not any(b in p for b in BAD)]
    body = trim(strip_dateline(" ".join(ps)))
    urls = []
    og = soup.find("meta", property="og:image")
    if og and og.get("content"): urls.append(og["content"])
    if a.get("rss_img"): urls.append(a["rss_img"])
    img = None
    for u in urls:
        try:
            im = cv2.imdecode(np.frombuffer(requests.get(u, headers=UA, timeout=30).content, np.uint8), cv2.IMREAD_COLOR)
            if im is not None and im.shape[1] >= 400: img = cover(im); break
        except Exception:
            pass
    if img is None or len(body) < 80:
        a["failed"] = True; return False
    a.update(image=img, body=body, head=short_headline(a["title"], body))
    return True

def select(items):
    now = dt.datetime.now(dt.timezone.utc)
    pool = [a for a in items if (now - a["pub"]).total_seconds() <= HOURS * 3600]
    for a in pool:
        a["cat"] = classify(a); a["score"] = a["pos"] - (0.5 if len(a["title"]) > 80 else 0)
        if any(b["src"] != a["src"] and sim(a["title"], b["title"]) > 0.3 for b in pool): a["score"] += 1.5
    pool = sorted([a for a in pool if a["cat"]], key=lambda a: -a["score"])
    out = []
    def try_add(a):
        if a.get("failed") or any(sim(a["title"], c["title"]) > 0.5 for c in out): return
        if enrich(a): out.append(a)
    for c, q in QUOTA.items():
        for a in [x for x in pool if x["cat"] == c]:
            if sum(1 for o in out if o["cat"] == c) >= q: break
            try_add(a)
    for a in pool:
        if len(out) >= N: break
        if a not in out: try_add(a)
    order = {c: i for i, c in enumerate(QUOTA)}
    return sorted(out, key=lambda a: (order[a["cat"]], -a["score"]))[:N]

# ------------------------------------------------------------------ images
def cover(img, w=W, h=H):
    ih, iw = img.shape[:2]; s = max(w / iw, h / ih)
    r = cv2.resize(img, (int(iw * s) + 1, int(ih * s) + 1), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    y, x = (r.shape[0] - h) // 2, (r.shape[1] - w) // 2
    return r[y:y + h, x:x + w]

def brand_bg():
    g = np.zeros((H, W, 3), np.uint8)
    for x in range(W):
        t = x / W; g[:, x] = (int(90 - 50 * t), int(20 + 10 * t), int(130 - 50 * t))
    return g

# ------------------------------------------------------------------ overlay (headline bar, chevrons, logo)
BX0, BX1, BY1 = 250, 1670, 1040
def grad_red(w, h):
    xs = np.linspace(0, 1, w)[None, :]; ys = np.linspace(0, 1, h)[:, None]
    r = np.clip(120 + 110 * (1 - np.abs(xs - 0.5) * 1.1) + 25 * (1 - ys), 0, 255)
    a = np.zeros((h, w, 3), np.uint8); a[..., 0] = r; a[..., 1] = 8 + 10 * (1 - ys); a[..., 2] = 12
    return Image.fromarray(a, "RGB")

def wrap(d, text, f, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw or not cur: cur = t
        else: lines.append(cur); cur = w
    return lines + [cur]

def make_overlay(headline, src_tag=None):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    cw = 250; avail = BX1 - (BX0 + cw) - 70
    size = 56                                            # 1 line ma aaune bhaye 1 line, natra 2 line (kahile kaatdaina)
    while size > 44 and d.textlength(headline, font=font(size)) > avail: size -= 2
    f = font(size)
    if d.textlength(headline, font=f) <= avail: lines, bh = [headline], 90
    else:
        size = 48
        while True:
            f = font(size); lines = wrap(d, headline, f, avail)
            if len(lines) <= 2 or size <= 34: break
            size -= 2
        bh = 135
    by0 = BY1 - bh
    d.polygon([(BX0, by0), (BX0 + cw, by0), (BX0 + cw - 35, BY1), (BX0, BY1)], fill=(236, 236, 236, 255))
    red = grad_red(BX1 - (BX0 + cw - 35), bh).convert("RGBA"); mask = Image.new("L", red.size, 0)
    ImageDraw.Draw(mask).polygon([(35, 0), (red.width, 0), (red.width, bh), (0, bh)], fill=255)
    img.paste(red, (BX0 + cw - 35, by0), mask)
    my = by0 + bh // 2
    for k, col in enumerate([(230, 20, 20), (245, 130, 20), (250, 200, 30)]):
        x = BX0 + 35 + k * 52
        d.polygon([(x, my - 36), (x + 26, my - 36), (x + 62, my), (x + 26, my + 36), (x, my + 36), (x + 36, my)], fill=col + (255,))
    cx = (BX0 + cw + BX1) // 2; lh = int(size * 1.3)
    for i, ln in enumerate(lines):
        cy = my - 4 + int((i - (len(lines) - 1) / 2) * lh)
        d.text((cx + 2, cy + 3), ln, font=f, fill=(0, 0, 0, 150), anchor="mm")
        d.text((cx, cy), ln, font=f, fill=(255, 255, 255, 255), anchor="mm")
    if os.path.exists("Logo.png"):
        lg = Image.open("Logo.png").convert("RGBA"); s = 120 / lg.height
        img.alpha_composite(lg.resize((int(lg.width * s), 120)), (40, 30))
    if src_tag:
        f2 = font(36); tw = d.textlength(src_tag, font=f2)
        d.rounded_rectangle((W - tw - 100, 36, W - 36, 100), 14, fill=(200, 0, 0, 230))
        d.text((W - 68 - tw / 2, 68), src_tag, font=f2, fill=(255, 255, 255, 255), anchor="mm")
    a = np.asarray(img).astype(np.float32)
    ov, al = a[..., 2::-1].copy(), a[..., 3:4] / 255.0
    return [(y0, y1, ov[y0:y1], al[y0:y1]) for y0, y1 in ((0, 130), (H - 190, H))]   # sirf bar + logo ko thau

class Seg:
    def __init__(self, base, headline, tag, dur):
        self.base, self.dur = base, dur
        self.regions = make_overlay(headline, tag)
    def frame(self, t):
        z = 1 + 0.07 * min(t / self.dur, 1)             # slow zoom
        cw, ch = int(W / z), int(H / z); x, y = (W - cw) // 2, (H - ch) // 2
        f = cv2.resize(self.base[y:y + ch, x:x + cw], (W, H), interpolation=cv2.INTER_LINEAR)
        for y0, y1, ov, a in self.regions:
            f[y0:y1] = (f[y0:y1] * (1 - a) + ov * a).astype(np.uint8)
        return f

COLS = [(255, 27, 106), (255, 124, 74), (208, 255, 125), (224, 255, 192)]
def transition(old, new, p):
    p = p * p * (3 - 2 * p); S = 640; bw = S // 4
    L = int(W - p * (W + S)); out = old.copy()
    if L + S < W: out[:, max(L + S, 0):] = new[:, max(L + S, 0):]
    for i, c in enumerate(COLS):
        a, b = max(L + i * bw, 0), min(L + (i + 1) * bw, W)
        if a < b: out[:, a:b] = c
    return out

# ------------------------------------------------------------------ voice
def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)

def tts(text, path):
    r = subprocess.run(["edge-tts", "--voice", "ne-NP-SagarNeural", "--rate=+5%", "--text", text, "--write-media", path],
                       capture_output=True)
    return r.returncode == 0 and os.path.exists(path) and probe(path) > 0

# ------------------------------------------------------------------ build
def build(news):
    segs, voices, t0 = [], [], 0.0
    for k, n in enumerate(news):
        vp = f"{OUT}/v{k}.mp3"; dur = MIN_SHOW; lead = 0.4 if k == 0 else TRANS + 0.1
        if VOICE and not TEST and n.get("body") and tts(n["body"], vp):       # body matra padne (headline text ma matra)
            dur = max(MIN_SHOW, lead + probe(vp) + TRANS + 0.2); voices.append((vp, t0 + lead))
        segs.append((t0, Seg(n["image"], n["head"], "स्रोत: " + n["src"], dur)))
        t0 += dur - TRANS
    total = t0 + TRANS
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    flt, labels, idx = [], [], 1
    for vp, st in voices:
        cmd += ["-i", vp]; ms = int(st * 1000)
        flt.append(f"[{idx}:a]adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[a{idx}]"); labels.append(f"[a{idx}]"); idx += 1
    if glob.glob("music.mp3"):
        cmd += ["-stream_loop", "-1", "-i", "music.mp3"]
        flt.append(f"[{idx}:a]volume=0.10,aformat=sample_rates=44100:channel_layouts=stereo[a{idx}]"); labels.append(f"[a{idx}]"); idx += 1
    cmd += ["-t", f"{total:.2f}"]
    if labels:
        flt.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,afade=t=out:st={total-1.5:.2f}:d=1.5[aout]")
        cmd += ["-filter_complex", ";".join(flt), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-movflags", "+faststart", f"{OUT}/news.mp4"]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fi in range(int(total * FPS)):
        T = fi / FPS
        act = [(s0, s) for s0, s in segs if s0 <= T < s0 + s.dur]
        if len(act) >= 2:
            (a0, a), (b0, b) = act[0], act[-1]
            fr = transition(a.frame(T - a0), b.frame(T - b0), min((T - b0) / TRANS, 1))
        else:
            s0, s = act[0] if act else segs[-1]; fr = s.frame(min(T - s0, s.dur))
        ff.stdin.write(fr.tobytes())
    ff.stdin.close(); ff.wait()
    return f"{OUT}/news.mp4"

# ------------------------------------------------------------------ facebook
def post_facebook(path, news, greeting):
    pid, tok = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    lines = [greeting, ""] + [f"{i}. {n['head']}" for i, n in enumerate(news, 1)] + \
            ["", "स्रोत: अनलाइनखबर, सेतोपाटी", "#हाम्रोचितवन #नेपालीसमाचार"]
    with open(path, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/v19.0/{pid}/videos",
                          data={"access_token": tok, "title": greeting, "description": "\n".join(lines)},
                          files={"source": f}, timeout=1800)
    print(r.status_code, r.text); r.raise_for_status()

if __name__ == "__main__":
    greeting = "हाम्रो चितवन - बिहानको मुख्य समाचार" if dt.datetime.now(NPT).hour < 12 else "हाम्रो चितवन - साँझको मुख्य समाचार"
    if TEST:
        news = [dict(head=h, src="अनलाइनखबर", image=brand_bg(), body="")
                for h in ["छोटो हेडलाइन", "यो अलि लामो हेडलाइन हो जसले दुई लाइन लिन सक्छ र पूरा देखिनुपर्छ भन्ने परीक्षण गर्छ"]]
    else:
        news = select(fetch_news())
        if len(news) < 3: sys.exit("photo + body bhayeko news pugena, video banaiyena")
    video = build(news)
    if not TEST: post_facebook(video, news, greeting)
