"""
हाम्रै खबर - Nepali News Video Bot

चलाउने:
    python main.py morning
    python main.py afternoon

आवश्यक फाइल:
    Logo.png
    Intro video .mp4
    outro_thank_you.mp4
    News background.mp3

समाचार स्रोत:
    Onlinekhabar RSS
    Setopati RSS

आवश्यक GitHub Secrets:
    GEMINI_API_KEY

YouTube Upload का लागि वैकल्पिक Secrets:
    YT_CLIENT_ID
    YT_CLIENT_SECRET
    YT_REFRESH_TOKEN

ऐच्छिक GitHub Variables:
    GEMINI_MODEL
    GEMINI_TTS_MODEL
    UPLOAD_PRIVACY
    MUSIC_VOLUME
    MAX_STORIES
    MAX_AGE_HOURS
"""

import os
import sys
import re
import io
import json
import time
import glob
import wave
import base64
import shutil
import subprocess
import datetime
import calendar
import textwrap
import xml.etree.ElementTree as ET

from urllib.parse import urljoin
from html import unescape

import requests
import feedparser
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg


# ============================================================
# SETTINGS
# ============================================================

FFMPEG = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()

OUT = "out"
os.makedirs(OUT, exist_ok=True)

MODE = sys.argv[1] if len(sys.argv) > 1 else "morning"

WIDTH = 1920
HEIGHT = 1080
FPS = 25

MAX_AGE_HOURS = int(os.environ.get("MAX_AGE_HOURS", "6"))
MAX_STORIES = int(os.environ.get("MAX_STORIES", "10"))

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

# Text generation model
GEMINI_MODEL = os.environ.get(
    "GEMINI_MODEL",
    "gemini-3.8-flash"
)

# TTS model: Google AI Studio मा उपलब्ध API model राख्नुहोस्।
GEMINI_TTS_MODEL = os.environ.get(
    "GEMINI_TTS_MODEL",
    "gemini-2.5-flash-preview-tts"
)

TTS_VOICE = "Charon"

TTS_INSTRUCTION = (
    "Read like a calm, professional news anchor, "
    "medium pace, neutral tone. "
    "Use clear and natural Nepali pronunciation. "
    "Do not sound dramatic or overly excited."
)

YT_PRIVACY = os.environ.get("UPLOAD_PRIVACY", "private")
MUSIC_GAIN = float(os.environ.get("MUSIC_VOLUME", "0.045"))

NPT = datetime.timezone(datetime.timedelta(hours=5, minutes=45))
NOW = datetime.datetime.now(NPT)

FEEDS = [
    "https://www.onlinekhabar.com/feed",
    "https://www.setopati.com/feed",
]

BAD_TERMS = (
    "राशिफल", "ज्योतिष", "भविष्यफल", "मनोरञ्जन", "चलचित्र",
    "गीत", "सिनेमा", "फिचर", "विशेष रिपोर्ट", "अन्तर्वार्ता",
    "प्रोफाइल", "विचार", "सम्पादकीय", "विज्ञापन", "प्रायोजित",
    "sponsored", "advertisement", "horoscope", "entertainment",
    "interview", "opinion", "editorial", "profile", "feature",
)

SENSITIVE_TERMS = (
    "बलात्कार", "यौन हिंसा", "बाल यौन", "आत्महत्या",
    "suicide", "rape",
)

CATEGORY_ORDER = {
    "national_politics": 0,
    "accident": 1,
    "international": 2,
    "sports": 3,
    "other": 4,
    "weather": 5,
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120 Safari/537.36"
    )
}


# ============================================================
# GENERAL HELPERS
# ============================================================

def log(message):
    print(f"[हाम्रै खबर] {message}", flush=True)


def run(command, check=True):
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    if check and result.returncode != 0:
        raise RuntimeError(
            "FFmpeg command failed:\n"
            + result.stderr[-3000:]
        )

    return result


def clean(value):
    if not value:
        return ""

    value = unescape(str(value))
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def age_hours(entry):
    try:
        published = entry.get("published_parsed")

        if not published:
            published = entry.get("updated_parsed")

        if not published:
            return 9999

        timestamp = calendar.timegm(published)
        published_dt = datetime.datetime.fromtimestamp(
            timestamp,
            datetime.timezone.utc
        )

        now_utc = NOW.astimezone(datetime.timezone.utc)

        return (now_utc - published_dt).total_seconds() / 3600

    except Exception:
        return 9999


def is_rejected(title, summary):
    text = (title + " " + summary).lower()

    if any(term.lower() in text for term in BAD_TERMS):
        return True

    if any(term.lower() in text for term in SENSITIVE_TERMS):
        return True

    return False


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def nepali_date():
    try:
        import nepali_datetime

        today = nepali_datetime.date.today()
        return today.strftime("%Y-%m-%d")

    except Exception:
        return NOW.strftime("%Y-%m-%d")


# ============================================================
# NEWS FETCHING
# ============================================================

def extract_rss_image(entry):
    try:
        for media in entry.get("media_content", []):
            url = media.get("url")
            if url:
                return url

        for media in entry.get("media_thumbnail", []):
            url = media.get("url")
            if url:
                return url

        for link in entry.get("links", []):
            if link.get("type", "").startswith("image/"):
                return link.get("href")

        content = entry.get("content", [])

        for item in content:
            html = item.get("value", "")
            match = re.search(
                r'<img[^>]+src=["\']([^"\']+)["\']',
                html,
                re.I
            )
            if match:
                return match.group(1)

        summary = entry.get("summary", "")
        match = re.search(
            r'<img[^>]+src=["\']([^"\']+)["\']',
            summary,
            re.I
        )

        if match:
            return match.group(1)

    except Exception:
        pass

    return ""


def fetch_news(max_age_hours=MAX_AGE_HOURS):
    log(f"{max_age_hours} घण्टाभित्रका समाचार खोज्दै...")

    posted = load_json("posted.json", [])
    posted_urls = set(posted)

    news = []
    seen = set()

    for feed_url in FEEDS:
        try:
            response = requests.get(
                feed_url,
                headers=HEADERS,
                timeout=25
            )
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            source = (
                "Onlinekhabar"
                if "onlinekhabar" in feed_url
                else "Setopati"
            )

            for entry in feed.entries[:60]:
                title = clean(entry.get("title", ""))
                summary = clean(
                    entry.get("summary", "")
                    or entry.get("description", "")
                )

                link = entry.get("link", "").strip()

                if not title or not link:
                    continue

                if link in posted_urls or link in seen:
                    continue

                age = age_hours(entry)

                if age < -1 or age > max_age_hours:
                    continue

                if is_rejected(title, summary):
                    continue

                seen.add(link)

                news.append({
                    "title": title,
                    "summary": summary[:1500],
                    "link": link,
                    "source": source,
                    "image": extract_rss_image(entry),
                    "age": round(age, 2),
                })

        except Exception as e:
            log(f"RSS स्रोत त्रुटि ({feed_url}): {e}")

    news.sort(key=lambda x: x["age"])

    log(f"फिल्टरपछि समाचार: {len(news)}")

    return news


# ============================================================
# GEMINI TEXT GENERATION
# ============================================================

def gemini_request(model, payload, retries=5):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY सेट गरिएको छैन।")

    url = (
        "https://generativelanguage.googleapis.com/v1beta/"
        f"models/{model}:generateContent"
    )

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_KEY,
    }

    for attempt in range(1, retries + 1):
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=180
            )

            if response.status_code == 429:
                raise RuntimeError(
                    "Gemini API quota exceeded (429)। "
                    "पुनः प्रयास गरिएको छैन।"
                )

            if response.status_code in (500, 502, 503, 504):
                if attempt == retries:
                    raise RuntimeError(
                        f"Gemini {response.status_code}: "
                        f"{retries} पटक प्रयास गर्दा पनि उपलब्ध भएन।"
                    )

                wait = min(15 * attempt, 60)
                log(
                    f"Gemini {response.status_code}; "
                    f"{wait} सेकेन्डपछि पुनः प्रयास ({attempt}/{retries})"
                )
                time.sleep(wait)
                continue

            if response.status_code == 404:
                raise RuntimeError(
                    f"Gemini model भेटिएन: {model}. "
                    "GEMINI_MODEL वा GEMINI_TTS_MODEL जाँच्नुहोस्।"
                )

            response.raise_for_status()
            return response.json()

        except requests.exceptions.Timeout:
            if attempt == retries:
                raise RuntimeError("Gemini API timeout भयो।")

            time.sleep(min(10 * attempt, 60))

        except requests.exceptions.ConnectionError:
            if attempt == retries:
                raise RuntimeError("Gemini API connection असफल भयो।")

            time.sleep(min(10 * attempt, 60))

    raise RuntimeError("Gemini API request असफल भयो।")


def extract_gemini_text(data):
    try:
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(
            part.get("text", "")
            for part in parts
            if "text" in part
        )
    except Exception:
        raise RuntimeError("Gemini बाट पढ्न मिल्ने Text आएन।")


def parse_json_response(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text)
    text = re.sub(r"```$", "", text)
    text = text.strip()

    start = text.find("{")
    end = text.rfind("}")

    if start < 0 or end < 0:
        raise ValueError("Gemini JSON response भेटिएन।")

    return json.loads(text[start:end + 1])


# ============================================================
# NEWS SELECTION AND SCRIPT WRITING
# ============================================================

def local_news_fallback(news):
    """
    Gemini असफल हुँदा RSS मा उपलब्ध तथ्य मात्र प्रयोग गर्ने।
    नयाँ तथ्य वा अनुमान थपिँदैन।
    """

    result = []

    for item in news[:MAX_STORIES]:
        summary = clean(item.get("summary", ""))

        narration = summary if summary else item["title"]

        words = narration.split()

        if len(words) > 65:
            narration = " ".join(words[:65])

        result.append({
            "title": item["title"],
            "description": narration,
            "category": "other",
            "ref": item["link"],
        })

    return result


def classify_and_write(news):
    if not news:
        return []

    news_for_ai = []

    for i, item in enumerate(news):
        news_for_ai.append({
            "id": i,
            "title": item["title"],
            "summary": item["summary"][:900],
            "source": item["source"],
            "url": item["link"],
        })

    prompt = f"""
तपाईं नेपाली भाषाका अनुभवी समाचार सम्पादक हुनुहुन्छ।

तल दिइएका समाचारबाट बढीमा {MAX_STORIES} वटा महत्त्वपूर्ण,
ताजा र फरक समाचार छान्नुहोस्।

प्राथमिकता:
1. राष्ट्रिय राजनीति तथा सरकारी निर्णय
2. दुर्घटना, विपद् र जनसुरक्षा
3. अन्तर्राष्ट्रिय समाचार
4. खेलकुद
5. अन्य महत्त्वपूर्ण समाचार
6. मौसम अन्तिम प्राथमिकता

नछान्ने:
- राशिफल र ज्योतिष
- मनोरञ्जन, चलचित्र र गीत
- विज्ञापन र प्रायोजित सामग्री
- विचार, सम्पादकीय, अन्तर्वार्ता र प्रोफाइल
- एउटै घटनाका दोहोरिएका समाचार
- यौन हिंसा वा आत्महत्यासम्बन्धी समाचार

हरेक समाचारका लागि:
- title: छोटो, स्पष्ट नेपाली शीर्षक, करिब ३–६ शब्द।
- description: समाचार वाचनका लागि सरल नेपालीमा ३५–५० शब्द।
- category: national_politics, accident, international,
  sports, other, weather मध्ये एक।
- ref: दिइएको समाचारको URL जस्ताको तस्तै।

कडा नियम:
- दिइएको समाचारमा नभएको तथ्य नथप्नुहोस्।
- नाम, स्थान, मिति, संख्या वा उद्धरण नबनाउनुहोस्।
- शंका लागेमा दाबी नगर्नुहोस्।
- एउटै समाचारलाई दोहोर्‍याएर नछान्नुहोस्।
- नेपाली भाषा स्वाभाविक र समाचार वाचन योग्य हुनुपर्छ।

उत्तर JSON मात्र हुनुपर्छ:
{{
  "items": [
    {{
      "title": "...",
      "description": "...",
      "category": "other",
      "ref": "..."
    }}
  ]
}}

समाचार सूची:
{json.dumps(news_for_ai, ensure_ascii=False)}
"""

    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
            "maxOutputTokens": 12000,
        }
    }

    try:
        data = gemini_request(GEMINI_MODEL, payload)
        parsed = parse_json_response(extract_gemini_text(data))
        items = parsed.get("items", [])

        valid_urls = {item["link"] for item in news}
        cleaned_items = []
        used = set()

        for item in items:
            ref = item.get("ref", "").strip()

            if ref not in valid_urls or ref in used:
                continue

            title = clean(item.get("title", ""))
            description = clean(item.get("description", ""))
            category = item.get("category", "other")

            if not title or not description:
                continue

            if category not in CATEGORY_ORDER:
                category = "other"

            cleaned_items.append({
                "title": title,
                "description": description,
                "category": category,
                "ref": ref,
            })

            used.add(ref)

        cleaned_items.sort(
            key=lambda x: CATEGORY_ORDER.get(x["category"], 4)
        )

        if cleaned_items:
            return cleaned_items[:MAX_STORIES]

        raise RuntimeError("Gemini ले मान्य समाचार सूची दिएन।")

    except Exception as e:
        log(f"Gemini समाचार लेखन असफल: {e}")
        log("RSS सारांशमा आधारित सुरक्षित fallback प्रयोग हुँदैछ।")
        return local_news_fallback(news)


# ============================================================
# ARTICLE IMAGE EXTRACTION
# ============================================================

def article_image(news_item, index):
    target = os.path.join(OUT, f"story_{index}.jpg")

    candidates = []

    if news_item.get("image"):
        candidates.append(news_item["image"])

    try:
        response = requests.get(
            news_item["link"],
            headers=HEADERS,
            timeout=25
        )
        response.raise_for_status()

        html = response.text

        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
        ]

        for pattern in patterns:
            match = re.search(pattern, html, re.I)

            if match:
                candidates.append(
                    urljoin(news_item["link"], match.group(1))
                )

    except Exception as e:
        log(f"Article image page पढ्न सकिएन: {e}")

    for url in candidates:
        try:
            response = requests.get(
                url,
                headers=HEADERS,
                timeout=30
            )
            response.raise_for_status()

            image = Image.open(io.BytesIO(response.content)).convert("RGB")

            if image.width < 400 or image.height < 250:
                continue

            image.save(target, quality=92)
            return target

        except Exception:
            continue

    return None


# ============================================================
# LOCAL VIDEO MATCHING
# ============================================================

def tokens(text):
    text = re.sub(r"[^\w\s]", " ", text.lower())

    ignored = {
        "नेपाल", "नेपाली", "आज", "भोलि", "भन्यो",
        "भयो", "गरे", "गर्ने", "एक", "दुई",
        "the", "and", "for", "with", "from",
    }

    return {
        word for word in text.split()
        if len(word) > 2 and word not in ignored
    }


def local_video_for_story(title):
    folders = [
        "news_videos",
        "assets/videos",
    ]

    title_tokens = tokens(title)

    best_path = None
    best_score = 0

    for folder in folders:
        if not os.path.isdir(folder):
            continue

        for path in glob.glob(
            os.path.join(folder, "**", "*.mp4"),
            recursive=True
        ):
            filename_tokens = tokens(
                os.path.splitext(os.path.basename(path))[0]
            )

            if not filename_tokens:
                continue

            score = len(title_tokens & filename_tokens)

            if score > best_score:
                best_score = score
                best_path = path

    if best_score >= 1:
        log(f"सम्बन्धित स्थानीय भिडियो भेटियो: {best_path}")
        return best_path

    return None


# ============================================================
# FONT AND GRAPHICS
# ============================================================

def get_font(size, bold=True):
    paths = [
        "NotoSansDevanagari-Bold.ttf" if bold
        else "NotoSansDevanagari-Regular.ttf",

        "fonts/NotoSansDevanagari-Bold.ttf" if bold
        else "fonts/NotoSansDevanagari-Regular.ttf",

        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]

    for path in paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass

    return ImageFont.load_default()


def wrap_text(text, font, max_width, draw):
    words = text.split()
    lines = []
    current = ""

    for word in words:
        test = f"{current} {word}".strip()

        if draw.textbbox((0, 0), test, font=font)[2] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    return lines


def make_overlay(title, index, path):
    image = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0)
    )

    draw = ImageDraw.Draw(image)

    # Lower dark panel
    draw.rectangle(
        (0, 770, WIDTH, HEIGHT),
        fill=(5, 13, 31, 225)
    )

    # Red accent
    draw.rectangle(
        (0, 770, 18, HEIGHT),
        fill=(220, 30, 45, 255)
    )

    # Number
    number_font = get_font(48)
    draw.rounded_rectangle(
        (70, 810, 170, 900),
        radius=16,
        fill=(205, 25, 42, 255)
    )

    draw.text(
        (120, 855),
        str(index),
        font=number_font,
        fill="white",
        anchor="mm"
    )

    # Headline
    headline_font = get_font(58)
    lines = wrap_text(
        title,
        headline_font,
        1550,
        draw
    )[:2]

    y = 805

    for line in lines:
        draw.text(
            (220, y),
            line,
            font=headline_font,
            fill="white",
            stroke_width=1,
            stroke_fill=(0, 0, 0, 255)
        )
        y += 82

    # Logo
    if os.path.exists("Logo.png"):
        try:
            logo = Image.open("Logo.png").convert("RGBA")
            logo.thumbnail((250, 130))
            image.alpha_composite(
                logo,
                (WIDTH - logo.width - 55, 35)
            )
        except Exception:
            pass

    image.save(path)


def make_transition_card(index, path):
    image = Image.new(
        "RGB",
        (WIDTH, HEIGHT),
        (7, 17, 39)
    )

    draw = ImageDraw.Draw(image)

    font = get_font(76)

    text = "अब अर्को समाचारतर्फ लागौँ।"

    draw.text(
        (WIDTH // 2, HEIGHT // 2 - 30),
        text,
        font=font,
        fill="white",
        anchor="mm"
    )

    brand_font = get_font(42)

    draw.text(
        (WIDTH // 2, HEIGHT // 2 + 100),
        "I LOVE CHITWAN",
        font=brand_font,
        fill=(245, 190, 45),
        anchor="mm"
    )

    image.save(path)


# ============================================================
# GEMINI TEXT TO SPEECH - CHARON
# ============================================================

def make_wav_from_pcm(pcm_bytes, mime_type, output_path):
    sample_rate = 24000

    match = re.search(r"rate=(\d+)", mime_type or "")

    if match:
        sample_rate = int(match.group(1))

    # Gemini TTS PCM is normally signed 16-bit little-endian.
    with wave.open(output_path, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)


# एउटै Actions run मा Gemini TTS असफल भएपछि बाँकी आवाज Edge TTS बाट बनाउने।
GEMINI_TTS_UNAVAILABLE = False


def make_voice(text, output_path):
    """पहिले Gemini Charon; असफल भए Edge TTS नेपाली पुरुष आवाज fallback."""
    global GEMINI_TTS_UNAVAILABLE

    text = clean(text)
    if not text:
        raise RuntimeError("वाचनका लागि समाचार पाठ खाली छ।")

    # 1. Gemini Charon प्राथमिक आवाज
    if GEMINI_KEY and not GEMINI_TTS_UNAVAILABLE:
        prompt = (
            TTS_INSTRUCTION
            + "\n\n"
            + "समाचारको पाठ:\n"
            + text
        )

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": TTS_VOICE
                        }
                    }
                }
            }
        }

        try:
            log("Gemini Charon आवाज तयार गर्दै...")
            data = gemini_request(
                GEMINI_TTS_MODEL,
                payload,
                retries=5
            )

            parts = data["candidates"][0]["content"]["parts"]
            audio_part = next(
                (part["inlineData"] for part in parts if "inlineData" in part),
                None
            )
            if not audio_part:
                raise RuntimeError("Gemini TTS बाट Audio आएन।")

            audio_bytes = base64.b64decode(audio_part["data"])
            mime_type = audio_part.get(
                "mimeType",
                "audio/L16;codec=pcm;rate=24000"
            )
            raw_wav = output_path.replace(".wav", "_raw.wav")
            make_wav_from_pcm(audio_bytes, mime_type, raw_wav)

            run([
                FFMPEG, "-y", "-i", raw_wav,
                "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-ar", "44100", "-ac", "2", output_path
            ])

            if os.path.exists(raw_wav):
                os.remove(raw_wav)

            log("Gemini Charon आवाज सफल भयो।")
            return output_path

        except Exception as e:
            # 429 मा retry हुँदैन। यस run का बाँकी TTS का लागि पनि Gemini रोक्ने।
            GEMINI_TTS_UNAVAILABLE = True
            log(f"Gemini TTS उपलब्ध भएन: {e}")
            log("अब यस run का बाँकी आवाज Edge TTS बाट बनाइनेछ।")

    elif not GEMINI_KEY:
        log("GEMINI_API_KEY छैन; Edge TTS fallback प्रयोग हुँदैछ।")
    else:
        log("Gemini TTS पहिले नै असफल भएकोले Edge TTS प्रयोग हुँदैछ।")

    # 2. Fallback: Edge TTS नेपाली पुरुष आवाज
    mp3_path = output_path[:-4] + "_edge.mp3" if output_path.lower().endswith(".wav") else output_path + "_edge.mp3"

    try:
        import asyncio
        import edge_tts

        async def create_edge_audio():
            communicate = edge_tts.Communicate(
                text=text,
                voice="ne-NP-SagarNeural",
                rate="+0%",
                volume="+0%"
            )
            await communicate.save(mp3_path)

        asyncio.run(create_edge_audio())

        run([
            FFMPEG, "-y", "-i", mp3_path,
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "44100", "-ac", "2", output_path
        ])

        if os.path.exists(mp3_path):
            os.remove(mp3_path)

        log("Edge TTS नेपाली आवाज सफल भयो।")
        return output_path

    except Exception as e:
        if os.path.exists(mp3_path):
            try:
                os.remove(mp3_path)
            except OSError:
                pass
        raise RuntimeError(
            "Gemini र Edge TTS दुवैबाट आवाज बनाउन सकिएन: " + str(e)
        )


# ============================================================
# VIDEO CLIP CREATION
# ============================================================

def media_clip(media_path, overlay_path, voice_path, output_path):
    duration_result = run([
        FFMPEG,
        "-i", voice_path,
        "-f", "null",
        "-"
    ], check=False)

    # Read voice duration using ffprobe if available.
    ffprobe = shutil.which("ffprobe")

    if ffprobe:
        result = run([
            ffprobe,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            voice_path
        ])

        duration = max(5, float(result.stdout.strip()) + 0.5)
    else:
        duration = 20

    if media_path.lower().endswith(".mp4"):
        video_input = [
            "-stream_loop", "-1",
            "-i", media_path
        ]

        video_filter = (
            f"[0:v]scale={WIDTH}:{HEIGHT}:"
            "force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},"
            "setsar=1,fps=25[v0];"
            "[v0][1:v]overlay=0:0:shortest=1[v]"
        )

        command = [
            FFMPEG, "-y",
            *video_input,
            "-loop", "1",
            "-i", overlay_path,
            "-i", voice_path,
            "-filter_complex", video_filter,
            "-map", "[v]",
            "-map", "2:a",
            "-t", str(duration),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "44100",
            "-ac", "2",
            "-shortest",
            output_path
        ]

    else:
        video_filter = (
            f"scale={WIDTH}:{HEIGHT}:"
            "force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},"
            "zoompan=z='min(zoom+0.0005,1.08)':"
            "d=1:s=1920x1080:fps=25,"
            "setsar=1"
        )

        command = [
            FFMPEG, "-y",
            "-loop", "1",
            "-i", media_path,
            "-i", overlay_path,
            "-i", voice_path,
            "-filter_complex",
            (
                f"[0:v]{video_filter}[base];"
                "[base][1:v]overlay=0:0:shortest=1[v]"
            ),
            "-map", "[v]",
            "-map", "2:a",
            "-t", str(duration),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "44100",
            "-ac", "2",
            "-shortest",
            output_path
        ]

    run(command)

    return output_path


def transition_clip(index, output_path):
    card = os.path.join(OUT, f"transition_{index}.jpg")
    voice = os.path.join(OUT, f"transition_{index}.wav")

    make_transition_card(index, card)

    make_voice(
        "अब अर्को समाचारतर्फ लागौँ।",
        voice
    )

    run([
        FFMPEG, "-y",
        "-loop", "1",
        "-i", card,
        "-i", voice,
        "-vf",
        f"scale={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p",
        "-map", "0:v",
        "-map", "1:a",
        "-shortest",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-c:a", "aac",
        "-b:a", "160k",
        "-ar", "44100",
        "-ac", "2",
        output_path
    ])

    return output_path


# ============================================================
# INTRO / OUTRO NORMALIZATION
# ============================================================

def normalize_extra(input_path, output_path):
    """Intro/outro नभए वा बिग्रिएको भए मुख्य समाचार भिडियो नरोकी छोड्ने।"""
    if not os.path.exists(input_path):
        log(f"Intro/Outro फाइल भेटिएन, छोडिँदैछ: {input_path}")
        return None

    # पुरानो/अधुरो output बाँकी भए हटाउने
    try:
        if os.path.exists(output_path):
            os.remove(output_path)
    except OSError:
        pass

    try:
        run([
            FFMPEG, "-y",
            "-i", input_path,
            "-vf",
            (
                f"scale={WIDTH}:{HEIGHT}:"
                "force_original_aspect_ratio=increase,"
                f"crop={WIDTH}:{HEIGHT},"
                f"fps={FPS},setsar=1,format=yuv420p"
            ),
            "-af", "aresample=44100",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ar", "44100",
            "-ac", "2",
            "-shortest",
            output_path
        ])

        if not os.path.exists(output_path) or os.path.getsize(output_path) < 1024:
            raise RuntimeError("FFmpeg ले मान्य output बनाएन।")

        log(f"Intro/Outro सफलतापूर्वक तयार भयो: {input_path}")
        return output_path

    except Exception as e:
        log(f"Intro/Outro फाइल प्रयोग गर्न मिलेन, मुख्य भिडियो जारी राखिँदैछ: {input_path} ({e})")
        try:
            if os.path.exists(output_path):
                os.remove(output_path)
        except OSError:
            pass
        return None


# ============================================================
# CONCATENATE AND ADD BACKGROUND MUSIC
# ============================================================


# ============================================================
# CONCATENATE AND ADD BACKGROUND MUSIC
# ============================================================

def is_valid_audio(path):
    """Audio file FFmpeg ले पढ्न सक्छ कि सक्दैन जाँच गर्ने।"""

    if not os.path.isfile(path):
        return False

    if os.path.getsize(path) < 1024:
        return False

    try:
        result = run([
            FFMPEG,
            "-v", "error",
            "-i", path,
            "-t", "3",
            "-f", "null",
            "-"
        ], check=False)

        return result.returncode == 0

    except Exception:
        return False


def concat_and_mix(clips, output_path):
    if not clips:
        raise RuntimeError("जोड्नका लागि भिडियो क्लिप छैन।")

    # 1. Intro validation
    intro = normalize_extra(
        "Intro video .mp4",
        os.path.join(OUT, "intro_normalized.mp4")
    )

    # 2. Outro validation
    outro = normalize_extra(
        "outro_thank_you.mp4",
        os.path.join(OUT, "outro_normalized.mp4")
    )

    all_clips = []

    if intro:
        all_clips.append(intro)

    all_clips.extend(clips)

    if outro:
        all_clips.append(outro)

    # 3. Join all video clips
    concat_file = os.path.join(OUT, "concat.txt")

    with open(concat_file, "w", encoding="utf-8") as f:
        for clip in all_clips:
            safe_path = os.path.abspath(clip).replace("'", "'\\''")
            f.write(f"file '{safe_path}'\n")

    joined = os.path.join(OUT, "joined.mp4")

    log("सबै समाचार भिडियो जोडिँदै...")

    run([
        FFMPEG, "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_file,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-r", str(FPS),
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        joined
    ])

    if not os.path.exists(joined) or os.path.getsize(joined) < 1024:
        raise RuntimeError("मुख्य Joined Video तयार हुन सकेन।")

    # 4. NEW BACKGROUND MUSIC FILE
    music = "for news .mp3"

    # 5. Check music validity
    if not is_valid_audio(music):
        log(
            f"Background Music उपलब्ध छैन वा Invalid छ: {music}"
        )
        log("Music बिना मुख्य समाचार भिडियो तयार गरिँदैछ।")

        shutil.copy2(joined, output_path)
        return output_path

    # 6. Mix background music with original news audio
    log("for news .mp3 Background Music प्रयोग हुँदैछ...")

    try:
        run([
            FFMPEG, "-y",
            "-i", joined,
            "-stream_loop", "-1",
            "-i", music,
            "-filter_complex",
            (
                f"[1:a]volume={MUSIC_GAIN},"
                "aresample=44100[music];"
                "[0:a]aresample=44100[voice];"
                "[voice][music]amix=inputs=2:"
                "duration=first:"
                "dropout_transition=2:"
                "normalize=0[a]"
            ),
            "-map", "0:v",
            "-map", "[a]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "44100",
            "-ac", "2",
            "-shortest",
            "-movflags", "+faststart",
            output_path
        ])

        if not os.path.exists(output_path) or os.path.getsize(output_path) < 1024:
            raise RuntimeError("Mixed video फाइल बनेन।")

        log("Background Music सफलतापूर्वक जोडियो।")

    except Exception as e:
        log(f"Background Music Mix असफल: {e}")
        log("Music बिना मुख्य भिडियो सुरक्षित गरिँदैछ।")

        shutil.copy2(joined, output_path)

    return output_path



# ============================================================
# THUMBNAIL
# ============================================================

def make_thumbnail(items, news, output_path):
    background = None

    if news:
        background = article_image(news[0], 999)

    if background:
        image = Image.open(background).convert("RGB")
        image = image.resize(
            (WIDTH, HEIGHT),
            Image.Resampling.LANCZOS
        )
    else:
        image = Image.new(
            "RGB",
            (WIDTH, HEIGHT),
            (8, 18, 40)
        )

    draw = ImageDraw.Draw(image)

    draw.rectangle(
        (0, 760, WIDTH, HEIGHT),
        fill=(5, 13, 31)
    )

    font = get_font(78)

    draw.text(
        (90, 820),
        "आजका प्रमुख समाचार",
        font=font,
        fill="white"
    )

    if items:
        headline_font = get_font(48)

        draw.text(
            (95, 930),
            items[0]["title"][:70],
            font=headline_font,
            fill=(255, 210, 60)
        )

    if os.path.exists("Logo.png"):
        try:
            logo = Image.open("Logo.png").convert("RGBA")
            logo.thumbnail((260, 140))
            image.paste(
                logo,
                (WIDTH - logo.width - 60, 40),
                logo
            )
        except Exception:
            pass

    image.save(output_path, quality=92)

    return output_path


# ============================================================
# YOUTUBE UPLOAD
# ============================================================

def upload_youtube(video, thumbnail, meta):
    client_id = os.environ.get("YT_CLIENT_ID", "")
    client_secret = os.environ.get("YT_CLIENT_SECRET", "")
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "")

    if not all([client_id, client_secret, refresh_token]):
        log("YouTube credentials छैनन्। भिडियो Artifact का रूपमा मात्र तयार भयो।")
        return None

    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        credentials = Credentials(
            None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=["https://www.googleapis.com/auth/youtube.upload"],
        )

        credentials.refresh(Request())

        youtube = build(
            "youtube",
            "v3",
            credentials=credentials
        )

        body = {
            "snippet": {
                "title": meta["title"][:100],
                "description": meta["description"][:5000],
                "tags": [
                    "नेपाल समाचार",
                    "नेपाली समाचार",
                    "Hamrai Khabar",
                    "Nepal News",
                    "Hamro Chitwan",
                ],
                "categoryId": "25",
                "defaultLanguage": "ne",
            },
            "status": {
                "privacyStatus": YT_PRIVACY,
                "selfDeclaredMadeForKids": False,
            },
        }

        media = MediaFileUpload(
            video,
            mimetype="video/mp4",
            resumable=True
        )

        response = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        ).execute()

        video_id = response.get("id")

        if video_id and os.path.exists(thumbnail):
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(
                    thumbnail,
                    mimetype="image/jpeg"
                )
            ).execute()

        log(f"YouTube Upload सफल: https://youtu.be/{video_id}")

        return video_id

    except Exception as e:
        log(f"YouTube Upload असफल: {e}")
        return None


# ============================================================
# MAIN
# ============================================================

def main():
    log(f"हाम्रै खबर सुरु भयो: {MODE}")
    log(f"नेपाल समय: {NOW.strftime('%Y-%m-%d %H:%M:%S')}")

    # 1. Fetch recent news
    news = fetch_news(MAX_AGE_HOURS)

    # If six-hour news is insufficient, try twelve hours.
    if len(news) < 5:
        log("समाचार कम भएकाले १२ घण्टासम्म खोज्दै...")
        news = fetch_news(12)

    if len(news) < 3:
        raise RuntimeError(
            f"पर्याप्त समाचार भेटिएन। जम्मा {len(news)} वटा मात्र।"
        )

    # 2. Gemini selection and narration
    items = classify_and_write(news)

    if len(items) < 3:
        raise RuntimeError(
            f"वाचनयोग्य समाचार कम भयो: {len(items)}"
        )

    log(f"भिडियोका लागि छानिएका समाचार: {len(items)}")

    news_by_url = {
        item["link"]: item
        for item in news
    }

    clips = []
    rendered_items = []
    rendered_news = []

    # 3. Create each news segment
    for index, item in enumerate(items, start=1):
        log(f"समाचार {index}/{len(items)} तयार हुँदै: {item['title']}")

        original = news_by_url.get(item["ref"])

        if not original:
            continue

        # Prefer a closely matching local video.
        media_path = local_video_for_story(item["title"])

        # Otherwise use the article's own image.
        if not media_path:
            media_path = article_image(original, index)

        if not media_path:
            log("समाचारको फोटो वा मिल्दो भिडियो भेटिएन; Skip गरियो।")
            continue

        overlay_path = os.path.join(
            OUT,
            f"overlay_{index}.png"
        )

        voice_path = os.path.join(
            OUT,
            f"voice_{index}.wav"
        )

        clip_path = os.path.join(
            OUT,
            f"clip_{index}.mp4"
        )

        make_overlay(
            item["title"],
            index,
            overlay_path
        )

        narration = item["description"].strip()

        make_voice(
            narration,
            voice_path
        )

        media_clip(
            media_path,
            overlay_path,
            voice_path,
            clip_path
        )

        # Add transition after every story except the last.
        clips.append(clip_path)
        rendered_items.append(item)
        rendered_news.append(original)

        if index < len(items):
            transition_path = os.path.join(
                OUT,
                f"transition_clip_{index}.mp4"
            )

            transition_clip(
                index,
                transition_path
            )

            clips.append(transition_path)

    if len(rendered_items) < 3:
        raise RuntimeError(
            "कम्तीमा ३ वटा समाचारको भिडियो तयार हुन सकेन।"
        )

    # Remove the last transition if one was created.
    if clips:
        last_clip = clips[-1]

        if "transition_clip_" in last_clip:
            clips.pop()

    # 4. Join all video segments and add background music.
    final_video = "daily_news.mp4"

    concat_and_mix(
        clips,
        final_video
    )

    # 5. Thumbnail
    thumbnail = os.path.join(
        OUT,
        "thumbnail.jpg"
    )

    make_thumbnail(
        rendered_items,
        rendered_news,
        thumbnail
    )

    # 6. Description and metadata
    source_lines = []

    for item in rendered_news:
        source_lines.append(
            f"{item['source']}: {item['link']}"
        )

    description = (
        "हाम्रै खबरमा आजका प्रमुख समाचार।\n\n"
        + "\n".join(source_lines)
        + "\n\n"
        + "सधैँ समाचार, सत्य समाचार।\n"
        + "Hamro Chitwan Ramro Chitwan"
    )

    meta = {
        "title": (
            "आजका प्रमुख नेपाली समाचार | हाम्रै खबर | "
            + NOW.strftime("%Y-%m-%d")
        ),
        "description": description,
        "date": nepali_date(),
        "mode": MODE,
        "stories": rendered_items,
        "sources": source_lines,
    }

    save_json(
        os.path.join(OUT, "meta.json"),
        meta
    )

    # 7. YouTube upload
    video_id = upload_youtube(
        final_video,
        thumbnail,
        meta
    )

    # 8. Save posted URLs only after the video is successfully rendered.
    posted = load_json("posted.json", [])

    for item in rendered_news:
        if item["link"] not in posted:
            posted.append(item["link"])

    posted = posted[-600:]
    save_json("posted.json", posted)

    # 9. Completion
    log("--------------------------------------")
    log("हाम्रै खबर भिडियो तयार भयो।")
    log(f"भिडियो: {final_video}")
    log(f"Thumbnail: {thumbnail}")
    log(f"तयार समाचार: {len(rendered_items)}")

    if video_id:
        log(f"YouTube: https://youtu.be/{video_id}")
    else:
        log("YouTube मा Upload भएन वा Credentials उपलब्ध छैनन्।")

    log("--------------------------------------")


if __name__ == "__main__":
    main()
