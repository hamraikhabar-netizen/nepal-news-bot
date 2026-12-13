"""Auto Khabar: RSS -> animated video -> Facebook Page (7 AM / 7 PM Nepal time)."""
import asyncio, calendar, html, io, os, random, re, subprocess, sys, time, wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser, numpy as np, requests
from PIL import Image, ImageDraw, ImageFont, features

# ====== SETTINGS ======
PAGE_NAME = "हाम्रो खबर"          # aafno page ko naam
FEEDS = {"अनलाइनखबर": "https://www.onlinekhabar.com/feed",
         "सेतोपाटी": "https://www.setopati.com/feed"}
W, H, FPS = 1280, 720, 25
NPT = timezone(timedelta(hours=5, minutes=45))
# category: (kati ota, rang, keywords)
CATS = {
    "दुर्घटना": (2, (230, 110, 0), "दुर्घटना मृत्यु ज्यान घाइते पहिरो बाढी आगलागी भूकम्प"),
    "खेलकुद": (2, (0, 140, 80), "खेल क्रिकेट फुटबल एनपीएल विश्वकप गोल विकेट"),
    "अन्तर्राष्ट्रिय": (2, (30, 90, 200), "अन्तर्राष्ट्रिय विश्व अमेरिका भारत चीन रुस युक्रेन इरान इजरायल ट्रम्प"),
    "राजनीति": (4, (200, 16, 46), "राजनीति प्रधानमन्त्री मन्त्री संसद सरकार कांग्रेस एमाले माओवादी रास्वपा निर्वाचन पार्टी"),
}
FONT_DIRS = ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
             "fonts/NotoSansDevanagari-Bold.ttf"]


def font(size):
    for p in FONT_DIRS:
        if os.path.exists(p):
            return ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM)
    sys.exit("NotoSansDevanagari-Bold.ttf font bhetiena")


def classify(title, tags):
    text = title + " " + tags
    for name, (_, _, words) in CATS.items():
        if any(w in text for w in words.split()):
            return name
    return None


def fetch():
    cutoff = time.time() - 14 * 3600
    pool, seen = {c: [] for c in CATS}, set()
    for source, url in FEEDS.items():
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 NewsBot"})
            r.raise_for_status()
        except requests.RequestException as e:
            print("Feed error:", source, e)
            continue
        for e in feedparser.parse(r.content).entries:
            title = " ".join(html.unescape(e.get("title", "")).split())
            stamp = e.get("published_parsed")
            if not title or title in seen or (stamp and calendar.timegm(stamp) < cutoff):
                continue
            seen.add(title)
            cat = classify(title, " ".join(t.get("term", "") for t in e.get("tags", [])))
            if cat:
                pool[cat].append(dict(title=title, link=e.get("link", ""), source=source, cat=cat))
    for cat, news in pool.items():  # dui source palai-palo
        groups = [[x for x in news if x["source"] == s] for s in FEEDS]
        pool[cat] = [g[i] for i in range(len(news)) for g in groups if i < len(g)]
    picked, extra = [], []
    for cat in ["राजनीति", "दुर्घटना", "अन्तर्राष्ट्रिय", "खेलकुद"]:
        n = CATS[cat][0]
        picked += pool[cat][:n]
        extra += pool[cat][n:]
    return (picked + extra)[:10]


def pick_photo(cat, title):
    """1) photos/library/ (file naam = shabda, e.g. ओली.jpg) 2) photos/<category>/ 3) Pexels"""
    ok = (".jpg", ".jpeg", ".png")
    for f in Path("photos/library").glob("*"):
        if f.suffix.lower() in ok and f.stem.split("_")[0] in title:
            return f
    files = [f for f in Path("photos", cat).glob("*") if f.suffix.lower() in ok]
    if files:
        return random.choice(files)
    key = os.environ.get("PEXELS_KEY")
    if not key:
        return None
    query = {"राजनीति": "Nepal government building", "दुर्घटना": "ambulance emergency",
             "अन्तर्राष्ट्रिय": "world flags", "खेलकुद": "stadium sports"}[cat]
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key},
                         params={"query": query, "orientation": "landscape", "per_page": 30}, timeout=30)
        r.raise_for_status()
        url = random.choice(r.json()["photos"])["src"]["large2x"]
        img = requests.get(url, timeout=60)
        img.raise_for_status()
        return io.BytesIO(img.content)
    except (requests.RequestException, IndexError, KeyError) as e:
        print("Pexels error:", e)
        return None


def shorten(title):
    """chhoto headline: ANTHROPIC_API_KEY bhaye AI le, natra niyam anusar"""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        try:
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=60,
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                json={"model": "claude-haiku-5-5", "max_tokens": 200, "messages": [{"role": "user", "content":
                      "यो समाचार शीर्षकलाई बढीमा ८ शब्दको सरल, बुझिने नेपाली शीर्षक बनाऊ। "
                      "नयाँ तथ्य नथप। शीर्षक मात्र लेख: " + title}]})
            r.raise_for_status()
            text = "".join(c.get("text", "") for c in r.json()["content"]).strip().splitlines()
            if text:
                return text[0]
        except (requests.RequestException, KeyError) as e:
            print("Headline error:", e)
    first = re.split(r"[:|।]", title)[0].strip()
    if len(first.split()) >= 4:
        title = first
    words = title.split()
    return title if len(words) <= 10 else " ".join(words[:10]) + "…"


SR = 44100


def speak(text, name):
    """Nepali aawaj (edge-tts, free). Fail bhaye chupchap."""
    try:
        import edge_tts
        asyncio.run(edge_tts.Communicate(text, "ne-NP-HemkalaNeural").save(name))
        return load_audio(name)
    except Exception as e:
        print("Voice error:", e)
        return np.zeros(0, np.float32)


def load_audio(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1",
                          "-ar", str(SR), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def build_audio(voices, durations, out="mix.wav"):
    total = int(sum(durations) * SR)
    if os.path.exists("music.mp3"):
        mix = np.resize(load_audio("music.mp3"), total) * .12
    else:  # aafai banaeko news beat: copyright chhaina
        beat = np.zeros(SR * 2, np.float32)
        t = np.arange(SR // 4) / SR
        for i, f in enumerate([110, 110, 165, 110, 147, 110, 165, 196]):
            beat[i * SR // 4:(i + 1) * SR // 4] = np.sin(2 * np.pi * f * t) * np.exp(-t * 14)
        mix = np.resize(beat, total) * .12
    start = 0
    t = np.arange(int(SR * .5)) / SR
    noise = np.convolve(np.random.uniform(-1, 1, len(t)), np.ones(12) / 12, "same")
    whoosh = (noise * np.sin(np.pi * t / .5) ** 2 * .9).astype(np.float32)
    for voice, dur in zip(voices, durations):
        for clip, at in ((whoosh, start), (voice, start + int(.6 * SR))):
            n = min(len(clip), total - at)
            mix[at:at + n] += clip[:n]
        start += int(dur * SR)
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
    return out


def background(cat, color, title):
    bw, bh = int(W * 1.12), int(H * 1.12)
    photo = pick_photo(cat, title)
    if photo:
        im = Image.open(photo).convert("RGB")
        s = max(bw / im.width, bh / im.height)
        im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1))
        x, y = (im.width - bw) // 2, (im.height - bh) // 2
        return im.crop((x, y, x + bw, y + bh))
    g = Image.linear_gradient("L").resize((bw, bh))
    im = Image.composite(Image.new("RGB", (bw, bh), (12, 16, 32)),
                         Image.new("RGB", (bw, bh), color), g)
    d = ImageDraw.Draw(im, "RGBA")
    for _ in range(14):
        x, y, r = random.randrange(bw), random.randrange(bh), random.randrange(40, 180)
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 255, 255, 40), width=4)
    d.text((bw / 2, bh * .4), cat, font=font(110), fill=(255, 255, 255, 230), anchor="mm")
    return im


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def wipe(im, t, dur):
    """rangin transition: suru ra antya ma"""
    d = ImageDraw.Draw(im)
    colors = [(110, 0, 240), (80, 140, 240), (150, 255, 210)]
    for i, c in enumerate(colors):
        if t < .45:
            x = int(ease(t / .45 - i * .1) * W)
            d.rectangle((x, i * H // 3, W, (i + 1) * H // 3), fill=c)
        elif t > dur - .3:
            x = int(ease((t - dur + .3) / .3 + i * .1) * W)
            d.rectangle((0, i * H // 3, x, (i + 1) * H // 3), fill=c)


def news_frame(bg, item, num, t, dur):
    z = 1 - .09 * (t / dur)  # slow zoom
    cw, ch = bg.width * z, bg.height * z
    x, y = (bg.width - cw) / 2, (bg.height - ch) / 2
    im = bg.resize((W, H), Image.BILINEAR, box=(x, y, x + cw, y + ch))
    d = ImageDraw.Draw(im)
    size = 34
    while size > 22 and d.textlength(item["short"], font=font(size)) > W - 320:
        size -= 2
    title = item["short"]
    while d.textlength(title, font=font(size)) > W - 320:
        title = title.rsplit(" ", 1)[0].rstrip("…") + "…"
    bar = int(d.textlength(title, font=font(size))) + 150
    left = (W - bar) // 2 + int((1 - ease((t - .4) / .6)) * -W)
    d.rectangle((left, 636, left + bar, 696), fill=(200, 16, 46))
    d.rectangle((left, 636, left + 105, 696), fill="white")
    for i, c in enumerate([(245, 190, 0), (235, 110, 0), (200, 16, 46)]):
        a = left + 12 + i * 27
        d.polygon([(a, 648), (a + 14, 648), (a + 30, 666), (a + 14, 684), (a, 684), (a + 16, 666)], fill=c)
    d.text((left + 105 + (bar - 105) / 2, 666), title, font=font(size), fill="white", anchor="mm")
    d.text((W - 20, 25), f"स्रोत: {item['source']}", font=font(18), fill="white",
           anchor="rm", stroke_width=2, stroke_fill="black")
    wipe(im, t, dur)
    return im


def title_frame(line1, line2, t, dur):
    im = Image.new("RGB", (W, H), (12, 16, 32))
    d = ImageDraw.Draw(im)
    for i in range(12):
        x = (i * 160 + t * 120) % (W + 500) - 400
        d.polygon([(x, H), (x + 60, H), (x + 360, 0), (x + 300, 0)], fill=(24, 30, 60))
    w = int(ease(t / .8) * 500)
    d.rectangle((W // 2 - w, 300, W // 2 + w, 430), fill=(200, 16, 46))
    if t > .5:
        d.text((W / 2, 365), line1, font=font(68), fill="white", anchor="mm")
    d.text((W / 2, 495 + (1 - ease(t - .8)) * 300), line2, font=font(36),
           fill=(255, 205, 60), anchor="mm")
    wipe(im, t, dur)
    return im


def make_video(items, when, out="news.mp4"):
    label = "बिहानी" if when.hour < 12 else "साँझको"
    for item in items:
        item["short"] = shorten(item["title"])
    voices = [speak(f"{label} मुख्य खबर", "v0.mp3")]
    voices += [speak(x["short"].rstrip("…"), f"v{i}.mp3") for i, x in enumerate(items, 1)]
    voices.append(np.zeros(0, np.float32))
    durations = [max(low, int((len(v) / SR + 1.3) * FPS + 1) / FPS)
                 for v, low in zip(voices, [4] + [6] * len(items) + [4])]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", build_audio(voices, durations),
           "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ar", "44100", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def scene(dur, draw):
        for n in range(round(dur * FPS)):
            p.stdin.write(draw(n / FPS, dur).tobytes())

    scene(durations[0], lambda t, d: title_frame(f"{label} मुख्य खबर", f"{PAGE_NAME}  |  {when:%Y-%m-%d}", t, d))
    for i, item in enumerate(items, 1):
        bg = background(item["cat"], CATS[item["cat"]][1], item["title"])
        scene(durations[i], lambda t, d: news_frame(bg, item, i, t, d))
    scene(durations[-1], lambda t, d: title_frame("धन्यवाद", "थप खबरका लागि Like, Follow र Share गर्नुहोस्", t, d))
    p.stdin.close()
    if p.wait():
        sys.exit("ffmpeg fail bhayo")
    return out


def next_slot():
    now = datetime.now(NPT)
    slots = [(now + timedelta(days=d)).replace(hour=h, minute=0, second=0, microsecond=0)
             for d in (0, 1) for h in (7, 19)]
    return next(s for s in slots if s > now + timedelta(minutes=15))


def post(path, items, when):
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    lines = [f"{i}. {x['title']} ({x['source']})\n{x['link']}" for i, x in enumerate(items, 1)]
    data = {"access_token": token, "description": "आजका मुख्य खबर\n\n" + "\n".join(lines),
            "published": "false", "scheduled_publish_time": int(when.timestamp())}
    with open(path, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/{page}/videos",
                          data=data, files={"source": f}, timeout=600)
    print(r.status_code, r.text)
    r.raise_for_status()


if __name__ == "__main__":
    if not features.check("raqm"):
        sys.exit("libraqm chaina: Nepali akshar bigrinchha (GitHub Actions ma chalaunus)")
    when = next_slot()
    items = fetch()
    if len(items) < 3:
        sys.exit("Khabar pugena, post gariena")
    video = make_video(items, when)
    print(len(items), "khabar ->", video)
    if "--post" in sys.argv:
        post(video, items, when)
