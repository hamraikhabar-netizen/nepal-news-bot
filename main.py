#!/usr/bin/env python3
"""
Nepal News Bot
OnlineKhabar + Setopati bata news tanne -> Gemini le chhanne/lekhne -> photo + voice
-> 16:9 video -> Facebook Page ma publish.
"""
import asyncio
import datetime as dt
import glob
import io
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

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

TTS_VOICE = os.getenv("TTS_VOICE", "ne-NP-HemkalaNeural")  # ya ne-NP-SagarNeural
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
- headline: Nepali, max 9 words, punchy TV-style lower-third headline, no quotes, no trailing full stop
- narration: Nepali, 2 short sentences (25-35 words) for a news anchor to read aloud. Use ONLY facts in the item. Do not invent anything.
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
    TW, TH = 1920, 1080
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


def make_overlay(headline, out):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for y in range(430, H):  # tala kalo gradient
        d.line([(0, y), (W, y)], fill=(0, 0, 0, int(175 * (y - 430) / (H - 430))))
    bx, by, bw, bh = 50, 626, 1180, 66
    d.rectangle([bx + 62, by, bx + bw, by + bh], fill=(200, 16, 46, 255))
    d.rectangle([bx, by, bx + 62, by + bh], fill=(255, 255, 255, 255))
    for k, col in enumerate([(255, 193, 7), (255, 143, 0), (200, 16, 46)]):
        x = bx + 10 + k * 15
        d.line([(x, by + 17), (x + 13, by + bh // 2), (x, by + bh - 17)], fill=col, width=7, joint="curve")
    max_w = bw - 62 - 40
    size = 40
    font = load_font(size)
    while size > 24 and d.textlength(headline, font=font) > max_w:
        size -= 2
        font = load_font(size)
    words = headline.split()
    while d.textlength(headline, font=font) > max_w and len(words) > 3:
        words.pop()
        headline = " ".join(words)
    d.text((bx + 62 + 20, by + bh // 2), headline, font=font, fill=(255, 255, 255, 255), anchor="lm")
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA")
        s = 100 / logo.height
        logo = logo.resize((int(logo.width * s), 100), Image.LANCZOS)
        ov.alpha_composite(logo, (W - logo.width - 30, 22))
    ov.save(out)


# ----------------------------------------------------------------- AUDIO
async def _edge(text, out):
    import edge_tts
    await edge_tts.Communicate(text, TTS_VOICE, rate="+3%").save(out)


def tts(text, out):
    try:
        asyncio.run(_edge(text, out))
        if os.path.getsize(out) < 2000:
            raise RuntimeError("empty audio")
    except Exception as ex:
        log(f"[tts] edge-tts fail ({ex}), gTTS use garchhu")
        from gtts import gTTS
        gTTS(text, lang="ne").save(out)


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout.strip())


# ----------------------------------------------------------------- VIDEO
def render_clip(idx, item):
    bg, ov, voice, clip = (WORK / f"bg{idx}.jpg", WORK / f"ov{idx}.png",
                           WORK / f"vo{idx}.mp3", WORK / f"clip{idx}.mp4")
    compose_bg(item["image"], bg)
    make_overlay(item["headline"], ov)
    tts(item["narration"], voice)
    dur = max(duration(voice) + 0.9, 6.0)
    fc = (
        "[0:v]zoompan=z='min(1+0.0004*on,1.13)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d=1:s={W}x{H}:fps={FPS}[z];"
        "[z][1:v]overlay=0:0,format=yuv420p[v];"
        "[2:a]adelay=400|400[vo];"
        "[3:a]atrim=0:1.5,volume=0.55[wh];"
        f"[vo][wh]amix=inputs=2:duration=longest:normalize=0,aresample=44100,atrim=0:{dur:.2f}[a]"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", str(bg),
         "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", str(ov),
         "-i", str(voice), "-i", str(WHOOSH),
         "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", str(FPS),
         "-c:a", "aac", "-ar", "44100", "-ac", "2", str(clip)],
        check=True)
    return clip


def build_video(items):
    clips = [render_clip(i, it) for i, it in enumerate(items)]
    lst = WORK / "list.txt"
    lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    joined = WORK / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined)], check=True)
    final = ROOT / "news_video.mp4"
    if MUSIC.exists():
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined),
             "-stream_loop", "-1", "-i", str(MUSIC),
             "-filter_complex",
             "[1:a]volume=0.10[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]",
             "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
             "-movflags", "+faststart", "-shortest", str(final)], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined),
                        "-c", "copy", "-movflags", "+faststart", str(final)], check=True)
    return final


# ----------------------------------------------------------------- FACEBOOK
def next_slot():
    """Aaghi ko 7:00 / 19:00 (Nepal time) - 60 min bhitra bhaye schedule garne."""
    now = dt.datetime.now(NPT)
    slots = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in (7, 19)]
    slots.append(slots[0] + dt.timedelta(days=1))
    target = next(s for s in slots if s > now)
    mins = (target - now).total_seconds() / 60
    return target if 11 <= mins <= 60 else None  # Facebook le min 10 min aghi matra schedule linchha


def publish(video, items):
    now = dt.datetime.now(NPT)
    period = "बिहानको" if now.hour < 13 else "बेलुकाको"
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
    video = build_video(chosen)
    log(f"[main] video tayar: {video} ({duration(video):.0f}s)")
    if DRY_RUN:
        log("[main] DRY_RUN - Facebook ma post gareko chhaina")
        return
    publish(video, chosen)
    save_history(list(hist) + [c["link"] for c in chosen])


if __name__ == "__main__":
    main()
