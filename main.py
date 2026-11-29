"""
हाम्रै खबर - Nepali news video bot (updated).
Usage:
  python main.py morning
  python main.py afternoon

Assets in repository root:
  Logo.png
  Intro video .mp4
  outro_thank_you.mp4
  News background.mp3

Only Onlinekhabar and Setopati RSS are used. Article images are used as fallback.
Locally supplied video clips are used only when their filenames closely match a story.
"""
import os, sys, re, io, json, time, glob, wave, base64, shutil, subprocess, datetime, calendar, asyncio
from urllib.parse import urljoin, urlparse
from html import unescape

import requests
import feedparser
import edge_tts
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

FFMPEG = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
OUT = "out"
os.makedirs(OUT, exist_ok=True)

MODE = sys.argv[1] if len(sys.argv) > 1 else "morning"
W, H, FPS = 1920, 1080, 25
MAX_AGE_H = 6
MAX_STORIES = 10
VOICE_NAME = os.environ.get("TTS_VOICE", "ne-NP-SagarNeural")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
YT_PRIVACY = os.environ.get("UPLOAD_PRIVACY", "private")
FB_PAGE_NAME = os.environ.get("FB_PAGE_NAME", "Hamro Chitwan Ramro Chitwan")
MUSIC_GAIN = float(os.environ.get("MUSIC_VOLUME", "0.045"))  # narration भन्दा निकै कम

NPT = datetime.timezone(datetime.timedelta(hours=5, minutes=45))
NOW = datetime.datetime.now(NPT)
FEEDS = ["https://www.onlinekhabar.com/feed", "https://www.setopati.com/feed"]
BAD_TERMS = (
    "राशिफल", "ज्योतिष", "भविष्यफल", "मनोरञ्जन", "चलचित्र", "गीत", "सिनेमा",
    "फिचर", "विशेष रिपोर्ट", "अन्तर्वार्ता", "प्रोफाइल", "विचार", "सम्पादकीय",
    "विज्ञापन", "प्रायोजित", "sponsored", "advertisement", "horoscope",
    "entertainment", "interview", "opinion", "editorial", "profile", "feature"
)
SENSITIVE_TERMS = ("बलात्कार", "यौन हिंसा", "बाल यौन", "आत्महत्या", "suicide", "rape")
CATEGORY_ORDER = {
    "national_politics": 0, "accident": 1, "international": 2,
    "sports": 3, "other": 4, "weather": 5
}
MONTHS = ["जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई",
          "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"]
def deva(v):
    return str(v).translate(str.maketrans("0123456789", "०१२३४५६७८९"))

def bs_date():
    try:
        import nepali_datetime
        n = nepali_datetime.date.from_datetime_date(NOW.date())
        months = ["बैशाख","जेठ","असार","श्रावण","भदौ","असोज","कार्तिक","मङ्सिर","पौष","माघ","फागुन","चैत"]
        return deva(f"{n.year} {months[n.month-1]} {n.day} गते")
    except Exception:
        return deva(f"{NOW.day} {MONTHS[NOW.month-1]} {NOW.year}")

def run(cmd, timeout=900):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError("Command failed: " + " ".join(cmd[:5]) + "\n" + p.stderr[-2500:])
    return p

def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()

def age_hours(entry):
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    return None if not t else (time.time() - calendar.timegm(t)) / 3600

def is_rejected(title, summary=""):
    s = (title + " " + summary).lower()
    return any(x.lower() in s for x in BAD_TERMS + SENSITIVE_TERMS)

def fetch_news(max_age_hours=MAX_AGE_H):
    posted = set()
    try:
        posted = set(json.load(open("posted.json", encoding="utf-8")))
    except Exception:
        pass
    found, seen = [], set()
    for feed_url in FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            source = clean(feed.feed.get("title", feed_url))
            for e in feed.entries[:50]:
                title = clean(e.get("title", ""))
                summary = clean(e.get("summary", ""))[:500]
                age = age_hours(e)
                link = e.get("link", "")
                if not title or not link or age is None or age < -1 or age > max_age_hours:
                    continue
                if link in posted or title.lower() in seen or is_rejected(title, summary):
                    continue
                seen.add(title.lower())
                image = ""
                for key in ("media_content", "media_thumbnail"):
                    for m in e.get(key, []) or []:
                        if m.get("url"):
                            image = m["url"]; break
                    if image: break
                if not image:
                    blob = e.get("summary", "") + " ".join(c.get("value", "") for c in e.get("content", []) or [])
                    m = re.search(r'<img[^>]+src=["\']([^"\']+)', blob, re.I)
                    image = m.group(1) if m else ""
                found.append({"title": title, "summary": summary, "link": link,
                              "source": source, "image": image, "age": max(0, age)})
        except Exception as ex:
            print("RSS error:", feed_url, ex)
    found.sort(key=lambda x: x["age"])
    return found


def gemini_json(prompt):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY secret छैन।")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.25,
            "maxOutputTokens": 12000
        }
    }

    for attempt in range(1, 6):
        try:
            r = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_KEY},
                json=body,
                timeout=180
            )

            if r.status_code == 429:
                raise RuntimeError(
                    "Gemini quota 429: API quota पुगेको छ। पछि पुनः प्रयास गर्नुहोस्।"
                )

            if r.status_code == 404:
                raise RuntimeError(
                    f"Gemini model {GEMINI_MODEL} उपलब्ध छैन।"
                )

            if r.status_code in (500, 502, 503, 504):
                if attempt < 5:
                    wait = 15 * attempt
                    print(
                        f"Gemini {r.status_code}: प्रयास "
                        f"{attempt}/5 असफल। {wait} सेकेन्डपछि पुनः प्रयास..."
                    )
                    time.sleep(wait)
                    continue

                raise RuntimeError(
                    f"Gemini {r.status_code}: ५ पटक प्रयास गर्दा पनि उपलब्ध भएन।"
                )

            r.raise_for_status()
            result = r.json()
            raw = result["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(raw)

        except requests.exceptions.RequestException as e:
            if attempt == 5:
                raise RuntimeError(f"Gemini connection असफल: {e}")
            wait = 15 * attempt
            print(f"Connection समस्या। {wait} सेकेन्डपछि पुनः प्रयास...")
            time.sleep(wait)

    raise RuntimeError("Gemini response आएन।")


def classify_and_write(news):
    listing = "\n".join(f"{i+1}. [{n['age']:.1f} घण्टा अघि] शीर्षक: {n['title']} | सारांश: {n['summary']}"
                        for i,n in enumerate(news))
    prompt = f"""
तिमी नेपाली समाचार सम्पादक हौ। तलको सूचीबाट बढीमा {MAX_STORIES} वटा फरक र महत्त्वपूर्ण समाचार छान।
प्राथमिकता क्रम अनिवार्य: राष्ट्रिय राजनीति, दुर्घटना/विपद्, अन्तर्राष्ट्रिय, खेलकुद, अन्य, मौसम (मौसम सधैं अन्तिम)।
विज्ञापन, प्रायोजित, मनोरञ्जन, फिचर, विचार/सम्पादकीय, अन्तर्वार्ता, प्रोफाइल, राशिफल र संवेदनशील समाचार हटाऊ।
शीर्षक ३-६ शब्दको, छोटो, पूर्ण अर्थ दिने र एकै लाइनमा अट्ने हुनुपर्छ। narration ३५-५० शब्दको सरल स्वाभाविक नेपाली होस्।
सूचीबाहिरको तथ्य, नाम, अंक वा विवरण नथप। एउटै घटना दोहोर्‍याएर नछान।
type यीमध्ये एउटा मात्र: national_politics, accident, international, sports, other, weather.
ref सूचीको नम्बर integer हो।
JSON मात्र:
{{"title":"YouTube शीर्षक","description":"२-३ वाक्य विवरण","items":[{{"ref":1,"headline":"छोटो पूरा शीर्षक","narration":"वाचन","type":"other"}}]}}
समाचार सूची:
{listing}
"""
    data = gemini_json(prompt)
    valid = []
    seen = set()
    for it in data.get("items", []):
        try: ref = int(it["ref"])
        except Exception: continue
        if ref < 1 or ref > len(news) or ref in seen: continue
        if it.get("type") not in CATEGORY_ORDER: continue
        if is_rejected(news[ref-1]["title"], news[ref-1]["summary"]): continue
        it["ref"] = ref
        it["headline"] = clean(it.get("headline", ""))[:70]
        it["narration"] = clean(it.get("narration", ""))
        if not it["headline"] or not it["narration"]: continue
        valid.append(it); seen.add(ref)
    valid.sort(key=lambda x: CATEGORY_ORDER[x["type"]])
    return data, valid[:MAX_STORIES]

def article_image(news_item, index):
    urls = [news_item.get("image", "")]
    try:
        r = requests.get(news_item["link"], headers={"User-Agent":"Mozilla/5.0"}, timeout=20)
        r.raise_for_status()
        for tag in re.findall(r"<meta[^>]+>", r.text, re.I):
            prop = re.search(r'(?:property|name)=["\']([^"\']+)', tag, re.I)
            cont = re.search(r'content=["\']([^"\']+)', tag, re.I)
            if prop and cont and prop.group(1).lower() in ("og:image","twitter:image"):
                urls.append(unescape(cont.group(1)))
    except Exception as ex:
        print("Article page fetch:", ex)
    for u in urls:
        if not u: continue
        try:
            u = urljoin(news_item["link"], u)
            r = requests.get(u, headers={"User-Agent":"Mozilla/5.0"}, timeout=25)
            r.raise_for_status()
            if not r.headers.get("content-type","").lower().startswith("image"): continue
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            if im.width < 600 or im.height < 300: continue
            p = f"{OUT}/story_{index}.jpg"; im.save(p, quality=92); return p
        except Exception: pass
    return None

def tokens(s):
    return set(re.findall(r"[a-z0-9]{3,}|[\u0900-\u097f]{2,}", (s or "").lower()))

def local_video_for_story(title):
    # Only use locally supplied clips whose filenames match the story; never scrape article videos.
    candidates = glob.glob("news_videos/**/*.mp4", recursive=True) + glob.glob("assets/videos/**/*.mp4", recursive=True)
    wanted = tokens(title)
    best, score = None, 0
    for p in candidates:
        score_now = len(wanted & tokens(os.path.basename(p).replace("_"," ").replace("-"," ")))
        if score_now > score:
            best, score = p, score_now
    return best if score >= 1 else None

def get_font(size):
    env = os.environ.get("FONT_PATH")
    paths = [env] if env else []
    paths += glob.glob("/usr/share/fonts/**/*Devanagari*Bold*.ttf", recursive=True)
    paths += glob.glob("/usr/share/fonts/**/*NotoSansDevanagari*.ttf", recursive=True)
    for p in paths:
        if p and os.path.exists(p):
            try: return ImageFont.truetype(p, size)
            except Exception: pass
    return ImageFont.load_default()

def make_overlay(headline, path):
    im = Image.new("RGBA", (W,H), (0,0,0,0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, H-205, W, H), fill=(5,13,32,225))
    d.rectangle((0,H-205,18,H), fill=(220,20,35,255))
    f = get_font(66)
    while d.textbbox((0,0), headline, font=f)[2] > W-150 and getattr(f,"size",40) > 30:
        f = get_font(f.size-2)
    d.text((70,H-160), headline, font=f, fill=(255,255,255,255), stroke_width=2, stroke_fill=(0,0,0,180))
    if os.path.exists("Logo.png"):
        try:
            logo = Image.open("Logo.png").convert("RGBA")
            logo.thumbnail((340,130))
            im.alpha_composite(logo,(55,45))
        except Exception as ex: print("Logo.png read error:", ex)
    im.save(path)

async def edge_save(text, path):
    await edge_tts.Communicate(text, VOICE_NAME).save(path)

def make_voice(text, path):
    asyncio.run(edge_save(text, path))
    if not os.path.exists(path) or os.path.getsize(path) < 1000:
        raise RuntimeError("TTS आवाज बनेन।")
    wav = path.replace(".mp3",".wav")
    run([FFMPEG,"-y","-i",path,"-af","atempo=1.08,loudnorm=I=-15:TP=-1.5:LRA=7",
         "-ar","44100","-ac","2",wav])
    return wav

def media_clip(media, voice, overlay, output, is_video=False):
    # Narration audio starts at t=0; no early voice lead-in.
    if is_video:
        cmd = [FFMPEG,"-y","-stream_loop","-1","-i",media,"-i",voice,"-loop","1","-i",overlay]
    else:
        cmd = [FFMPEG,"-y","-loop","1","-framerate",str(FPS),"-i",media,"-i",voice,"-loop","1","-i",overlay]
    vf = ("[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
          "zoompan=z='min(zoom+0.00035,1.08)':d=1:s=1920x1080:fps=25,setsar=1[bg];"
          "[bg][2:v]overlay=0:0:format=auto[v]")
    # For video input, keep it moving; photos get a gentle zoom.
    if is_video:
        vf = ("[0:v]fps=25,scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1[bg];"
              "[bg][2:v]overlay=0:0:format=auto[v]")
    run(cmd+["-filter_complex",vf,"-map","[v]","-map","1:a","-c:v","libx264","-preset","veryfast",
             "-r","25","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-shortest",output],timeout=600)

def normalize_extra(path, outpath):
    # Standardize intro/outro to same resolution, frame rate, video/audio codecs.
    run([FFMPEG,"-y","-i",path,"-f","lavfi","-i","anullsrc=r=44100:cl=stereo",
         "-filter_complex","[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=25,setsar=1[v]",
         "-map","[v]","-map","0:a?","-map","1:a","-c:v","libx264","-preset","veryfast",
         "-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-shortest",outpath])

def make_transition_card(path, text):
    im=Image.new("RGB",(W,H),(8,18,45)); d=ImageDraw.Draw(im)
    f=get_font(88); d.text((W//2,H//2),text,font=f,fill="white",anchor="mm")
    d.text((W//2,H//2+145),"I LOVE CHITWAN",font=ImageFont.load_default(),fill=(255,210,35),anchor="mm")
    im.save(path)

def concat_and_mix(clips, final):
    # Add exact intro/outro filenames when present.
    sequence=[]
    for src,dst in [("Intro video .mp4",f"{OUT}/intro_norm.mp4")]:
        if os.path.isfile(src):
            normalize_extra(src,dst); sequence.append(dst)
    sequence += clips
    outro="outro_thank_you.mp4"
    if os.path.isfile(outro):
        normalize_extra(outro,f"{OUT}/outro_norm.mp4"); sequence.append(f"{OUT}/outro_norm.mp4")
    with open(f"{OUT}/concat.txt","w",encoding="utf-8") as f:
        for p in sequence:
            f.write("file '"+os.path.abspath(p).replace("'","'\\''")+"'\n")
    silent=f"{OUT}/joined_silent_music.mp4"
    run([FFMPEG,"-y","-f","concat","-safe","0","-i",f"{OUT}/concat.txt","-c","copy",silent],timeout=900)
    music="News background.mp3"
    if os.path.isfile(music):
        run([FFMPEG,"-y","-i",silent,"-stream_loop","-1","-i",music,"-filter_complex",
             f"[1:a]volume={MUSIC_GAIN}[bed];[0:a][bed]amix=inputs=2:duration=first:dropout_transition=2[a]",
             "-map","0:v","-map","[a]","-c:v","copy","-c:a","aac","-b:a","192k",final],timeout=900)
    else:
        print("News background.mp3 भेटिएन; background music नराखी export।")
        shutil.copyfile(silent,final)

def make_thumbnail(items, news, path):
    chosen=None
    for it in items:
        chosen=article_image(news[it["ref"]-1],999)
        if chosen: break
    if chosen:
        im=Image.open(chosen).convert("RGB").resize((1280,720))
    else: im=Image.new("RGB",(1280,720),(8,18,45))
    d=ImageDraw.Draw(im); f=get_font(60)
    d.rectangle((0,560,1280,720),fill=(5,13,32))
    d.text((45,590),"आजका प्रमुख समाचार",font=f,fill="white")
    im.save(path,quality=90)

def upload_youtube(video, thumb, meta):
    required=("YT_CLIENT_ID","YT_CLIENT_SECRET","YT_REFRESH_TOKEN")
    if not all(os.environ.get(k) for k in required):
        print("YouTube credentials छैनन्; भिडियो artifact मात्र तयार हुन्छ।"); return
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds=Credentials(None,refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    yt=build("youtube","v3",credentials=creds)
    body={"snippet":{"title":meta["title"][:100],"description":meta["description"][:4900],
          "tags":["नेपाल","समाचार","हाम्रै खबर","Nepal news"],"categoryId":"25","defaultLanguage":"ne"},
          "status":{"privacyStatus":YT_PRIVACY,"selfDeclaredMadeForKids":False,"containsSyntheticMedia":True}}
    req=yt.videos().insert(part="snippet,status",body=body,
        media_body=MediaFileUpload(video,chunksize=-1,resumable=True))
    response=None
    while response is None: _,response=req.next_chunk()
    print("YouTube uploaded:",response["id"])
    try: yt.thumbnails().set(videoId=response["id"],media_body=MediaFileUpload(thumb)).execute()
    except Exception as ex: print("Thumbnail upload failed:",ex)

def main():
    news=fetch_news(MAX_AGE_H)
    print(f"{MAX_AGE_H} घण्टाभित्रका ताजा/फिल्टरपछि समाचार:",len(news))
    if len(news) < 5:
        print("समाचार ५ भन्दा कम भएकाले १२ घण्टासम्मका समाचार खोजिँदैछ।")
        news = fetch_news(12)
        print("१२ घण्टाभित्रका समाचार:", len(news))
    if len(news)<3: raise SystemExit("१२ घण्टाभित्रका उपयुक्त समाचार ३ भन्दा कम भेटिए।")
    data,items=classify_and_write(news[:60])
    if len(items)<3: raise SystemExit("Gemini ले छानेका उपयुक्त समाचार ३ भन्दा कम छन्।")
    clips=[]; used_links=[]; credits=[]
    for i,it in enumerate(items,1):
        n=news[it["ref"]-1]
        video=local_video_for_story(n["title"])
        photo=None if video else article_image(n,i)
        if not video and not photo:
            print("सम्बन्धित भिडियो/फोटो नभएकाले हटाइयो:",n["title"]); continue
        media=video or photo
        overlay=f"{OUT}/overlay_{i}.png"; make_overlay(it["headline"],overlay)
        voice=make_voice(it["narration"],f"{OUT}/voice_{i}.mp3")
        clip=f"{OUT}/story_{i}.mp4"
        media_clip(media,voice,overlay,clip,is_video=bool(video))
        clips.append(clip); used_links.append(n["link"])
        if photo: credits.append(f"फोटो साभार: {n['source']}")
        print(f"Story {i} ready:",it["headline"])
    if len(clips)<3: raise SystemExit("भिडियो बनाउन पर्याप्त फोटो/क्लिप भेटिएन।")
    final=f"{OUT}/final_{MODE}.mp4"
    concat_and_mix(clips,final)
    thumb=f"{OUT}/thumbnail_{MODE}.jpg"
    make_thumbnail(items,news,thumb)
    source_lines=[f"- {news[it['ref']-1]['source']}: {news[it['ref']-1]['link']}" for it in items]
    description=(data.get("description","आजका प्रमुख नेपाली समाचार।")+"\n\nस्रोतहरू:\n"+
                 "\n".join(dict.fromkeys(source_lines))+"\n\nहाम्रै खबर - सधै समाचार, सत्य समाचार\n"
                 "वाचनमा AI आवाज प्रयोग गरिएको छ।")
    bs=bs_date()
    fb_text=(f"📰 {FB_PAGE_NAME} | आजका प्रमुख समाचार\n📅 {bs}\n\n"+
             "\n".join(f"{deva(i)}. {it['headline']}" for i,it in enumerate(items,1))+
             "\n\n#hamrochitwan #todaynews #nepalinews")
    with open(f"{OUT}/meta.json","w",encoding="utf-8") as f:
        json.dump({"title":data.get("title","आजका प्रमुख समाचार"),"description":description,
                   "fb_title":f"आजका प्रमुख समाचार | {bs}","fb_text":fb_text},f,ensure_ascii=False,indent=2)
    old=[]
    try: old=json.load(open("posted.json",encoding="utf-8"))
    except Exception: pass
    with open("posted.json","w",encoding="utf-8") as f:
        json.dump(list(dict.fromkeys(old+used_links))[-600:],f,ensure_ascii=False)
    upload_youtube(final,thumb,{"title":data.get("title","आजका प्रमुख समाचार"),"description":description})
    print("DONE:",final)

if __name__=="__main__":
    main()
