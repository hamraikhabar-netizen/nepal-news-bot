#!/usr/bin/env python3
"""
Nepal News Bot
OnlineKhabar + Setopati bata news tanne -> Gemini le chhanne/lekhne -> photo + voice
-> 16:9 video -> Facebook Page ma publish.
"""
import base64
import datetime as dt
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, features

# ----------------------------------------------------------------- CONFIG
ROOT = Path(__file__).parent
WORK = ROOT / "work"
WORK.mkdir(exist_ok=True)
HISTORY = ROOT / "posted.json"

LOGO = ROOT / "Logo.png.png"
MUSIC = ROOT / "for news .mp3"
WHOOSH = ROOT / "whoosh.mp3"
FONT_DIR = ROOT / "fonts"

FEEDS = [
    "https://www.onlinekhabar.com/feed",
    "https://www.setopati.com/feed",
]

# video ma news ko order yehi hunchha
QUOTA = [("politics", 4), ("accident", 2), ("international", 2), ("sports", 2)]
TOTAL = 10
MIN_NEWS = int(os.getenv("MIN_NEWS", "6"))  # yo bhanda kam news bhayo bhane video banaudaina

GEMINI_KEY = os.environ["GEMINI_API_KEY"]
# Model band bhayo bhane (404) agali ko try garchha. GEMINI_MODEL env le pahile try hunchha.
GEMINI_MODELS = [m for m in [os.getenv("GEMINI_MODEL"), "gemini-3.7-flash", "gemini-3.6-flash",
                             "gemini-3.5-flash", "gemini-3.5-flash-lite"] if m]
FB_PAGE_ID = os.environ["FB_PAGE_ID"]
FB_PAGE_TOKEN = os.environ["FB_PAGE_TOKEN"]
DRY_RUN = os.getenv("DRY_RUN") == "1"  # 1 bhane Facebook ma post nagari video matra banaucha

# Gemini TTS (Nepali support chha). Sagar/Hemkala prayog hudaina.
TTS_MODELS = [m for m in [os.getenv("TTS_MODEL"), "gemini-3.8-flash-tts",
                          "gemini-3.8-flash-lite-tts"] if m]
TTS_VOICE = os.getenv("TTS_VOICE", "Kore")  # Kore/Orus/Alnilam = firm, Charon = informative
TTS_STYLE = os.getenv("TTS_STYLE", "professional Nepali television news anchor, clear, confident "
                                   "and authoritative, speaking at a calm, unhurried, measured pace with natural short pauses "
                                   "between sentences")
VOICE_SPEED = float(os.getenv("VOICE_SPEED", "0.95"))  # 1.0 = normal, 0.95 = ali haulo, 1.1 = tez
PUBLISH_HOURS = (7, 14, 19)  # din ko 3 patak: bihan 7, diuso 2, beluki 7 (Nepal time)
W, H, FPS = 1280, 720, 30
NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
S = requests.Session()
S.headers.update(UA)


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------- HISTORY
def load_history():
    try:
        return json.loads(HISTORY.read_text())
    except Exception:
        return []


def save_history(h):
    HISTORY.write_text(json.dumps(h[-600:], ensure_ascii=False, indent=0))


# ----------------------------------------------------------------- SCRAPE
def clean(t):
    return re.sub(r"\s+", " ", BeautifulSoup(t or "", "html.parser").get_text(" ")).strip()


def fetch_entries():
    out, cutoff = [], time.time() - 22 * 3600
    for url in FEEDS:
        try:
            r = S.get(url, timeout=25)
            feed = feedparser.parse(r.content)
            n = 0
            for e in feed.entries[:45]:
                ts = time.mktime(e.published_parsed) if getattr(e, "published_parsed", None) else time.time()
                if ts < cutoff:
                    continue
                out.append({"title": clean(e.get("title")), "link": e.get("link"),
                            "summary": clean(e.get("summary")), "ts": ts})
                n += 1
            log(f"[feed] {url}: {n} items")
        except Exception as ex:
            log(f"[feed] FAILED {url}: {ex}")
    out.sort(key=lambda x: -x["ts"])
    return out


BAD_IMG = ("logo", "placeholder", "default", "no-image", "noimage", "avatar", "favicon")


def enrich(item):
    """Article page bata photo + text tanne. Photo nabhe None return."""
    try:
        r = S.get(item["link"], timeout=25)
        soup = BeautifulSoup(r.text, "lxml")

        def meta(p):
            t = soup.find("meta", attrs={"property": p}) or soup.find("meta", attrs={"name": p})
            return t.get("content") if t else None

        img_url = meta("og:image") or meta("twitter:image")
        if not img_url:
            return None
        img_url = urljoin(item["link"], img_url)
        if any(b in img_url.lower() for b in BAD_IMG):
            return None
        ir = S.get(img_url, timeout=25)
        img = Image.open(io.BytesIO(ir.content)).convert("RGB")
        if img.width < 600 or img.height < 340:
            return None
        paras = " ".join(clean(p.get_text()) for p in soup.select("article p, .entry-content p, p")[:8])
        text = (clean(meta("og:description") or "") + " " + paras).strip()[:900]
        item["text"] = text or item["summary"]
        item["image"] = img
        return item
    except Exception as ex:
        log(f"[enrich] skip {item['link']}: {ex}")
        return None


# ----------------------------------------------------------------- GEMINI
def gemini_json(prompt):
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    last = None
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for i in range(3):
            try:
                r = requests.post(url, params={"key": GEMINI_KEY}, json=body, timeout=180)
                if r.status_code == 404:
                    last = f"{model}: 404 (model chhaina)"
                    log(f"[gemini] {last}")
                    break  # arko model try garne
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                txt = re.sub(r"^```(?:json)?|```$", "", txt.strip()).strip()
                log(f"[gemini] {model} use bhayo")
                return json.loads(txt)
            except Exception as ex:
                last = f"{model}: {ex}"
                log(f"[gemini] {last}")
                time.sleep(5 * (i + 1))
    raise RuntimeError(f"Gemini failed: {last}")


def analyse(items):
    listing = "\n".join(f'{i}. TITLE: {it["title"]}\n   TEXT: {it["text"][:450]}' for i, it in enumerate(items))
    prompt = f"""You are the editor of a Nepali news video channel. Below are news items (Nepali).
For EVERY item return an object with:
- id: the number
- category: one of "politics" (Nepal national politics/government), "accident" (accidents, disasters, crime, deaths in Nepal),
  "international" (world news), "sports", or "other"
- importance: integer 1-10 (10 = most important for Nepali viewers). If two items report the SAME event, give the weaker one importance 0.
- headline: Nepali, MAX 6 words (under 38 characters), very short, simple and instantly understandable TV lower-third headline. Say clearly WHO/WHAT happened (e.g. "प्रधानमन्त्री ओलीले गरे ... घोषणा"), no vague wording, no quotes, no trailing full stop
- narration: pure formal Nepali (शुद्ध नेपाली) in Devanagari, exactly as a TV news anchor reads it: 2 short sentences (25-35 words). Avoid English/Hindi words, abbreviations and digits (write numbers in Nepali words). Use ONLY facts in the item. Do not invent anything.
Return a JSON array only.

NEWS:
{listing}"""
    data = gemini_json(prompt)
    out = []
    for d in data:
        try:
            it = items[int(d["id"])]
            if d["category"] in dict(QUOTA) and int(d["importance"]) > 0 and d["headline"] and d["narration"]:
                it.update(category=d["category"], importance=int(d["importance"]),
                          headline=d["headline"].strip(), narration=d["narration"].strip())
                out.append(it)
        except Exception:
            continue
    return out


def select(items):
    rank = {c: i for i, (c, _) in enumerate(QUOTA)}
    chosen = []
    for c, q in QUOTA:
        pool = sorted([i for i in items if i["category"] == c], key=lambda x: -x["importance"])
        chosen += pool[:q]
    if len(chosen) < TOTAL:  # kunai category ko kami bhaye arko bata bharne
        left = sorted([i for i in items if i not in chosen],
                      key=lambda x: (rank[x["category"]] > 2, -x["importance"]))
        chosen += left[:TOTAL - len(chosen)]
    chosen.sort(key=lambda x: (rank[x["category"]], -x["importance"]))
    return chosen[:TOTAL]


# ----------------------------------------------------------------- IMAGES
def compose_bg(img, out):
    TW, TH = 2560, 1440
    if img.width / img.height >= 1.45:
        bg = ImageOps.fit(img, (TW, TH), Image.LANCZOS)
    else:  # portrait/square photo: blurred background + sharp photo bich ma
        bg = ImageOps.fit(img, (TW, TH), Image.LANCZOS).filter(ImageFilter.GaussianBlur(35))
        bg = Image.eval(bg, lambda v: int(v * 0.6))
        s = min(TW / img.width, TH / img.height)
        fg = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
        bg.paste(fg, ((TW - fg.width) // 2, (TH - fg.height) // 2))
    bg.save(out, quality=93)


def find_font():
    cands = []
    for ext in ("ttf", "otf"):
        cands += glob.glob(str(FONT_DIR / f"**/*.{ext}"), recursive=True)
    cands.sort(key=lambda p: (("bold" not in p.lower()), p))
    if cands:
        return cands[0]
    noto = glob.glob("/usr/share/fonts/**/NotoSansDevanagari-Bold.ttf", recursive=True)
    if noto:
        return noto[0]
    raise RuntimeError("Devanagari font bhetiyena (fonts/ folder ma .ttf rakhnus)")


FONT_PATH = find_font()
if not features.check("raqm"):
    log("WARNING: raqm chhaina - Nepali akshar bigrana sakchha. libraqm0 libfribidi0 install garnus.")


def load_font(size):
    try:
        return ImageFont.truetype(FONT_PATH, size, layout_engine=ImageFont.Layout.RAQM)
    except Exception:
        return ImageFont.truetype(FONT_PATH, size)


# --- lower-third (purano video jastai: sano bar, wipe-in, text fade, chamak)
BAR_H, CH_W = 72, 76     # lower third ko height / chevron box ko width
REG_Y, REG_H = 575, 135  # lower third ko region (y=575 dekhi 135px)
BAR_Y = 28               # region bhitra bar ko y  (bar ~ y 603-675)
LINE_H = 5               # bar tala ko pahelo rekha
VSTART = 0.8             # clip bhitra voice suru hune samay
ANIM_START = 0.7         # lower third aaune samay (transition ko tail sakiyepachhi)
EXIT_T = 0.35            # lower third band hune samay
CHEV_FRAMES = 27         # chevron animation ko ek chakra (0.9s)

# transition.mp4 = green-screen chevron transition (repo ko root ma rakhnus)
def _find_transition():
    for pat in ("transition*.mp4", "*.mp4"):  # naam jun sukai bhaye pani repo ko mp4 le kaam garchha
        for f in sorted(ROOT.glob(pat)):
            if f.name != "news_video.mp4":
                return f
    return ROOT / "transition.mp4"


TR_FILE = _find_transition()
# tapaiko transition.mp4 bhaye tyo; nabhaye code le banaeko news-style chevron transition
USE_FILE = TR_FILE.exists() and os.getenv("BUILTIN_TRANSITION") != "1"
TR_SLOW = float(os.getenv("TRANSITION_SLOW", "1.3"))  # 1.0 = asal speed, 1.3 = 30% haulo
TR_BASE_CUT = 0.6 if USE_FILE else 0.56
TR_CUT = TR_BASE_CUT * TR_SLOW  # yo bela screen pura dhakinchha (yehi bela clip badalinchha)
TR_KEY = "0x00D903"      # transition file ko green rang
BT_DIR = WORK / "builtin_tr"
BT_FRAMES = int(round(1.2 * TR_SLOW * FPS))  # built-in transition ko lambai


def _eio(p):
    p = min(1.0, max(0.0, p))
    return 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2


def make_builtin_transition():
    """3 layer chevron wipe (kalo -> seto -> rato) - news channel style. RGBA PNG sequence."""
    shutil.rmtree(BT_DIR, ignore_errors=True)
    BT_DIR.mkdir(parents=True)
    S2 = 2  # smooth kinara ko lagi 2x ma banayera sano garne
    w, h = W * S2, H * S2
    hk = h // 2  # 45 degree chevron
    colors = [(12, 12, 14), (255, 255, 255), (200, 16, 46)]  # agadi dekhi: kalo, seto, rato
    enter_d, enter_delay, hold_end, peel_d, peel_delay = 0.38, 0.06, 0.62, 0.38, 0.06
    x_start, x_end = -hk - 20, w // S2 + 20

    def poly(xf, xb):
        xf, xb = xf * S2, xb * S2
        pts = [(xf, 0), (xf + hk, h // 2), (xf, h), (xb, h), (xb + hk, h // 2), (xb, 0)]
        return pts

    for k in range(BT_FRAMES):
        t = k / FPS / TR_SLOW  # haulo banaune
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for i, col in enumerate(colors):
            xf = x_start + (x_end - x_start) * _eio((t - i * enter_delay) / enter_d)
            # rato (sabai mathi) pahile udchha, tespachhi seto, ani kalo
            j = len(colors) - 1 - i
            xb = x_start + (x_end - x_start) * _eio((t - hold_end - j * peel_delay) / peel_d)
            xb = max(xb, x_start - 2000) if t >= hold_end else x_start - 2000
            if xb >= xf:
                continue
            d.polygon(poly(xf, xb), fill=col + (255,))
        img.resize((W, H), Image.LANCZOS).save(BT_DIR / f"t{k:03d}.png", compress_level=1)


def make_base(out):
    """Static layer: tala gradient + logo."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for y in range(440, H):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, int(160 * (y - 440) / (H - 440))))
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        s_ = 100 / logo.height
        logo = logo.resize((int(logo.width * s_), 100), Image.LANCZOS)
        ov.alpha_composite(logo, (W - logo.width - 30, 22))
    ov.save(out)


def build_bar(headline):
    """Text ko lambai anusar bar ko width auto-fit hunchha (chevron alag draw hunchha)."""
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_tw = W - 2 * 70 - CH_W - 24 - 34
    size = 44
    font = load_font(size)
    while size > 30 and tmp.textlength(headline, font=font) > max_tw:
        size -= 2
        font = load_font(size)
    words = headline.split()
    while tmp.textlength(headline, font=font) > max_tw and len(words) > 3:
        words.pop()
        headline = " ".join(words)
    tw = int(tmp.textlength(headline, font=font))
    bw = CH_W + 26 + tw + 34
    bar = Image.new("RGBA", (bw, BAR_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(bar)
    d.rectangle([CH_W, 0, bw, BAR_H], fill=(200, 16, 46, 255))
    d.rectangle([0, 0, CH_W, BAR_H], fill=(255, 255, 255, 255))
    txt = Image.new("RGBA", (bw, BAR_H), (0, 0, 0, 0))
    ImageDraw.Draw(txt).text((CH_W + 26, BAR_H // 2), headline, font=font,
                             fill=(255, 255, 255, 255), anchor="lm")
    return bar, txt


def _ease(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 3


def _mix(c1, c2, u):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * u) for i in range(3))


def chevron_layer(alpha_k, cph):
    """3 ota triangle (chevron) daya tira daudine animation. cph = 0..1 chakra ko position."""
    lay = Image.new("RGBA", (CH_W, BAR_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    sp = 24
    for i in range(-1, 5):
        x = -8 + i * sp + cph * sp
        cx = x + 8
        edge = min(cx / 12.0, (CH_W - cx) / 12.0, 1.0)  # kinara ma haraudai/aaudai
        if edge <= 0:
            continue
        col = _mix((255, 193, 7), (200, 16, 46), min(1, max(0, cx / CH_W)))  # peloo -> rato
        a = int(255 * edge * alpha_k)
        d.line([(x, 21), (x + 15, BAR_H // 2), (x, BAR_H - 21)], fill=col + (a,), width=8, joint="curve")
    return lay


def bar_frame(bar, txt, t, out=0.0, gloss=None, cph=0.0):
    """Bar BICH ma rahanchha. t = aaune animation (sec), out = 0..1 jaane animation."""
    bw = bar.width
    bx = (W - bw) // 2
    full = bar.copy()
    ck = _ease((t - 0.3) / 0.3) * (1 - min(1, out * 2))
    if ck > 0:
        full.alpha_composite(chevron_layer(ck, cph), (0, 0))
    reg = Image.new("RGBA", (W, REG_H), (0, 0, 0, 0))
    k = _ease(t / 0.5) * (1 - _ease(out))           # bar bichbata duita tarf phailinchha / simtinchha
    w = int(bw * k)
    if w > 0:
        off = (bw - w) // 2
        reg.alpha_composite(full.crop((off, 0, off + w, BAR_H)), (bx + off, BAR_Y))
    kl = _ease((t - 0.25) / 0.5) * (1 - _ease(out))  # tala ko pahelo rekha
    wl = int(bw * kl)
    if wl > 0:
        ImageDraw.Draw(reg).rectangle(
            [bx + (bw - wl) // 2, BAR_Y + BAR_H, bx + (bw + wl) // 2, BAR_Y + BAR_H + LINE_H],
            fill=(255, 193, 7, 255))
    ta = _ease((t - 0.35) / 0.4) * (1 - min(1, out * 2.5))  # text tala bata mathi uthera fade-in
    if ta > 0:
        tl = txt.copy()
        tl.putalpha(tl.getchannel("A").point(lambda v: int(v * ta)))
        layer = Image.new("RGBA", bar.size, (0, 0, 0, 0))
        layer.paste(tl, (0, int((1 - _ease((t - 0.35) / 0.4)) * 18)), tl)
        reg.alpha_composite(layer, (bx, BAR_Y))
    if gloss is not None:  # bar mathi chamak (sheen)
        x = int(-70 + (bw + 140) * gloss)
        m = Image.new("L", bar.size, 0)
        ImageDraw.Draw(m).polygon([(x, 0), (x + 46, 0), (x + 20, BAR_H), (x - 26, BAR_H)], fill=85)
        m = ImageChops.multiply(m, bar.getchannel("A"))
        gl = Image.new("RGBA", bar.size, (255, 255, 255, 0))
        gl.putalpha(m)
        reg.alpha_composite(gl, (bx, BAR_Y))
    return reg


def write_bar_sequence(headline, dur, outdir, exit_start):
    shutil.rmtree(outdir, ignore_errors=True)
    outdir.mkdir(parents=True)
    bar, txt = build_bar(headline)
    cache = {}

    def get(key, fn):
        if key not in cache:
            p = outdir / f"u_{key}.png"
            fn().save(p, compress_level=1)
            cache[key] = p
        return cache[key]

    for k in range(int(dur * FPS) + 2):
        ta = k / FPS
        t = ta - ANIM_START
        ph = k % CHEV_FRAMES
        cph = ph / CHEV_FRAMES
        if t < 0:
            src = get("blank", lambda: Image.new("RGBA", (W, REG_H), (0, 0, 0, 0)))
        elif ta >= exit_start:
            o = min(1, (ta - exit_start) / EXIT_T)
            src = get(f"o{k}", lambda o=o, cph=cph: bar_frame(bar, txt, 9, out=o, cph=cph))
        elif t < 0.9:
            src = get(f"i{k}", lambda t=t, cph=cph: bar_frame(bar, txt, t, cph=cph))
        else:
            g = (t - 0.9 - 1.2) % 2.8  # har 2.8s ma ek patak chamak
            if 0 <= g < 0.5:
                gi = int(g * FPS)
                src = get(f"g{gi}_{ph}", lambda g=g, cph=cph: bar_frame(bar, txt, 9, gloss=g / 0.5, cph=cph))
            else:
                src = get(f"s{ph}", lambda cph=cph: bar_frame(bar, txt, 9, cph=cph))
        shutil.copyfile(src, outdir / f"f{k:04d}.png")


# ----------------------------------------------------------------- AUDIO (Gemini TTS)
def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout.strip())


TS_PATH = WORK / "transition_sound.wav"
TS_VOL = float(os.getenv("TRANSITION_SOUND_VOL", "1.0"))


def sound_peak(path):
    """Sound file ko sabai bhanda tez awaj kati second ma chha."""
    import array
    import wave
    wav = WORK / "ts_an.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-ac", "1",
                    "-ar", "8000", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        fr = w.getframerate()
        data = array.array("h", w.readframes(w.getnframes()))
    win = int(fr * 0.02)
    env = [sum(abs(x) for x in data[i:i + win]) for i in range(0, len(data) - win, win)]
    sm = [sum(env[max(0, i - 2):i + 3]) / len(env[max(0, i - 2):i + 3]) for i in range(len(env))]
    return min(1.5, sm.index(max(sm)) * 0.02)


def make_transition_sound(out):
    """News-style transition sound: swoosh (badhdai) -> gahiro IMPACT (screen pura dhakda) -> sting -> swish.
    Impact transition ko TR_CUT second ma parchha."""
    pre = TR_CUT
    post = 0.9
    ms = int(pre * 1000)
    k2 = (1900 - 220) / (2 * pre)
    ins = [
        f"aevalsrc='(random(0)*2-1)*0.55*pow(t/{pre:.3f},2.4)':s=44100:d={pre:.3f}",                 # 0 riser (hawa)
        f"aevalsrc='0.17*sin(2*PI*(220*t+{k2:.3f}*t*t))*pow(t/{pre:.3f},1.6)':s=44100:d={pre:.3f}",   # 1 riser (tone)
        "aevalsrc='0.95*sin(2*PI*(55+45*exp(-t*16))*t)*exp(-t*4.2)':s=44100:d=1.0",                  # 2 boom
        "aevalsrc='(random(0)*2-1)*0.8*exp(-t*38)':s=44100:d=0.25",                                  # 3 click
        "aevalsrc='0.14*(sin(2*PI*1046.5*t)+0.6*sin(2*PI*1568*t)+0.3*sin(2*PI*2093*t))*exp(-t*6.5)':s=44100:d=0.9",  # 4 sting
        f"aevalsrc='(random(0)*2-1)*0.5*exp(-t*3.0)*(1-exp(-t*45))':s=44100:d={post}",              # 5 swish
    ]
    fc = (
        "[0]highpass=f=1800,lowpass=f=9000[r0];[1]anull[r1];"
        f"[2]lowpass=f=240,adelay={ms}:all=1[b];"
        f"[3]highpass=f=600,lowpass=f=7000,adelay={ms}:all=1[c];"
        f"[4]adelay={ms}:all=1[st];"
        f"[5]highpass=f=1400,lowpass=f=9000,volume=0.7,adelay={ms}:all=1[sw];"
        "[r0][r1][b][c][st][sw]amix=inputs=6:normalize=0:duration=longest,"
        "alimiter=limit=0.85:level=0,pan=stereo|c0=c0|c1=c0[o]"
    )
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for i in ins:
        cmd += ["-f", "lavfi", "-i", i]
    cmd += ["-filter_complex", fc, "-map", "[o]", "-ar", "44100", str(out)]
    subprocess.run(cmd, check=True)


def prepare_transition_sound():
    """Transition sound tayar garne (impact/peak transition ko cut ma parne).
    Priority: repo ko transition_sound.* > whoosh.mp3 > built-in news sound.
    Repo ko sound lai transition video ko lambai ma fit garincha (suru-antim ko chuppi katera)."""
    custom = next(iter(sorted(ROOT.glob("transition_sound.*"))), None)
    if custom is None and WHOOSH.exists() and os.getenv("BUILTIN_SOUND") != "1":
        custom = WHOOSH
    if custom is None:
        make_transition_sound(TS_PATH)
        log("[sound] built-in news-style transition sound banyo")
        return TS_PATH

    tr_len = duration(TR_FILE) * TR_SLOW if USE_FILE else BT_FRAMES / FPS
    trimmed, fitted = WORK / "ts_trim.wav", WORK / "ts_fit.wav"
    sil = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(custom), "-af",
                    f"{sil},areverse,{sil},areverse,asetpts=PTS-STARTPTS", "-ac", "2", "-ar", "44100",
                    str(trimmed)], check=True)
    d0 = duration(trimmed)
    tempo = min(2.0, max(0.5, d0 / tr_len))  # sound lai transition ko lambai ma fit garne
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(trimmed), "-af",
                    f"atempo={tempo:.4f}", str(fitted)], check=True)
    tp = sound_peak(fitted)
    pre = TR_CUT
    af = (f"adelay={int((pre - tp) * 1000)}:all=1" if tp <= pre
          else f"atrim=start={tp - pre:.3f},asetpts=PTS-STARTPTS")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(fitted), "-af",
                    f"{af},atrim=0:{tr_len + 0.3:.3f}", "-ac", "2", "-ar", "44100", str(TS_PATH)], check=True)
    log(f"[sound] {custom.name}: {d0:.2f}s -> transition ({tr_len:.2f}s) ma fit, peak {tp:.2f}s, "
        f"cut ({pre:.2f}s) sanga milaiyo")
    return TS_PATH


def _clean_for_tts(text):
    text = re.sub(r"<[^>]*>", " ", text)  # TTS le tag lai bolna sakchha, hataune
    return re.sub(r"\s+", " ", text).strip()


def tts(text, out):
    """Gemini TTS bata Nepali voiceover. Fail bhaye Exception (arko voice use garne chhaina)."""
    text = _clean_for_tts(text)
    last = None
    for model in TTS_MODELS:
        body = {
            "model": model,
            "input": [{"type": "user_input", "content": [{
                "type": "text", "text": text,
                "annotations": [{"type": "speech_metadata", "style": TTS_STYLE}]}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": TTS_VOICE}]},
        }
        for attempt in range(5):
            try:
                r = requests.post("https://generativelanguage.googleapis.com/v1beta/interactions",
                                  headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=240)
                if r.status_code == 404:
                    last = f"{model}: 404"
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"{model}: {r.status_code}"
                    time.sleep(12 * (attempt + 1))
                    continue
                r.raise_for_status()
                audio = None
                for st in r.json().get("steps", []):
                    for c in st.get("content", []) or []:
                        if c.get("type") == "audio" and c.get("data"):
                            audio = c
                if not audio:
                    raise RuntimeError("response ma audio chhaina")
                raw = base64.b64decode(audio["data"])
                if raw[:4] == b"RIFF":
                    Path(out).write_bytes(raw)
                else:  # headerless PCM (24kHz mono 16-bit) bhaye wav banaune
                    pcm = Path(out).with_suffix(".pcm")
                    pcm.write_bytes(raw)
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", "24000",
                                    "-ac", "1", "-i", str(pcm), str(out)], check=True)
                if duration(out) < 1.0:
                    raise RuntimeError("audio dherai chhoto")
                log(f"[tts] {model} / {TTS_VOICE} ok")
                time.sleep(1.5)
                return
            except Exception as ex:
                last = f"{model}: {ex}"
                log(f"[tts] {last}")
                time.sleep(5)
    raise RuntimeError(f"Gemini TTS failed: {last}")


# ----------------------------------------------------------------- VIDEO
def render_clip(idx, item, voice, vdur, last):
    bg, base, clip = WORK / f"bg{idx}.jpg", WORK / f"base{idx}.png", WORK / f"clip{idx}.mp4"
    seq = WORK / f"seq{idx}"
    compose_bg(item["image"], bg)
    make_base(base)
    vend = VSTART + vdur
    # clip ko antim: voice sakiye -> bar band -> transition suru -> TR_CUT ma clip badalinchha
    dur = vend + 1.0 if last else vend + 0.25 + TR_CUT
    write_bar_sequence(item["headline"], dur, seq, exit_start=vend)
    nfr = int(dur * FPS)
    if idx % 2 == 0:   # zoom IN, photo baya bata daya tira slide
        zexpr = "min(1+0.00045*on,1.16)"
    else:              # zoom OUT, photo baya bata daya tira slide
        zexpr = "max(1.16-0.00045*on,1.0)"
    ms = int(VSTART * 1000)
    fc = (
        f"[0:v]zoompan=z='{zexpr}':x='(iw-iw/zoom)*min(on/{nfr},1)':y='(ih-ih/zoom)/2'"
        f":d=1:s={W}x{H}:fps={FPS}[z];"
        "[z][1:v]overlay=0:0[a1];"
        f"[a1][2:v]overlay=0:{REG_Y},format=yuv420p[v];"
        f"[3:a]loudnorm=I=-16:TP=-1.5:LRA=11,atempo={VOICE_SPEED},aresample=44100,"
        f"adelay={ms}|{ms},apad=whole_dur={dur:.2f},atrim=0:{dur:.2f}[a]"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", str(bg),
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", str(base),
         "-framerate", str(FPS), "-i", str(seq / "f%04d.png"),
         "-i", str(voice),
         "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-r", str(FPS),
         "-c:a", "aac", "-ar", "44100", "-ac", "2", str(clip)],
        check=True)
    return clip, dur


def build_video(items):
    # 1) voice sabai news ko; voice banna nasakeko news chhodiyo
    ready = []
    for it in items:
        voice = WORK / f"vo{len(ready)}.wav"
        try:
            tts(it["narration"], voice)
            ready.append((it, voice, duration(voice) / VOICE_SPEED))
        except Exception as ex:
            log(f"[video] voice banena, news chhodiyo: {it['headline']} ({ex})")
    if len(ready) < MIN_NEWS:
        raise RuntimeError(f"Voice bhako news {len(ready)} matra - video banena")

    # 2) har news ko clip
    rendered = [render_clip(i, it, v, vd, i == len(ready) - 1) for i, (it, v, vd) in enumerate(ready)]
    clips = [c for c, _ in rendered]
    durs = [d for _, d in rendered]
    n = len(clips)

    # 3) jodne: hard cut + tyo thau ma chevron transition overlay (green key) + whoosh + music
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    ts_path = prepare_transition_sound()
    cmd += ["-i", str(ts_path)]
    nxt = n + 1
    has_tr = True  # transition hamesha hunchha (file ya built-in)
    if USE_FILE:
        log(f"[transition] file prayog: {TR_FILE.name}")
        tr_src = ["-i", str(TR_FILE)]
        tr_prep = f"colorkey=color={TR_KEY}:similarity=0.28:blend=0.06,format=yuva420p"
    else:
        log("[transition] transition.mp4 chhaina - built-in chevron transition prayog")
        make_builtin_transition()
        tr_src = ["-framerate", str(FPS), "-i", str(BT_DIR / "t%03d.png")]
        tr_prep = "format=rgba"
    tr_mul = TR_SLOW if USE_FILE else 1.0  # file bhaye haulo banaune; built-in pahilai haulo
    tr_idx, intro_idx = [], None
    intro_ss = TR_BASE_CUT if USE_FILE else TR_CUT  # file: asal samay; built-in: pahilai haulo bhaisakeko
    cmd += ["-ss", f"{intro_ss}"] + tr_src  # suru ko transition: pura dhakiyeko bela dekhi
    intro_idx = nxt
    nxt += 1
    for _ in range(n - 1):
        cmd += tr_src
        tr_idx.append(nxt)
        nxt += 1
    has_music = MUSIC.exists()
    if has_music:
        cmd += ["-stream_loop", "-1", "-i", str(MUSIC)]
        music_idx = nxt

    fc = ["".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]"]
    cuts, acc = [], 0.0
    for d in durs[:-1]:
        acc += d
        cuts.append(acc)
    total = sum(durs)

    vprev = "vc"
    if has_tr:  # pahilo news ma pani transition: chevron haru khulera news dekhinchha
        fc.append(f"[{intro_idx}:v]{tr_prep},setpts=(PTS-STARTPTS)*{tr_mul}[tin]")
        fc.append(f"[{vprev}][tin]overlay=eof_action=pass:format=auto[vin]")
        vprev = "vin"
    for j, cut in enumerate(cuts):
        st = cut - TR_CUT
        fc.append(f"[{tr_idx[j]}:v]{tr_prep},setpts=(PTS-STARTPTS)*{tr_mul}+{st:.3f}/TB[t{j}]")
        fc.append(f"[{vprev}][t{j}]overlay=eof_action=pass:format=auto[vo{j}]")
        vprev = f"vo{j}"
    fc.append(f"[{vprev}]format=yuv420p[vout]")

    # transition sound: IMPACT transition ko cut (pura dhakiyeko bela) mai parchha
    fc.append(f"[{n}:a]asplit={n}" + "".join(f"[w{k}]" for k in range(n)))
    mix_in = ["[ac]"]
    all_cuts = [0.0] + cuts  # 0.0 = pahilo news ko suru ko transition
    for k, cut in enumerate(all_cuts):
        st = cut - TR_CUT
        skip, delay = max(0.0, -st), max(0.0, st)
        ms = int(delay * 1000)
        src = f"w{n - 1}" if k == 0 else f"w{k - 1}"
        fc.append(f"[{src}]atrim=start={skip:.3f},asetpts=PTS-STARTPTS,"
                  f"adelay={ms}:all=1,volume={TS_VOL}[ww{k}]")
        mix_in.append(f"[ww{k}]")
    if has_music:
        fc.append(f"[{music_idx}:a]volume=0.10[bgm]")
        mix_in.append("[bgm]")
    fc.append("".join(mix_in) + f"amix=inputs={len(mix_in)}:duration=first:normalize=0,"
              "alimiter=limit=0.95:level=0[aout]")

    final = ROOT / "news_video.mp4"
    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]",
            "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(final)]
    subprocess.run(cmd, check=True)
    return final, [it for it, _, _ in ready]


# ----------------------------------------------------------------- FACEBOOK
def next_slot():
    """Aaghi ko 7:00 / 14:00 / 19:00 (Nepal time) - 60 min bhitra bhaye schedule garne."""
    now = dt.datetime.now(NPT)
    slots = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in PUBLISH_HOURS]
    slots.append(slots[0] + dt.timedelta(days=1))
    target = next(s for s in slots if s > now)
    mins = (target - now).total_seconds() / 60
    return target if 11 <= mins <= 60 else None  # Facebook le min 10 min aghi matra schedule linchha


def publish(video, items):
    now = dt.datetime.now(NPT)
    period = "बिहानको" if now.hour < 12 else ("दिउँसोको" if now.hour < 17 else "बेलुकाको")
    title = f"{period} १० मुख्य समाचार"
    lines = [title, ""] + [f"{i+1}. {it['headline']}" for i, it in enumerate(items)]
    lines += ["", "#NepalNews #Nepal #SamacharNepal"]
    data = {"access_token": FB_PAGE_TOKEN, "title": title, "description": "\n".join(lines)}
    slot = next_slot()
    if slot:
        data.update(published="false", scheduled_publish_time=str(int(slot.timestamp())))
        log(f"[fb] schedule gareko: {slot}")
    else:
        log("[fb] turuntai publish")
    with open(video, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/v21.0/{FB_PAGE_ID}/videos",
                          data=data, files={"source": f}, timeout=1800)
    log("[fb]", r.status_code, r.text[:300])
    r.raise_for_status()


# ----------------------------------------------------------------- MAIN
def main():
    hist = set(load_history())
    entries = [e for e in fetch_entries() if e["link"] and e["link"] not in hist][:80]
    log(f"[main] {len(entries)} naya news")
    with ThreadPoolExecutor(8) as ex:
        items = [i for i in ex.map(enrich, entries) if i]
    log(f"[main] photo bhako news: {len(items)}")  # photo nabhako chhodiyo
    if len(items) < MIN_NEWS:
        sys.exit("Photo bhako news pugena, video banena.")
    items = analyse(items[:60])
    chosen = select(items)
    log("[main] chosen:")
    for c in chosen:
        log(f"   [{c['category']}] {c['headline']}")
    if len(chosen) < MIN_NEWS:
        sys.exit("Chhaniyeko news kam bhayo, video banena.")
    video, chosen = build_video(chosen)
    log(f"[main] video tayar: {video} ({duration(video):.0f}s), {len(chosen)} news")
    if DRY_RUN:
        log("[main] DRY_RUN - Facebook ma post gareko chhaina")
        return
    publish(video, chosen)
    save_history(list(hist) + [c["link"] for c in chosen])


if __name__ == "__main__":
    main()
