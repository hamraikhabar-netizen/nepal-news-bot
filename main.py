# Ron News Reels - Nepali news video automation
# Sources: Setopati + OnlineKhabar RSS and original article images.
# Free-first stack: GitHub Actions, RSS, Edge TTS, FFmpeg, Pillow, Gemini free-tier (optional).

import os, re, json, time, math, html, subprocess, textwrap
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse
from email.utils import parsedate_to_datetime

import requests
import feedparser
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps
import edge_tts
import asyncio

# ---------------- SETTINGS ----------------
CHANNEL = os.getenv("CHANNEL_NAME", "Ron News Reels")
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "10"))
MAX_STORIES = int(os.getenv("MAX_STORIES", "10"))
FPS = 24
WIDTH, HEIGHT = 1280, 720
TRANSITION_SECONDS = 0.45
VOICE = os.getenv("EDGE_VOICE", "ne-NP-SagarNeural")
SPEECH_RATE = os.getenv("SPEECH_RATE", "+0%")
PRIVACY = os.getenv("UPLOAD_PRIVACY", "private") or "private"
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()

FEEDS = [
    ("Setopati", "https://www.setopati.com/feed"),
    ("Onlinekhabar", "https://www.onlinekhabar.com/feed"),
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RonNewsReels/1.0; +https://github.com/)"
}
WORK = "work"
os.makedirs(WORK, exist_ok=True)

# Category order requested by the user.
CATEGORY_ORDER = ["राष्ट्रिय समाचार", "दुर्घटना तथा विपद्", "अन्तर्राष्ट्रिय समाचार", "खेलकुद"]

ACCIDENT_WORDS = [
    "दुर्घटना", "सडक दुर्घटना", "बस दुर्घटना", "मोटरसाइकल", "ठक्कर", "ट्रक",
    "आगलागी", "आगो लाग", "डुबेर", "डुबान", "पहिरो", "बाढी", "भूकम्प",
    "विमान दुर्घटना", "हेलिकप्टर दुर्घटना", "मृत्यु", "घाइते", "उद्धार",
    "विस्फोट", "चट्याङ", "करन्ट", "हराइरहेका"
]
SPORTS_WORDS = [
    "खेलकुद", "क्रिकेट", "फुटबल", "भलिबल", "बास्केटबल", "विश्वकप",
    "आईसीसी", "एन्फा", "क्यान", "गोल", "विकेट", "ओलम्पिक", "खेलाडी",
    "लिग", "प्रतियोगिता", "टेनिस", "कबड्डी", "म्याराथन"
]
WORLD_WORDS = [
    "अमेरिका", "भारत", "चीन", "पाकिस्तान", "बंगलादेश", "श्रीलंका",
    "रुस", "युक्रेन", "इजरायल", "इरान", "गाजा", "प्यालेस्टाइन",
    "जापान", "दक्षिण कोरिया", "बेलायत", "फ्रान्स", "जर्मनी",
    "संयुक्त राष्ट्र", "अन्तर्राष्ट्रिय", "विदेश", "विश्व", "ट्रम्प",
    "पुटिन", "मोदी", "बाइडेन", "विदेशमन्त्री"
]

def log(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)

def run(cmd, **kwargs):
    p = subprocess.run(cmd, text=True, capture_output=True, **kwargs)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-2500:])
    return p

def parse_time(entry):
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if st:
        return datetime(*st[:6], tzinfo=timezone.utc)
    raw = entry.get("published") or entry.get("updated") or ""
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None

def clean_text(value):
    value = BeautifulSoup(str(value or ""), "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()

def get_entry_image(entry):
    candidates = []
    for key in ("media_content", "media_thumbnail"):
        for item in entry.get(key, []) or []:
            if item.get("url"):
                candidates.append(item["url"])
    for item in entry.get("links", []) or []:
        if item.get("rel") == "enclosure" and item.get("href"):
            candidates.append(item["href"])
    for key in ("image", "thumbnail"):
        item = entry.get(key)
        if isinstance(item, dict) and item.get("href"):
            candidates.append(item["href"])
    return candidates[0] if candidates else ""

def article_details(url, feed_image=""):
    """Get the original article's Open Graph image and readable article text."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=25)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        image = ""
        for selector, attr in [
            ('meta[property="og:image"]', "content"),
            ('meta[name="twitter:image"]', "content"),
            ('meta[property="twitter:image"]', "content"),
        ]:
            tag = soup.select_one(selector)
            if tag and tag.get(attr):
                image = urljoin(url, tag.get(attr))
                break
        if not image:
            image = feed_image

        # Only short extracts are passed to the summarizer.
        article_text = []
        for p in soup.select("article p, .entry-content p, .content p, .news-content p"):
            t = clean_text(p.get_text(" ", strip=True))
            if len(t) > 45 and t not in article_text:
                article_text.append(t)
            if sum(len(x) for x in article_text) > 3500:
                break
        return image, " ".join(article_text)[:4500]
    except Exception as e:
        log("Article fetch failed:", url, str(e)[:180])
        return feed_image, ""

def category_for(title, summary, link):
    t = (title + " " + summary + " " + link).lower()
    if any(w.lower() in t for w in SPORTS_WORDS):
        return "खेलकुद"
    if any(w.lower() in t for w in ACCIDENT_WORDS):
        return "दुर्घटना तथा विपद्"
    # If the item is clearly international, put it in the international section.
    if any(w.lower() in t for w in WORLD_WORDS):
        return "अन्तर्राष्ट्रिय समाचार"
    return "राष्ट्रिय समाचार"

def fetch_news():
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=LOOKBACK_HOURS)
    items, seen = [], set()

    for source, feed_url in FEEDS:
        log("Reading RSS:", source, feed_url)
        parsed = feedparser.parse(feed_url, request_headers=HEADERS)
        if getattr(parsed, "bozo", False):
            log("RSS warning:", source, str(getattr(parsed, "bozo_exception", ""))[:200])

        for entry in parsed.entries:
            title = clean_text(entry.get("title", ""))
            link = entry.get("link", "")
            published = parse_time(entry)
            if not title or not link or not published:
                continue
            if published < cutoff or published > now + timedelta(minutes=10):
                continue
            key = re.sub(r"\W+", "", title.lower())
            if key in seen:
                continue
            seen.add(key)

            rss_summary = clean_text(entry.get("summary", "") or entry.get("description", ""))
            feed_image = get_entry_image(entry)
            image_url, article_text = article_details(link, feed_image)
            if not image_url:
                log("Skipped (no article photo):", title[:90])
                continue

            category = category_for(title, rss_summary + " " + article_text[:1000], link)
            items.append({
                "title": title,
                "summary": rss_summary[:900],
                "article_text": article_text[:3500],
                "source": source,
                "url": link,
                "image_url": image_url,
                "published": published.isoformat(),
                "category": category,
            })

    items.sort(key=lambda x: x["published"], reverse=True)
    # Pick in the exact section order; within each section newest first.
    ordered = []
    for cat in CATEGORY_ORDER:
        group = [x for x in items if x["category"] == cat]
        ordered.extend(group[:MAX_STORIES - len(ordered)])
        if len(ordered) >= MAX_STORIES:
            break
    log("Eligible stories with original photos:", len(items), "| selected:", len(ordered))
    return ordered

def gemini_summaries(stories):
    """Optional free-tier Gemini: concise Nepali narration from publisher text only."""
    if not GEMINI_KEY or not stories:
        return None
    prompt_data = [
        {"id": i, "headline": s["title"], "publisher_excerpt": (s["article_text"] or s["summary"])[:2200],
         "source": s["source"]}
        for i, s in enumerate(stories)
    ]
    prompt = (
        "तिमी नेपाली टेलिभिजन समाचार वाचक हौ। तलका समाचारका शीर्षक र प्रकाशकले दिएको अंशका आधारमा "
        "प्रत्येकका लागि २ देखि ३ छोटा वाक्यको तथ्यपरक नेपाली वाचन लेख। स्रोतमा नभएको तथ्य, मिति, नाम, "
        "संख्या वा निष्कर्ष नथप। अंश अपूरो भए शीर्षकमा भएको तथ्य मात्र सावधानीपूर्वक भन। "
        "हरेक समाचारको id जस्ताको तस्तै राख। केवल JSON फर्काऊ: "
        '{"stories":[{"id":0,"narration":"..."}]}\nDATA=' + json.dumps(prompt_data, ensure_ascii=False)
    )
    models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-flash-lite"]
    for model in models:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"}
                }, timeout=90
            )
            if r.status_code != 200:
                log("Gemini summary error", model, r.status_code, r.text[:250])
                continue
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
            data = json.loads(raw)
            result = {}
            for row in data.get("stories", []):
                result[int(row["id"])] = clean_text(row.get("narration", ""))
            if result:
                log("Gemini summaries ready:", model)
                return result
        except Exception as e:
            log("Gemini summary attempt failed:", model, str(e)[:250])
    return None

def fallback_narration(story):
    desc = story.get("summary") or ""
    if desc:
        return f"{story['title']}। {desc[:260]}"
    return story["title"] + "।"

async def make_voice(text, out_path):
    communicate = edge_tts.Communicate(text, VOICE, rate=SPEECH_RATE)
    await communicate.save(out_path)

def download_image(url, out_path):
    try:
        r = requests.get(url, headers=HEADERS, timeout=35, stream=True)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").lower()
        if "image" not in ctype and not url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp")):
            return False
        data = r.content
        if len(data) < 12000 or len(data) > 18_000_000:
            return False
        with open(out_path, "wb") as f:
            f.write(data)
        im = Image.open(out_path)
        im.verify()
        return True
    except Exception as e:
        log("Image download failed:", str(e)[:160])
        return False

def get_font(size, bold=True):
    paths = [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf" if bold else
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()

def wrap_pixels(draw, text, font, max_width):
    words = text.split()
    lines, line = [], ""
    for word in words:
        test = (line + " " + word).strip()
        if draw.textbbox((0, 0), test, font=font)[2] <= max_width or not line:
            line = test
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines

def make_story_frame(story, image, progress=0.0):
    # Fill the complete screen; slight Ken Burns zoom to avoid a static still.
    zoom = 1.0 + 0.055 * max(0.0, min(1.0, progress))
    base = ImageOps.fit(image.convert("RGB"), (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.48))
    if zoom > 1:
        zw, zh = int(WIDTH * zoom), int(HEIGHT * zoom)
        enlarged = base.resize((zw, zh), Image.Resampling.LANCZOS)
        x = (zw - WIDTH) // 2
        y = (zh - HEIGHT) // 2
        base = enlarged.crop((x, y, x + WIDTH, y + HEIGHT))

    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # Subtle channel bug at top-right.
    d.rounded_rectangle((1010, 28, 1250, 78), radius=9, fill=(8, 15, 30, 185))
    d.text((1025, 40), "RON NEWS REELS", font=get_font(22), fill=(255, 255, 255, 245))

    # Darken lower image behind the news strap.
    d.rectangle((0, 548, WIDTH, HEIGHT), fill=(0, 0, 0, 105))
    # Red lower-third matching the supplied TV-news reference.
    d.rectangle((0, 594, WIDTH, 690), fill=(183, 18, 27, 248))
    d.rectangle((0, 594, WIDTH, 601), fill=(255, 205, 30, 255))

    # White/yellow chevrons on the left edge.
    for x, color in [(24, (255, 214, 45, 255)), (49, (255, 255, 255, 255)), (74, (255, 214, 45, 255))]:
        d.line([(x, 618), (x + 18, 642), (x, 666)], fill=color, width=9)

    # Headline: two lines maximum, centered in remaining strap width.
    headline = story["title"]
    font_size = 37
    font = get_font(font_size)
    max_w = 1110
    lines = wrap_pixels(d, headline, font, max_w)
    while len(lines) > 2 and font_size > 27:
        font_size -= 2
        font = get_font(font_size)
        lines = wrap_pixels(d, headline, font, max_w)
    if len(lines) > 2:
        lines = lines[:2]
        lines[-1] = lines[-1].rstrip("…") + "…"

    line_h = font_size + 12
    total_h = line_h * len(lines)
    y = 642 - total_h // 2
    for line in lines:
        bbox = d.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        x = 111 + max(0, (WIDTH - 125 - 111 - tw) // 2)
        d.text((x, y), line, font=font, fill=(255, 255, 255, 255),
               stroke_width=1, stroke_fill=(90, 0, 0, 255))
        y += line_h

    # Category and source strip.
    small = get_font(20)
    d.rounded_rectangle((24, 520, 390, 558), radius=7, fill=(10, 20, 38, 205))
    d.text((38, 527), f"{story['category']}  |  {story['source']}", font=small, fill=(255, 255, 255, 245))
    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")

def build_voice(stories):
    wav_list = []
    for i, story in enumerate(stories):
        narration = story.get("narration") or fallback_narration(story)
        mp3 = f"{WORK}/voice_{i}.mp3"
        wav = f"{WORK}/voice_{i}.wav"
        log("Generating voice:", i + 1, story["title"][:70])
        asyncio.run(make_voice(narration, mp3))
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ar", "44100", "-ac", "2",
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", wav])
        wav_list.append(wav)

    with open(f"{WORK}/voice_list.txt", "w", encoding="utf-8") as f:
        for p in wav_list:
            f.write(f"file '{os.path.abspath(p)}'\n")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", f"{WORK}/voice_list.txt", "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
         f"{WORK}/voice.wav"])
    return wav_list, f"{WORK}/voice.wav"

def audio_duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    return float(out.stdout.strip())

def render_video(stories, images, wav_list, voice_path):
    durations = [audio_duration(x) for x in wav_list]
    total = sum(durations)
    log("Narration duration:", round(total, 1), "seconds")
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
         "-i", voice_path,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", "news_video.mp4"],
        stdin=subprocess.PIPE
    )
    previous_last = None
    try:
        for idx, (story, image, duration) in enumerate(zip(stories, images, durations)):
            transition_frames = int(TRANSITION_SECONDS * FPS) if idx > 0 else 0
            frames = max(1, int(duration * FPS) - transition_frames)
            current_first = make_story_frame(story, image, 0.0)
            if previous_last is not None:
                for j in range(transition_frames):
                    alpha = (j + 1) / (transition_frames + 1)
                    mixed = Image.blend(previous_last, current_first, alpha)
                    ff.stdin.write(mixed.tobytes())
            for frame_no in range(frames):
                progress = frame_no / max(1, frames - 1)
                frame = make_story_frame(story, image, progress)
                ff.stdin.write(frame.tobytes())
                if frame_no == frames - 1:
                    previous_last = frame
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError("FFmpeg video rendering failed")
    except Exception:
        try:
            ff.stdin.close()
        except Exception:
            pass
        ff.kill()
        raise
    return "news_video.mp4"

def make_thumbnail(story, image):
    frame = ImageOps.fit(image.convert("RGB"), (1280, 720), method=Image.Resampling.LANCZOS)
    shade = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(shade)
    d.rectangle((0, 410, 1280, 720), fill=(0, 0, 0, 155))
    d.rectangle((0, 520, 1280, 690), fill=(170, 10, 22, 230))
    d.text((50, 450), "RON NEWS REELS  |  आजका मुख्य समाचार", font=get_font(30), fill="white")
    font = get_font(46)
    lines = wrap_pixels(d, story["title"], font, 1160)
    for i, line in enumerate(lines[:2]):
        d.text((50, 550 + i * 58), line, font=font, fill=(255, 255, 255, 255))
    Image.alpha_composite(frame.convert("RGBA"), shade).convert("RGB").save("thumbnail.jpg", quality=90)

def yt_access_token():
    required = ["YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"]
    missing = [x for x in required if not os.getenv(x)]
    if missing:
        raise RuntimeError("YouTube OAuth secrets missing: " + ", ".join(missing))
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=35)
    if r.status_code != 200:
        raise RuntimeError("YouTube OAuth error: " + r.text[:800])
    return r.json()["access_token"]

def upload_youtube(video_path, thumb_path, stories):
    token = yt_access_token()
    today = datetime.now().strftime("%Y-%m-%d")
    title = f"आजका १० मुख्य समाचार | नेपाल र विश्व | {today} | Ron News Reels"
    links = "\n".join(f"- {s['title']} ({s['source']}): {s['url']}" for s in stories)
    description = (
        "आजका पछिल्लो १० घण्टाभित्र प्रकाशित मुख्य समाचार।\n"
        "समाचार स्रोत: Setopati र Onlinekhabar।\n\n"
        "समाचारका मूल लेख तथा थप विवरणका लागि स्रोत लिंक खोल्नुहोस्:\n" + links +
        "\n\nयो भिडियोमा समाचारका शीर्षक र प्रकाशकका लेखमा उपलब्ध जानकारीलाई संक्षेप गरिएको छ।"
    )
    metadata = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": ["Nepal News", "Nepali News", "Setopati", "Onlinekhabar", "Ron News Reels"],
            "categoryId": "25",
            "defaultLanguage": "ne",
        },
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False}
    }
    boundary = "ronnewsboundary2026"
    with open(video_path, "rb") as f:
        video_data = f.read()
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{json.dumps(metadata, ensure_ascii=False)}\r\n"
        f"--{boundary}\r\nContent-Type: video/mp4\r\n\r\n"
    ).encode("utf-8") + video_data + f"\r\n--{boundary}--".encode()
    r = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=multipart&part=snippet,status",
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/related; boundary={boundary}"},
        data=body, timeout=1200
    )
    log("YouTube upload:", r.status_code, r.text[:500])
    if r.status_code not in (200, 201):
        raise RuntimeError("YouTube upload failed: " + r.text[:1200])
    video_id = r.json()["id"]
    try:
        with open(thumb_path, "rb") as f:
            tr = requests.post(
                f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={video_id}&uploadType=media",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                data=f.read(), timeout=120
            )
        log("Thumbnail upload:", tr.status_code, tr.text[:250])
    except Exception as e:
        log("Thumbnail upload failed:", str(e))
    return video_id

def main():
    stories = fetch_news()
    if not stories:
        raise SystemExit("पछिल्लो १० घण्टामा फोटो उपलब्ध भएका समाचार भेटिएनन्। भिडियो अपलोड गरिएन।")

    summaries = gemini_summaries(stories)
    for i, story in enumerate(stories):
        story["narration"] = (summaries or {}).get(i) or fallback_narration(story)

    downloaded_stories, images = [], []
    for i, story in enumerate(stories):
        path = f"{WORK}/photo_{i}.jpg"
        if download_image(story["image_url"], path):
            try:
                images.append(Image.open(path).convert("RGB"))
                downloaded_stories.append(story)
            except Exception:
                pass
        else:
            log("Skipped invalid photo:", story["title"][:80])

    stories = downloaded_stories
    if not stories:
        raise SystemExit("समाचारका मूल फोटो डाउनलोड हुन सकेनन्। अपलोड रोकियो।")

    wav_list, voice_path = build_voice(stories)
    video = render_video(stories, images, wav_list, voice_path)
    make_thumbnail(stories[0], images[0])
    vid = upload_youtube(video, "thumbnail.jpg", stories)

    # Keep a small audit file in the Actions workspace.
    with open("latest_news_manifest.json", "w", encoding="utf-8") as f:
        json.dump({
            "video_id": vid,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "lookback_hours": LOOKBACK_HOURS,
            "stories": [{k: s[k] for k in ("title", "source", "url", "published", "category")} for s in stories]
        }, f, ensure_ascii=False, indent=2)
    log("SUCCESS: https://youtu.be/" + vid)

if __name__ == "__main__":
    main()
