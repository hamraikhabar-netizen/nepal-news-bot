"""Auto Khabar: RSS -> animated video -> Facebook Page (7 AM / 7 PM Nepal time)."""
import calendar, html, os, random, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser, requests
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
    picked, extra = [], []
    for cat in ["राजनीति", "दुर्घटना", "अन्तर्राष्ट्रिय", "खेलकुद"]:
        n = CATS[cat][0]
        picked += pool[cat][:n]
        extra += pool[cat][n:]
    return (picked + extra)[:10]


def background(cat, color):
    """photos/<category>/ ma AAFNAI photo rakhe tyo, natra gradient."""
    folder = Path("photos") / cat
    files = [f for f in folder.glob("*") if f.suffix.lower() in (".jpg", ".jpeg", ".png")]
    bw, bh = int(W * 1.12), int(H * 1.12)
    if files:
        im = Image.open(random.choice(files)).convert("RGB")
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
    color = CATS[item["cat"]][1]
    size = 44
    while size > 22 and d.textlength(item["title"], font=font(size)) > W - 230:
        size -= 2
    title = item["title"]
    while d.textlength(title, font=font(size)) > W - 230:
        title = title.rsplit(" ", 1)[0].rstrip("…") + "…"
    off = int((1 - ease((t - .4) / .6)) * -W)
    d.rectangle((off + 50, 575, off + W - 50, 655), fill=(200, 16, 46))
    d.rectangle((off + 50, 575, off + 160, 655), fill="white")
    for i, c in enumerate([(245, 190, 0), (235, 110, 0), (200, 16, 46)]):
        a = off + 65 + i * 28
        d.polygon([(a, 590), (a + 18, 590), (a + 36, 615), (a + 18, 640), (a, 640), (a + 18, 615)], fill=c)
    d.text((off + 185, 615), title, font=font(size), fill="white", anchor="lm")
    d.rectangle((off + 50, 525, off + 330, 575), fill=color)
    d.text((off + 190, 550), f"{num}. {item['cat']}", font=font(26), fill="white", anchor="mm")
    d.text((W - 55, 678), f"स्रोत: {item['source']}", font=font(22), fill="white",
           anchor="rm", stroke_width=2, stroke_fill="black")
    d.text((40, 40), PAGE_NAME, font=font(32), fill="white", anchor="lm",
           stroke_width=3, stroke_fill="black")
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
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    if os.path.exists("music.mp3"):  # copyright-free music matra
        cmd += ["-stream_loop", "-1", "-i", "music.mp3"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += ["-shortest", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def scene(dur, draw):
        for n in range(int(dur * FPS)):
            p.stdin.write(draw(n / FPS, dur).tobytes())

    scene(4, lambda t, d: title_frame(f"{label} मुख्य खबर", f"{PAGE_NAME}  |  {when:%Y-%m-%d}", t, d))
    for i, item in enumerate(items, 1):
        bg = background(item["cat"], CATS[item["cat"]][1])
        scene(7, lambda t, d: news_frame(bg, item, i, t, d))
    scene(4, lambda t, d: title_frame("धन्यवाद", "थप खबरका लागि Like, Follow र Share गर्नुहोस्", t, d))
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
