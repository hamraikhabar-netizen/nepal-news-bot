# Hamraikhabar Nepal News Bot
# Reference style: full-frame news photos/video, red lower-third, yellow/white chevrons,
# navy/red diagonal wipe transition, slow zoom, Nepali narration, scheduled Facebook Page upload.

import os, re, sys, time, html, json, calendar, asyncio, subprocess, io
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests, feedparser, numpy as np
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps, features

# ---------------- USER SETTINGS ----------------
PAGE_NAME = os.getenv("PAGE_NAME", "हाम्रो खबर")
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "10"))
MAX_STORIES = int(os.getenv("MAX_STORIES", "10"))
W, H, FPS = 1280, 720, 25
NPT = timezone(timedelta(hours=5, minutes=45))
VOICE = os.getenv("EDGE_VOICE", "ne-NP-HemkalaNeural")
SPEECH_RATE = os.getenv("SPEECH_RATE", "+0%")
WORK = Path("work")
WORK.mkdir(exist_ok=True)

FEEDS = [
    ("अनलाइनखबर", "https://www.onlinekhabar.com/feed"),
    ("सेतोपाटी", "https://www.setopati.com/feed"),
]
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

# User-requested order. Accident matching is checked before sports/world.
CATEGORY_ORDER = ["राष्ट्रिय समाचार", "दुर्घटना तथा विपद्", "अन्तर्राष्ट्रिय समाचार", "खेलकुद"]
ACCIDENT = """दुर्घटना सडक दुर्घटना बस दुर्घटना मोटरसाइकल ठक्कर ट्रक आगलागी आगो डुबेर डुबान पहिरो बाढी भूकम्प
विमान दुर्घटना हेलिकप्टर दुर्घटना मृत्यु घाइते उद्धार विस्फोट चट्याङ करन्ट हराइरहेका बेपत्ता"""
SPORTS = """खेलकुद क्रिकेट फुटबल भलिबल बास्केटबल विश्वकप आईसीसी एन्फा क्यान गोल विकेट ओलम्पिक खेलाडी
लिग प्रतियोगिता टेनिस कबड्डी म्याराथन एनपीएल"""
WORLD = """अन्तर्राष्ट्रिय विदेश विश्व अमेरिका भारत चीन पाकिस्तान बंगलादेश श्रीलंका रुस रूस युक्रेन इजरायल
इरान गाजा प्यालेस्टाइन जापान दक्षिण कोरिया बेलायत फ्रान्स जर्मनी संयुक्त राष्ट्र ट्रम्प पुटिन मोदी"""

def log(*x):
    print(datetime.now(timezone.utc).isoformat(), *x, flush=True)

def font(size):
    paths = [
        "fonts/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC)
    raise RuntimeError("Nepali font not found. Keep fonts/NotoSansDevanagari-Bold.ttf in repository.")

def clean(s):
    return re.sub(r"\s+", " ", html.unescape(BeautifulSoup(str(s or ""), "html.parser").get_text(" ", strip=True))).strip()

def published_time(entry):
    stamp = entry.get("published_parsed") or entry.get("updated_parsed")
    if stamp:
        return datetime.fromtimestamp(calendar.timegm(stamp), tz=timezone.utc)
    return None

def classify(title, body):
    t = (title + " " + body).lower()
    if any(x.lower() in t for x in ACCIDENT.split()):
        return "दुर्घटना तथा विपद्"
    if any(x.lower() in t for x in SPORTS.split()):
        return "खेलकुद"
    if any(x.lower() in t for x in WORLD.split()):
        return "अन्तर्राष्ट्रिय समाचार"
    return "राष्ट्रिय समाचार"

def read_article(url):
    """Original article Open Graph photo + article text; no stock/third-party image fallback."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        image = ""
        for selector in ['meta[property="og:image"]', 'meta[name="twitter:image"]']:
            tag = soup.select_one(selector)
            if tag and tag.get("content"):
                image = urljoin(url, tag["content"])
                break
        paras = []
        for p in soup.select("article p, .entry-content p, .content p, .news-content p"):
            tx = clean(p.get_text(" ", strip=True))
            if len(tx) > 35:
                paras.append(tx)
            if sum(map(len, paras)) > 2600:
                break
        return image, " ".join(paras)[:3000]
    except Exception as e:
        log("Article fetch error:", url, str(e)[:160])
        return "", ""

def download_photo(url, out):
    try:
        r = requests.get(url, headers=HEADERS, timeout=35)
        r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        if im.width < 480 or im.height < 270:
            return False
        # Remove a thin edge only; keep the original news image.
        im = ImageOps.fit(im, (1280, 720), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
        im.save(out, quality=93)
        return True
    except Exception as e:
        log("Photo skipped:", str(e)[:140])
        return False

def fetch_news():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    pools = {c: [] for c in CATEGORY_ORDER}
    seen = set()
    for source, feed_url in FEEDS:
        try:
            res = requests.get(feed_url, headers=HEADERS, timeout=30)
            res.raise_for_status()
            parsed = feedparser.parse(res.content)
        except Exception as e:
            log("RSS error:", source, str(e)[:180])
            continue
        for entry in parsed.entries:
            title, link = clean(entry.get("title")), entry.get("link", "")
            stamp = published_time(entry)
            if not title or not link or not stamp or stamp < cutoff or stamp > datetime.now(timezone.utc) + timedelta(minutes=10):
                continue
            key = re.sub(r"\W+", "", title.lower())
            if key in seen:
                continue
            image_url, body = read_article(link)
            if not image_url:
                log("No original article photo; skipped:", title[:90])
                continue
            photo_path = WORK / f"photo_{len(seen):03d}.jpg"
            if not download_photo(image_url, photo_path):
                continue
            seen.add(key)
            rss_summary = clean(entry.get("summary", ""))
            cat = classify(title, body or rss_summary)
            pools[cat].append({
                "title": title, "body": body or rss_summary, "source": source,
                "link": link, "photo": str(photo_path), "published": stamp,
                "category": cat,
            })
        log(source, "RSS read complete")
    for c in CATEGORY_ORDER:
        pools[c].sort(key=lambda x: x["published"], reverse=True)

    # Round-robin sources within each category to avoid one publisher dominating.
    chosen = []
    for cat in CATEGORY_ORDER:
        group = pools[cat]
        while group and len(chosen) < MAX_STORIES:
            for src in ("अनलाइनखबर", "सेतोपाटी"):
                found = next((x for x in group if x["source"] == src), None)
                if found and len(chosen) < MAX_STORIES:
                    chosen.append(found)
                    group.remove(found)
        if len(chosen) >= MAX_STORIES:
            break
    log("Selected news:", len(chosen), "within last", LOOKBACK_HOURS, "hours")
    return chosen

def shorten(title):
    # Shorten only by cutting; do not invent a new headline or add facts.
    words = title.split()
    return title if len(words) <= 13 else " ".join(words[:13]) + "…"

async def tts(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate=SPEECH_RATE).save(path)

def make_voice(items):
    clips, durations = [], []
    for i, item in enumerate(items):
        path = str(WORK / f"voice_{i:02d}.mp3")
        narration = item["title"] + "।"
        log("Voice:", item["title"][:70])
        asyncio.run(tts(narration, path))
        wav = str(WORK / f"voice_{i:02d}.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-ar", "44100", "-ac", "2", wav], check=True)
        raw_duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", wav], text=True).strip())
        target_duration = max(5.0, raw_duration + 1.2)
        padded = str(WORK / f"voice_{i:02d}_padded.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af", "apad",
                        "-t", f"{target_duration:.3f}", "-ar", "44100", "-ac", "2",
                        "-c:a", "pcm_s16le", padded], check=True)
        clips.append(padded)
        durations.append(target_duration)
    return clips, durations

def fit_text(draw, text, max_width, start=34, minimum=22):
    size = start
    while size >= minimum:
        f = font(size)
        if draw.textlength(text, font=f) <= max_width:
            return f, text
        size -= 2
    f = font(minimum)
    while text and draw.textlength(text + "…", font=f) > max_width:
        text = text[:-1]
    return f, text + "…"

def make_frame(item, image, t, duration):
    # Full-screen image with slow zoom (same visual grammar as reference).
    zoom = 1.0 + 0.045 * min(1.0, t / max(duration, 0.1))
    zw, zh = int(W * zoom), int(H * zoom)
    bg = image.resize((zw, zh), Image.Resampling.LANCZOS)
    x, y = (zw - W)//2, (zh - H)//2
    bg = bg.crop((x, y, x+W, y+H)).convert("RGBA")
    d = ImageDraw.Draw(bg, "RGBA")

    # subtle source credit at upper-right
    credit = "स्रोत: " + item["source"]
    d.rounded_rectangle((W-255, 18, W-18, 55), radius=5, fill=(0,0,0,145))
    d.text((W-30, 25), credit, font=font(18), fill="white", anchor="ra")

    # Reference lower-third red strip and yellow/white chevrons
    y0, bh = 626, 72
    d.rectangle((0, y0-3, W, H), fill=(0,0,0,45))
    d.rectangle((54, y0, 158, y0+bh), fill=(255,255,255,255))
    for i, color in enumerate([(255,190,0,255),(255,120,0,255),(205,20,35,255)]):
        xx = 68 + i*25
        d.polygon([(xx,y0+16),(xx+15,y0+16),(xx+34,y0+36),(xx+15,y0+56),(xx,y0+56),(xx+18,y0+36)], fill=color)
    d.rectangle((158, y0, W-55, y0+bh), fill=(190,14,28,248))
    d.rectangle((158, y0, W-55, y0+5), fill=(130,5,15,255))
    headline = item["short"]
    f, text = fit_text(d, headline, W-158-55-42, 34, 23)
    d.text(((158+W-55)//2, y0+bh//2+1), text, font=f, fill="white", anchor="mm",
           stroke_width=1, stroke_fill=(75,0,0,255))
    return bg.convert("RGB")

def transition_frame(old, new, p):
    # Diagonal navy/red wipe similar to the uploaded reference video.
    p = max(0.0, min(1.0, p))
    out = old.copy()
    cut = int(W * p)
    if cut > 0:
        out.paste(new.crop((0,0,cut,H)), (0,0))
    overlay = Image.new("RGBA", (W,H), (0,0,0,0))
    d = ImageDraw.Draw(overlay)
    x = cut
    d.polygon([(x-100,0),(x+70,0),(x-70,H),(x-240,H)], fill=(12,22,75,255))
    d.polygon([(x-120,0),(x-108,0),(x-278,H),(x-290,H)], fill=(205,16,30,255))
    return Image.alpha_composite(out.convert("RGBA"), overlay).convert("RGB")

def build_video(items, out="news.mp4"):
    clips, durations = make_voice(items)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "concat", "-safe", "0",
           "-i", str(WORK / "audio_list.txt"), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
           "-shortest", "-movflags", "+faststart", out]
    with open(WORK / "audio_list.txt", "w") as f:
        for c in clips:
            f.write(f"file '{Path(c).resolve()}'\n")
    # Join narration first; then mix the existing news background music if present.
    voice_join = str(WORK / "voice_join.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i",
                    str(WORK / "audio_list.txt"), "-c:a", "libmp3lame", "-q:a", "3", voice_join], check=True)
    cmd[cmd.index(str(WORK / "audio_list.txt"))] = voice_join

    music = next((p for p in ["for news .mp3", "News background.mp3", "whoosh.mp3"] if os.path.exists(p)), None)
    if music:
        # Mix music quietly under narration, looped for full length.
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", voice_join,
               "-stream_loop", "-1", "-i", music,
               "-filter_complex", "[1:a]volume=1.0[v];[2:a]volume=0.10,lowpass=f=8000[m];[v][m]amix=inputs=2:duration=first:normalize=0[a]",
               "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
               "-shortest", "-movflags", "+faststart", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        previous = None
        for i, item in enumerate(items):
            image = Image.open(item["photo"]).convert("RGB")
            dur = durations[i]
            frames = max(1, int(dur * FPS))
            first = make_frame(item, image, 0, dur)
            if previous is not None:
                for k in range(10):
                    tr = transition_frame(previous, first, (k+1)/10)
                    proc.stdin.write(tr.tobytes())
            for n in range(frames):
                frame = make_frame(item, image, n/FPS, dur)
                proc.stdin.write(frame.tobytes())
                if n == frames-1:
                    previous = frame
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("FFmpeg video render failed")
    except Exception:
        try: proc.stdin.close()
        except Exception: pass
        proc.kill()
        raise
    return out

def next_slot():
    now = datetime.now(NPT)
    slots = [(now + timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0)
             for d in (0,1) for h in (7,19)]
    return next(s for s in slots if s > now + timedelta(minutes=15))

def upload_facebook(path, items, when):
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    lines = [f"{i}. {x['title']} ({x['source']})\n{x['link']}" for i,x in enumerate(items,1)]
    description = "आजका मुख्य समाचार\n\n" + "\n\n".join(lines) + "\n\nसमाचार स्रोत: Onlinekhabar र Setopati"
    data = {"access_token": token, "description": description,
            "published": "false", "scheduled_publish_time": int(when.timestamp())}
    with open(path, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/v21.0/{page}/videos",
                          data=data, files={"source": f}, timeout=1800)
    log("Facebook response:", r.status_code, r.text[:800])
    r.raise_for_status()
    log("Facebook video scheduled:", r.json().get("id"))

def main():
    if not features.check("raqm"):
        raise RuntimeError("libraqm missing; install libraqm0 and libfribidi0.")
    when = next_slot()
    items = fetch_news()
    if len(items) < 3:
        raise SystemExit(f"१० घण्टाभित्र फोटोसहित कम्तीमा ३ समाचार भेटिएनन् ({len(items)} भेटिए)। Upload रोकियो।")
    for x in items:
        x["short"] = shorten(x["title"])
    video = build_video(items)
    log("Video ready:", video, "| stories:", len(items))
    if "--post" in sys.argv:
        upload_facebook(video, items, when)

if __name__ == "__main__":
    main()
