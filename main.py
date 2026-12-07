#!/usr/bin/env python3
"""Hamro Chitwan - 7AM / 7PM news video bot (Onlinekhabar + Setopati -> Facebook)."""
import os, re, sys, glob, subprocess, calendar, datetime as dt
import numpy as np, cv2, requests
from PIL import Image, ImageDraw, ImageFont, features

# ------------------------------------------------------------------ config
W, H, FPS = 1920, 1080, 30
HOURS, N = 10, 10            # last 10 hrs, 10 news
MIN_SHOW, TRANS, INTRO = 5.5, 0.8, 3.5
NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))
OUT = "out"; os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) HamroChitwanBot"}
TEST = os.getenv("TEST") == "1"             # offline layout test
VOICE = os.getenv("VOICE", "1") == "1"      # Nepali voice-over (edge-tts)

FEEDS = {
    "अनलाइनखबर": ["https://www.onlinekhabar.com/feed"],
    "सेतोपाटी": ["https://www.setopati.com/feed"],
}
CATS = {
    "politics": ["प्रधानमन्त्री", "राष्ट्रपति", "मन्त्री", "सरकार", "संसद", "कांग्रेस", "एमाले",
                 "माओवादी", "निर्वाचन", "प्रम", "राजनीति", "नेता", "दल", "सभामुख", "ओली", "देउवा", "प्रचण्ड"],
    "accident": ["दुर्घटना", "मृत्यु", "मृत", "घाइते", "आगलागी", "बाढी", "पहिरो", "भूकम्प",
                 "हत्या", "बेपत्ता", "विमान", "बस", "ट्रक", "प्रहरी", "समाज"],
    "world": ["अमेरिका", "चीन", "भारत", "रुस", "युक्रेन", "इजरायल", "गाजा", "इरान", "बेलायत",
              "जापान", "ट्रम्प", "मोदी", "संयुक्त राष्ट्र", "पाकिस्तान", "बंगलादेश", "अन्तर्राष्ट्रिय", "विश्व"],
    "sports": ["क्रिकेट", "फुटबल", "खेल", "खेलाडी", "विश्वकप", "एसियन", "साफ", "गोल", "म्याच", "पदक", "स्वर्ण"],
}

# ------------------------------------------------------------------ fonts
def font(size):
    for p in ["fonts/Mukta-Bold.ttf",
              "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(p):
            eng = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
            return ImageFont.truetype(p, size, layout_engine=eng)
    raise SystemExit("font bhetiyena")

# ------------------------------------------------------------------ news
def toks(s): return set(re.findall(r"[\u0900-\u097F]{2,}", s))
def sim(a, b):
    x, y = toks(a), toks(b)
    return len(x & y) / max(1, len(x | y))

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
                                  tags=" ".join(t.get("term", "") for t in e.get("tags", [])),
                                  rss_img=img, pos=1 - i / n))
    return items

def pick(items):
    now = dt.datetime.now(dt.timezone.utc)
    pool = [i for i in items if (now - i["pub"]).total_seconds() <= HOURS * 3600]
    if len(pool) < N:                                    # kam bhaye 24 ghanta samma
        pool = [i for i in items if (now - i["pub"]).total_seconds() <= 24 * 3600]
    for a in pool:
        text = a["title"] + " " + a["tags"]
        a["cats"] = [c for c, ws in CATS.items() if any(w in text for w in ws)]
        a["score"] = a["pos"] + (1 if a["cats"] else 0)
        if any(b["src"] != a["src"] and sim(a["title"], b["title"]) > 0.3 for b in pool):
            a["score"] += 1.5                            # duita site ma aayeko = famous
    pool.sort(key=lambda a: -a["score"])
    chosen = []
    def add(a):
        if a not in chosen and not any(sim(a["title"], c["title"]) > 0.5 for c in chosen):
            chosen.append(a)
    for cat in CATS:                                     # prati category 2 ota
        k = 0
        for a in pool:
            if cat in a["cats"] and a not in chosen:
                add(a); k += 1
            if k == 2: break
    for a in pool: add(a)
    return sorted(chosen[:N], key=lambda a: -a["score"])

# ------------------------------------------------------------------ images
def cover(img, w=W, h=H):
    ih, iw = img.shape[:2]; s = max(w / iw, h / ih)
    r = cv2.resize(img, (int(iw * s) + 1, int(ih * s) + 1), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    y, x = (r.shape[0] - h) // 2, (r.shape[1] - w) // 2
    return r[y:y + h, x:x + w]

def brand_bg(seed=0):
    g = np.zeros((H, W, 3), np.uint8)
    for x in range(W):
        t = x / W
        g[:, x] = (int(90 - 50 * t), int(20 + 10 * t), int(130 - 50 * t))
    return g

def get_image(it):
    urls = []
    try:
        from bs4 import BeautifulSoup
        m = BeautifulSoup(requests.get(it["link"], headers=UA, timeout=30).text, "html.parser") \
            .find("meta", property="og:image")
        if m and m.get("content"): urls.append(m["content"])
    except Exception as e:
        print("og:image fail", e)
    if it.get("rss_img"): urls.append(it["rss_img"])
    for u in urls:
        try:
            im = cv2.imdecode(np.frombuffer(requests.get(u, headers=UA, timeout=30).content, np.uint8), cv2.IMREAD_COLOR)
            if im is not None and im.shape[1] >= 400: return cover(im)
        except Exception:
            pass
    return brand_bg()

# ------------------------------------------------------------------ overlay (red headline bar, chevrons, logo)
BX0, BX1, BY0, BY1 = 250, 1670, 950, 1040
def grad_red(w, h):
    xs = np.linspace(0, 1, w)[None, :]; ys = np.linspace(0, 1, h)[:, None]
    mid = 1 - np.abs(xs - 0.5) * 1.1                       # maddhya ma jhilkine
    r = 120 + 110 * mid + 25 * (1 - ys); r = np.clip(r, 0, 255)
    a = np.zeros((h, w, 3), np.uint8)
    a[..., 0] = r; a[..., 1] = 8 + 10 * (1 - ys); a[..., 2] = 12
    return Image.fromarray(a, "RGB")

def make_overlay(headline, src_tag=None):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    bh, cw = BY1 - BY0, 250
    # grey-white chevron box (slanted right edge)
    d.polygon([(BX0, BY0), (BX0 + cw, BY0), (BX0 + cw - 35, BY1), (BX0, BY1)], fill=(236, 236, 236, 255))
    # red gradient body
    red = grad_red(BX1 - (BX0 + cw - 35), bh).convert("RGBA")
    mask = Image.new("L", red.size, 0)
    ImageDraw.Draw(mask).polygon([(35, 0), (red.width, 0), (red.width, bh), (0, bh)], fill=255)
    img.paste(red, (BX0 + cw - 35, BY0), mask)
    # 3 chevrons: red, orange, yellow
    for k, col in enumerate([(230, 20, 20), (245, 130, 20), (250, 200, 30)]):
        x = BX0 + 35 + k * 52
        d.polygon([(x, BY0 + 18), (x + 26, BY0 + 18), (x + 62, BY0 + bh // 2), (x + 26, BY1 - 18), (x, BY1 - 18),
                   (x + 36, BY0 + bh // 2)], fill=col + (255,))
    # headline text auto-fit
    cx = (BX0 + cw + BX1) // 2; avail = BX1 - (BX0 + cw) - 70; size = 56; text = headline
    while size > 36 and ImageDraw.Draw(img).textlength(text, font=font(size)) > avail: size -= 2
    f = font(size)
    while ImageDraw.Draw(img).textlength(text, font=f) > avail and len(text) > 10: text = text[:-2].rstrip() + "…"
    cy = (BY0 + BY1) // 2 - 4
    d.text((cx + 2, cy + 3), text, font=f, fill=(0, 0, 0, 150), anchor="mm")
    d.text((cx, cy), text, font=f, fill=(255, 255, 255, 255), anchor="mm")
    # logo (top-left)
    if os.path.exists("Logo.png"):
        lg = Image.open("Logo.png").convert("RGBA"); s = 120 / lg.height
        img.alpha_composite(lg.resize((int(lg.width * s), 120)), (40, 30))
    # source tag (top-right)
    if src_tag:
        f2 = font(36); tw = d.textlength(src_tag, font=f2)
        d.rounded_rectangle((W - tw - 100, 36, W - 36, 100), 14, fill=(200, 0, 0, 230))
        d.text((W - 68 - tw / 2, 68), src_tag, font=f2, fill=(255, 255, 255, 255), anchor="mm")
    a = np.asarray(img).astype(np.float32)
    return a[..., 2::-1].copy(), a[..., 3:4] / 255.0       # BGR, alpha

# ------------------------------------------------------------------ segments + transition
class Seg:
    def __init__(self, base, headline, tag, dur):
        self.base, self.dur = base, dur
        self.ov, self.a = make_overlay(headline, tag)
    def frame(self, t):
        z = 1 + 0.07 * min(t / self.dur, 1)                  # slow zoom (Ken Burns)
        cw, ch = int(W / z), int(H / z); x, y = (W - cw) // 2, (H - ch) // 2
        f = cv2.resize(self.base[y:y + ch, x:x + cw], (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
        return (f * (1 - self.a) + self.ov * self.a).astype(np.uint8)

COLS = [(255, 27, 106), (255, 124, 74), (208, 255, 125), (224, 255, 192)]   # purple, blue, mint, pale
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
    r = subprocess.run(["edge-tts", "--voice", "ne-NP-SagarNeural", "--text", text, "--write-media", path],
                       capture_output=True)
    return r.returncode == 0 and os.path.exists(path) and probe(path) > 0

# ------------------------------------------------------------------ build
def build(news, greeting):
    segs, voices, t0 = [], [], 0.0
    plan = [dict(title=greeting, tag=None, img=brand_bg(), say=greeting, dur=INTRO)] + \
           [dict(title=n["title"], tag="स्रोत: " + n["src"], img=None, say=n["title"], dur=MIN_SHOW, n=n) for n in news]
    for k, p in enumerate(plan):
        vp = f"{OUT}/v{k}.mp3"
        if VOICE and not TEST and tts(p["say"], vp):
            p["dur"] = max(p["dur"], probe(vp) + 0.9); voices.append((vp, t0 + 0.35))
        img = p["img"] if p["img"] is not None else (get_image(p["n"]) if not TEST else brand_bg())
        segs.append((t0, Seg(img, p["title"], p["tag"], p["dur"])))
        t0 += p["dur"] - TRANS
    total = t0 + TRANS
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    flt, labels, idx = [], [], 1
    for vp, st in voices:
        cmd += ["-i", vp]; ms = int(st * 1000)
        flt.append(f"[{idx}:a]adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[a{idx}]"); labels.append(f"[a{idx}]"); idx += 1
    music = next(iter(glob.glob("music.mp3")), None)
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        flt.append(f"[{idx}:a]volume=0.12,aformat=sample_rates=44100:channel_layouts=stereo[a{idx}]"); labels.append(f"[a{idx}]"); idx += 1
    cmd += ["-t", f"{total:.2f}"]
    if labels:
        flt.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,afade=t=out:st={total-1.5:.2f}:d=1.5[aout]")
        cmd += ["-filter_complex", ";".join(flt), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", f"{OUT}/news.mp4"]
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
    lines = [f"{greeting}", ""] + [f"{i}. {n['title']}" for i, n in enumerate(news, 1)] + \
            ["", "स्रोत: अनलाइनखबर, सेतोपाटी", "#हाम्रोचितवन #नेपालीसमाचार"]
    with open(path, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/v19.0/{pid}/videos",
                          data={"access_token": tok, "title": greeting, "description": "\n".join(lines)},
                          files={"source": f}, timeout=1800)
    print(r.status_code, r.text); r.raise_for_status()

if __name__ == "__main__":
    hr = dt.datetime.now(NPT).hour
    greeting = "शुभ प्रभात ! आजका मुख्य समाचार" if hr < 12 else "शुभ सन्ध्या ! आजका मुख्य समाचार"
    if TEST:
        news = [dict(title=f"परीक्षण समाचार शीर्षक नम्बर {i} — यो एउटा लामो हेडलाइन हो", src="अनलाइनखबर") for i in range(1, 4)]
    else:
        news = pick(fetch_news())
        if not news: sys.exit("news bhetiyena")
    video = build(news, greeting)
    if not TEST: post_facebook(video, news, greeting)
