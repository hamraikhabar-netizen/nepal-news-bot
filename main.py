# -*- coding: utf-8 -*-
"""Hamrai Khabar - Nepali news video bot (3 videos/day -> Facebook + YouTube)"""
import os, re, io, json, time, glob, wave, subprocess, sys, shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
import feedparser, requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from google import genai
from google.genai import types

BASE = Path(__file__).parent
WORK = BASE / "work"; WORK.mkdir(exist_ok=True)
NPT = timezone(timedelta(hours=5, minutes=45))
W, H, FPS = 1280, 720, 25
UA = {"User-Agent": "Mozilla/5.0 (compatible; HamraiKhabarBot/1.0)"}

def env(k, d=""):
    v = os.getenv(k)
    return v if v not in (None, "") else d

MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")
TTS_MODEL = env("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
IMG_MODEL = env("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
VOICE = env("TTS_VOICE", "Charon")
SPEED = float(env("TTS_SPEED", "1.2"))           # halka tez
MUSIC_VOL = float(env("MUSIC_VOLUME", "0.045"))
PRIVACY = env("UPLOAD_PRIVACY", "private")

FEEDS = [
    "https://www.onlinekhabar.com/feed",
    "https://www.setopati.com/feed",
]

# ---------------------------------------------------------------- slot
def get_slot():
    s = env("SLOT")
    if s in ("morning", "evening"):
        return s
    return "morning" if datetime.now(NPT).hour < 12 else "evening"

SLOT = get_slot()
MAX_AGE = int(env("MAX_AGE_HOURS", "10"))
MAX_STORIES = int(env("MAX_STORIES", "10"))
SLOT_NE = {"morning": "बिहानको", "evening": "साँझको"}[SLOT]
EDGE_VOICE = env("EDGE_VOICE", "ne-NP-SagarNeural")
EDGE_RATE = env("EDGE_RATE", "+15%")
USE_GEMINI_IMAGE = env("USE_GEMINI_IMAGE", "0") == "1"

def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"cmd failed: {' '.join(map(str, cmd))[:200]}\n{r.stderr[-800:]}")
    return r.stdout

# ---------------------------------------------------------------- state
STATE = BASE / "posted.json"
def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"links": []}

# ---------------------------------------------------------------- news
def entry_image(e):
    for m in list(e.get("media_content", [])) + list(e.get("media_thumbnail", [])):
        if m.get("url"):
            return m["url"]
    for l in list(e.get("links", [])) + list(e.get("enclosures", [])):
        if str(l.get("type", "")).startswith("image"):
            return l.get("href") or l.get("url")
    blob = ((e.get("content") or [{}])[0].get("value", "")) + e.get("summary", "")
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', blob)
    return m.group(1) if m else None

def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t or "")).strip()

def fetch_candidates(posted):
    now = datetime.now(timezone.utc)
    out, seen = [], set(posted)
    for url in FEEDS:
        try:
            r = requests.get(url, headers=UA, timeout=25)
            feed = feedparser.parse(r.content)
        except Exception as ex:
            print("feed fail", url, ex); continue
        n = 0
        for e in feed.entries:
            link = e.get("link")
            if not link or link in seen or not e.get("published_parsed"):
                continue
            ts = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
            if now - ts > timedelta(hours=MAX_AGE) or ts > now + timedelta(minutes=10):
                continue
            seen.add(link); n += 1
            out.append({"title": clean(e.get("title")), "summary": clean(e.get("summary"))[:400],
                        "link": link, "image": entry_image(e), "ts": ts})
        print(f"{url}: {n} fresh")
    out.sort(key=lambda c: c["ts"], reverse=True)
    return out[:150]

KW = {
 "national_politics": "प्रधानमन्त्री मन्त्री मन्त्रालय संसद सांसद सरकार राष्ट्रपति दल कांग्रेस एमाले माओवादी रास्वपा नेकपा निर्वाचन चुनाव अदालत सर्वोच्च बजेट संविधान समिति सभापति नेता आयोग".split(),
 "accident": "दुर्घटना मृत्यु मृत्यु आगलागी बाढी पहिरो विपद् प्रहरी पक्राउ हत्या घाइते बेपत्ता भूकम्प विस्फोट".split(),
 "international_politics": "अमेरिका चीन भारत रुस युक्रेन इजरायल इरान ट्रम्प मोदी संयुक्त राष्ट्र युद्ध पाकिस्तान बंगलादेश जापान युरोप किम जोङ".split(),
 "sports": "क्रिकेट फुटबल खेलकुद गोल विकेट पदक खेलाडी प्रतियोगिता टुर्नामेन्ट च्याम्पियन रन".split(),
}

EXCLUDE = "रहस्य एलियन यूएफओ राशिफल मनोरञ्जन फिल्म गीत रेसिपी फेसन अन्तर्वार्ता विद्यार्थी स्वास्थ्य सौन्दर्य यात्रा पर्यटन कला साहित्य".split()

def _toks(t):
    return {w for w in re.findall(r"[\u0900-\u097F\w]+", t) if len(w) > 2}

def short_headline(t, n=36):
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= n: return t
    for part in re.split(r"\s*[,:;–—|]\s*", t):
        if 10 <= len(part) <= n: return part
    cut = t[:n].rsplit(" ", 1)[0]
    return cut or t[:n]

def heuristic_pick(cands):
    """Gemini nachale (quota sakiye) - keyword ra duplicate-check bata free ma chhanne."""
    scored = []
    for c in cands:
        text = c["title"] + " " + c["summary"]
        if any(w in c["title"] for w in EXCLUDE): continue
        cat = next((k for k, ws in KW.items() if any(w in text for w in ws)), None)
        if not cat: continue
        tk = _toks(c["title"])
        dup = sum(1 for o in cands if o is not c and tk and len(tk & _toks(o["title"])) / max(1, len(tk | _toks(o["title"]))) > 0.35)
        scored.append((dup, c["ts"], cat, c))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)   # dherai site ma aayeko pahile, ani naya
    res, seen = [], []
    for dup, ts, cat, c in scored:
        tk = _toks(c["title"])
        if any(len(tk & o) / max(1, len(tk | o)) > 0.5 for o in seen): continue
        seen.append(tk)
        body = c["summary"] if len(c["summary"]) > 40 else c["title"]
        cut = body[:300]
        script = c["title"].rstrip("।.") + "। " + (cut[:cut.rfind("।") + 1] if "।" in cut else cut.rsplit(" ", 1)[0] + "।")
        res.append({**c, "headline": short_headline(c["title"]), "script": script, "image_prompt": c["title"]})
        if len(res) >= MAX_STORIES: break
    return res

def pick_stories(client, cands):
    items = [{"id": i, "title": c["title"], "summary": c["summary"]} for i, c in enumerate(cands)]
    prompt = f"""You are the editor of a Nepali TV news bulletin. From the candidate items below choose the {MAX_STORIES} most famous / most talked-about / most important stories (stories covered by both sites or of big public interest rank higher) (fewer only if not enough qualify).

ONLY allowed categories: national_politics, accident (durghatana/disasters/crime incidents), international_politics, sports.
REJECT feature stories, lifestyle, entertainment, opinion, business-promotions, horoscope, health tips, and anything else.
Merge duplicates (same event from different sites) into one. Order by importance.

For each chosen story return JSON object with:
- id: candidate id (integer)
- category: one of the allowed categories
- headline: Nepali (Devanagari), ONE short line, max 6 words / 32 characters, punchy TV-style
- script: Nepali (Devanagari), formal pure Nepali news-anchor style, 2-3 sentences (about 35-50 words), only facts from the item, presenting style like "...भनेका छन्", "...जानकारी दिएको छ". No greetings.
- image_prompt: English, one sentence describing a generic realistic news photo for this story (no text, no logos, no identifiable real person)

Return ONLY a JSON array.

Candidates:
{json.dumps(items, ensure_ascii=False)}"""
    r, err = None, None
    for m in [MODEL] + [x for x in env("GEMINI_FALLBACK_MODELS", "").split(",") if x]:
        try:
            r = client.models.generate_content(model=m, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3))
            break
        except Exception as ex:
            err = ex; print(f"selection model {m} failed:", str(ex)[:200])
    if r is None:
        print("Gemini selection unavailable -> free keyword selection:", str(err)[:120])
        return heuristic_pick(cands)
    data = json.loads(r.text)
    if isinstance(data, dict):
        data = next(iter(data.values()))
    res, used = [], set()
    for d in data:
        try:
            i = int(d["id"])
            if i in used or not (0 <= i < len(cands)): continue
            used.add(i)
            res.append({**cands[i], "headline": d["headline"].strip(), "script": d["script"].strip(),
                        "image_prompt": d.get("image_prompt", "news photo")})
        except Exception:
            continue
    return res[:MAX_STORIES]

# ---------------------------------------------------------------- images
def download_img(url):
    r = requests.get(url, headers=UA, timeout=25)
    r.raise_for_status()
    im = Image.open(io.BytesIO(r.content)).convert("RGB")
    if im.width < 500 or im.height < 280:
        raise ValueError("small image")
    return im

def og_image(link):
    t = requests.get(link, headers=UA, timeout=25).text
    for pat in (r'property=["\']og:image["\'][^>]*content=["\']([^"\']+)',
                r'content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']'):
        m = re.search(pat, t)
        if m: return m.group(1).replace("&amp;", "&")
    return None

def ai_image(client, prompt):
    full = f"Photorealistic news photograph, 16:9, natural lighting, no text, no logos, no watermark. {prompt}"
    try:
        if not USE_GEMINI_IMAGE: raise RuntimeError("gemini image disabled (free quota saver)")
        r = client.models.generate_content(model=IMG_MODEL, contents=full,
            config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]))
        for p in r.candidates[0].content.parts:
            if getattr(p, "inline_data", None) and p.inline_data.data:
                return Image.open(io.BytesIO(p.inline_data.data)).convert("RGB")
    except Exception as ex:
        print("gemini image fail:", str(ex)[:150])
    try:
        from urllib.parse import quote
        r = requests.get(f"https://image.pollinations.ai/prompt/{quote(full)}?width=1280&height=720&nologo=true", timeout=45)
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as ex:
        print("pollinations fail:", str(ex)[:150])
    return None

def get_bg(client, s):
    im = None
    if s.get("image"):
        try: im = download_img(s["image"])
        except Exception: pass
    if im is None:
        try:
            u = og_image(s["link"])
            if u: im = download_img(u)
        except Exception: pass
    if im is not None:
        # source logo / watermark hataunna: kinara crop
        w, h = im.size
        im = im.crop((int(w * .04), int(h * .03), int(w * .96), int(h * .91)))
    else:
        im = ai_image(client, s["image_prompt"])
    if im is None:
        im = Image.new("RGB", (1920, 1080), (10, 30, 90))
    return ImageOps.fit(im, (1920, 1080), method=Image.LANCZOS)

# ---------------------------------------------------------------- overlay
def load_font(size):
    paths = [str(BASE / "font.ttf")] + glob.glob("/usr/share/fonts/**/NotoSansDevanagari-Bold.ttf", recursive=True) \
        + glob.glob("/usr/share/fonts/**/NotoSansDevanagari*Bold*.ttf", recursive=True) \
        + glob.glob("/usr/share/fonts/**/Noto*Devanagari*.ttf", recursive=True)
    for p in paths:
        if os.path.exists(p):
            try: return ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM)
            except Exception:
                try: return ImageFont.truetype(p, size)
                except Exception: pass
    return ImageFont.load_default()

def make_overlay(headline, path):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    for y in range(H - 230, H):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, int(170 * (y - (H - 230)) / 230)))
    y0, y1 = 570, 645; mid = (y0 + y1) // 2
    d.polygon([(225, y0), (1215, y0), (1191, y1), (201, y1)], fill=(196, 14, 28, 255))
    d.polygon([(70, y0), (240, y0), (216, y1), (46, y1)], fill=(255, 255, 255, 255))
    for i in range(3):
        x = 92 + i * 36
        d.polygon([(x, y0 + 16), (x + 14, y0 + 16), (x + 30, mid), (x + 14, y1 - 16), (x, y1 - 16), (x + 16, mid)],
                  fill=(245, 150, 20, 255))
    size = 44
    while size > 22:
        f = load_font(size)
        if d.textlength(headline, font=f) <= 880: break
        size -= 2
    d.text((725, mid), headline, font=f, fill="white", anchor="mm")
    logo = BASE / "Logo.png"
    if logo.exists():
        lg = Image.open(logo).convert("RGBA"); r = 70 / lg.height
        lg = lg.resize((int(lg.width * r), 70), Image.LANCZOS)
        im.alpha_composite(lg, (24, 18))
    im.save(path)

# ---------------------------------------------------------------- audio / video
STYLE = "formal Nepali TV news anchor, clear, confident, steady and slightly brisk"

def tts_gemini(client, text, out_wav):
    import base64
    last = None
    for a in range(5):
        try:
            if "tts" in TTS_MODEL and TTS_MODEL.startswith("gemini-3"):
                # Gemini 3.x TTS: Interactions API (google-genai >= 2.25.0)
                it = client.interactions.create(
                    model=TTS_MODEL,
                    input=[{"type": "user_input", "content": [{
                        "type": "text", "text": text,
                        "annotations": [{"type": "speech_metadata", "style": STYLE}]}]}],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": VOICE}]},
                )
                data = base64.b64decode(it.output_audio.data)
                if data[:4] == b"RIFF":
                    Path(out_wav).write_bytes(data)
                else:  # raw PCM 24k mono 16-bit
                    with wave.open(str(out_wav), "wb") as wf:
                        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000); wf.writeframes(data)
            else:
                # Gemini 2.5 TTS models
                r = client.models.generate_content(model=TTS_MODEL, contents=f"Read in Nepali as a {STYLE}:\n\n{text}",
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)))))
                pcm = r.candidates[0].content.parts[0].inline_data.data
                with wave.open(str(out_wav), "wb") as wf:
                    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000); wf.writeframes(pcm)
            return
        except Exception as ex:
            last = ex; print("tts retry:", str(ex)[:200])
            if "PerDay" in str(ex) or "not found" in str(ex).lower() or "NOT_FOUND" in str(ex): raise
            time.sleep(6 * (a + 1))
    raise last

def tts_edge(text, out_wav):
    import asyncio, edge_tts
    mp3 = Path(str(out_wav) + ".mp3")
    async def go():
        await edge_tts.Communicate(text, EDGE_VOICE, rate=EDGE_RATE).save(str(mp3))
    last = None
    for a in range(3):
        try:
            asyncio.run(go())
            if mp3.exists() and mp3.stat().st_size > 2000:
                sh(["ffmpeg", "-y", "-i", str(mp3), "-ar", "44100", "-ac", "1", str(out_wav)])
                return
        except Exception as ex:
            last = ex; time.sleep(3 * (a + 1))
    raise last or RuntimeError("edge tts empty")

def tts_gemini_fast(client, text, out_wav):
    raw = Path(str(out_wav) + ".g.wav")
    tts_gemini(client, text, raw)
    sh(["ffmpeg", "-y", "-i", str(raw), "-af", f"atempo={SPEED}", "-ar", "44100", "-ac", "1", str(out_wav)])

def make_all_audio(client, stories):
    """Gemini voice jaha samma chalchha tyahi samma; limit sakiye pachhi baki samachar Sagar (edge) voice ma."""
    paths, gemini_ok = [], env("TTS_ENGINE", "gemini") != "edge"
    g = e = 0
    for k, s in enumerate(stories):
        out = WORK / f"raw{k}.wav"
        done = False
        print(f"voice {k}...", flush=True)
        if gemini_ok:
            try:
                tts_gemini_fast(client, s["script"], out); done = True; g += 1
            except Exception as ex:
                gemini_ok = False
                print(f"gemini voice stopped at story {k}, rest -> Sagar:", str(ex)[:200])
        if not done:
            try:
                tts_edge(s["script"], out); done = True; e += 1
            except Exception as ex:
                print(f"edge voice failed on story {k}:", str(ex)[:200])
        paths.append(out if done else None)
    print(f"voices: gemini={g} sagar={e}")
    return paths

def duration(p):
    return float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).strip())

def make_clip(i, bg, headline, raw_wav):
    bgp, ovp, vp, clip = WORK / f"bg{i}.jpg", WORK / f"ov{i}.png", WORK / f"v{i}.wav", WORK / f"clip{i}.mp4"
    bg.save(bgp, quality=92); make_overlay(headline, ovp)
    sh(["ffmpeg", "-y", "-i", str(raw_wav), "-af", "dynaudnorm,apad=pad_dur=0.4",
        "-ar", "44100", "-ac", "2", str(vp)])
    dur = duration(vp)
    sh(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(bgp), "-loop", "1", "-i", str(ovp), "-i", str(vp),
        "-filter_complex",
        f"[0:v]zoompan=z='min(1+0.00035*on,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}[v];"
        f"[v][1:v]overlay=0:0,format=yuv420p[o]",
        "-map", "[o]", "-map", "2:a", "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-r", str(FPS), "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "160k", str(clip)])
    return clip, dur

def edge_frame(clip, last):
    out = WORK / f"{clip.stem}_{'last' if last else 'first'}.png"
    args = ["ffmpeg", "-y"] + (["-sseof", "-0.15"] if last else []) + ["-i", str(clip), "-frames:v", "1", "-update", "1", str(out)]
    sh(args)
    return Image.open(out).convert("RGB")

def make_transition(i, a_img, b_img):
    out = WORK / f"trans{i}.mp4"
    n, sl = 15, 150
    p = subprocess.Popen(["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(BASE / "whoosh.mp3"), "-t", "0.6", "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "23", "-r", str(FPS), "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "160k", "-shortest", str(out)],
        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for k in range(n):
        t = k / (n - 1)
        if t <= 0.5:
            fr = a_img.copy(); x = -sl + (W + sl) * (t * 2); d = ImageDraw.Draw(fr)
            d.polygon([(0, 0), (x + sl + 40, 0), (x + 40, H), (0, H)], fill=(20, 40, 120))
            d.polygon([(0, 0), (x + sl, 0), (x, H), (0, H)], fill=(196, 14, 28))
        else:
            fr = b_img.copy(); x = -sl + (W + sl) * ((t - 0.5) * 2); d = ImageDraw.Draw(fr)
            d.polygon([(x + sl, 0), (W, 0), (W, H), (x, H)], fill=(20, 40, 120))
            d.polygon([(x + sl + 40, 0), (W, 0), (W, H), (x + 40, H)], fill=(196, 14, 28))
        p.stdin.write(fr.tobytes())
    p.stdin.close(); p.wait()
    return out

def build_video(clips):
    lst = WORK / "list.txt"
    lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    joined, final = WORK / "joined.mp4", BASE / "final.mp4"
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
    music = BASE / "for news .mp3"
    if not music.exists():
        c = [m for m in glob.glob(str(BASE / "*.mp3")) if "whoosh" not in m.lower()]
        music = Path(c[0]) if c else None
    mixed = False
    if music:
        try:
            sh(["ffmpeg", "-y", "-i", str(joined), "-stream_loop", "-1", "-i", str(music), "-filter_complex",
                f"[1:a]volume={MUSIC_VOL}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]",
                "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(final)])
            mixed = True
        except Exception as ex:
            print("MUSIC FILE BAD -> video bina music ko:", music.name, music.stat().st_size, "bytes;", str(ex)[-200:])
    if not mixed:
        shutil.copy(joined, final)
    return final

# ---------------------------------------------------------------- upload
def upload_facebook(path, title, desc):
    pid, tok = env("FB_PAGE_ID"), env("FB_PAGE_TOKEN")
    if not (pid and tok): print("FB skipped"); return False
    with open(path, "rb") as f:
        r = requests.post(f"https://graph-video.facebook.com/v21.0/{pid}/videos",
            data={"access_token": tok, "title": title, "description": desc}, files={"source": f}, timeout=(30, 1500))
    print("FB:", r.status_code, r.text[:300])
    return r.ok

def upload_youtube(path, title, desc):
    cid, sec, rt = env("YT_CLIENT_ID"), env("YT_CLIENT_SECRET"), env("YT_REFRESH_TOKEN")
    if not (cid and sec and rt): print("YT skipped"); return False
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    cred = Credentials(None, refresh_token=rt, token_uri="https://oauth2.googleapis.com/token",
                       client_id=cid, client_secret=sec, scopes=["https://www.googleapis.com/auth/youtube.upload"])
    yt = build("youtube", "v3", credentials=cred)
    body = {"snippet": {"title": title[:100], "description": desc[:4900], "categoryId": "25",
                        "tags": ["Nepal", "Nepali news", "नेपाली समाचार", "हाम्रो खबर"]},
            "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        st, resp = req.next_chunk()
    print("YT:", resp.get("id"))
    return True

# ---------------------------------------------------------------- main
def main():
    client = genai.Client(api_key=env("GEMINI_API_KEY"), http_options=types.HttpOptions(api_version="v1beta", timeout=90000))
    state = load_state()
    cands = fetch_candidates(state["links"])
    print(f"slot={SLOT} age={MAX_AGE}h max={MAX_STORIES} candidates={len(cands)}")
    if len(cands) < 3: sys.exit("not enough news")
    stories = pick_stories(client, cands)
    print("picked", len(stories))
    clips, used, chapters, t = [], [], [], 0.0
    prev_last = None
    print("making voices...", flush=True)
    audio = make_all_audio(client, stories)
    print("voices done, rendering clips...", flush=True)
    for k, s in enumerate(stories):
        i = len(used)
        try:
            raw = audio[k]
            if raw is None: continue
            print(f"story {k}: photo", flush=True)
            bg = get_bg(client, s)
            print(f"story {k}: clip", flush=True)
            clip, dur = make_clip(i, bg, s["headline"], raw)
            first = edge_frame(clip, False)
            if prev_last is not None:
                clips.append(make_transition(i, prev_last, first)); t += 0.6
            prev_last = edge_frame(clip, True)
            chapters.append(f"{int(t // 60):02d}:{int(t % 60):02d} {s['headline']}")
            clips.append(clip); t += dur; used.append(s["link"])
            print("ok", i, s["headline"])
        except Exception as ex:
            print("story fail:", s["headline"], str(ex)[:300])
    if len(used) < 3: sys.exit("too few stories rendered")
    print("joining video...", flush=True)
    final = build_video(clips)
    print("uploading...", flush=True)
    today = datetime.now(NPT).strftime("%Y-%m-%d")
    title = f"हाम्रो खबर | {SLOT_NE} मुख्य समाचार | {today}"
    desc = title + "\n\n" + "\n".join(chapters) + "\n\n#नेपालीसमाचार #HamraiKhabar #Nepal"
    ok_fb = upload_facebook(final, title, desc)
    try: ok_yt = upload_youtube(final, title, desc)
    except Exception as ex: print("YT fail:", str(ex)[:400]); ok_yt = False
    if ok_fb or ok_yt:
        state["links"] = (state["links"] + used)[-600:]
        STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    else:
        sys.exit("both uploads failed")

if __name__ == "__main__":
    main()
