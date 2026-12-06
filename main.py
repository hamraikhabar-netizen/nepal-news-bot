Install GitHub Mobile for Android
GitHub Mobile for Android
hamraikhabar-netizen
nepal-news-bot
Repository navigation
Code
Issues
Pull requests
Actions
Projects
Security and quality
Insights
Settings
Commit 10cbccc
hamraikhabar-netizen
hamraikhabar-netizen
authored
last week
Verified
Update main.py
main
1 parent 
053dc2a
 commit 
10cbccc
1 file changed

+105
-149
Lines changed: 105 additions & 149 deletions
File tree
Filter files…
main.py
Search within code
 
‎main.py‎
+105
-149
Lines changed: 105 additions & 149 deletions
Original file line number	Diff line number	Diff line change
@@ -1,157 +1,113 @@
import os, shutil
from datetime import datetime, timezone, timedelta
import news, ai, render, youtube
NPT = timezone(timedelta(hours=5, minutes=45))
TARGET, MINIMUM = 10, 4
INTRO = os.getenv("INTRO", "0") == "1"   # set INTRO=1 / OUTRO=1 in the workflow to add title/credit cards
OUTRO = os.getenv("OUTRO", "0") == "1"
WORK, OUT = "build", "out"
BS_MONTHS = ["बैशाख", "जेठ", "असार", "साउन", "भदौ", "असोज", "कात्तिक", "मंसिर", "पुस", "माघ", "फागुन", "चैत"]
DAYS = ["सोमबार", "मंगलबार", "बुधबार", "बिहीबार", "शुक्रबार", "शनिबार", "आइतबार"]
def nepali_date(now):
    try:
        import nepali_datetime
        b = nepali_datetime.date.from_datetime_date(now.date())
        return f"{DAYS[now.weekday()]}, {render.nd(b.day)} {BS_MONTHS[b.month - 1]} {render.nd(b.year)}"
    except Exception:
        return f"{DAYS[now.weekday()]}, {render.nd(now.strftime('%Y-%m-%d'))}"
ORDER = ["politics", "accident", "international", "sports"]
QUOTA = {"politics": 3, "accident": 2, "international": 3, "sports": 2}
HEAD = {"politics": "राष्ट्रिय / राजनीति", "accident": "दुर्घटना", "international": "अन्तर्राष्ट्रिय", "sports": "खेलकुद"}
def cat_of(s):
    c = s.get("category", "politics")
    return c if c in ORDER else "politics"
def select(ranked):
    """Pick 10 stories (politics -> accident -> international -> sports), only ones with a usable photo."""
    chosen, used = [], set()
    def take(s):
        if s["link"] in used:
            return False
        used.add(s["link"])
        p = f"{WORK}/photo_{len(chosen)}.jpg"
        if news.download_photo(s["image"], p):
            s["photo"] = p
            chosen.append(s)
            return True
        print("photo failed, skipped:", s["title"])
        return False
    for c in ORDER:
        n = 0
        for s in ranked:
            if n >= QUOTA[c] or len(chosen) >= TARGET:
                break
            if cat_of(s) == c and s["link"] not in used and take(s):
                n += 1
    for s in ranked:  # fill the rest
        if len(chosen) >= TARGET:
            break
        take(s)
    chosen.sort(key=lambda s: ORDER.index(cat_of(s)))
    return chosen
def mmss(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"
"""Hamrai Khabar - Nepali news video bot"""
import os, sys, shutil, datetime as dt
import news, ai, render, youtube, facebook
BRAND = os.getenv("BRAND_NAME") or "हाम्रै खबर"
PRIVACY = (os.getenv("UPLOAD_PRIVACY") or "private").strip().lower()
MUSIC_VOLUME = float(os.getenv("MUSIC_VOLUME") or "0.045")
WORK, OUT = "work", "output"
SLOTS = {   # label, kati news, kati ghanta ko (None = aaja bihan 7 baje dekhi)
    "morning":   {"label": "बिहानका",  "limit": 10, "hours": 8},
    "afternoon": {"label": "दिउँसोका", "limit": 10, "hours": 8},
    "evening":   {"label": "साँझका",   "limit": 20, "hours": None},
}
DEV = str.maketrans("0123456789", "०१२३४५६७८९")
def pick_slot(now):
    s = (os.getenv("SLOT") or "").strip().lower()
    if s in SLOTS:
        return s
    return "morning" if now.hour < 11 else "afternoon" if now.hour < 16 else "evening"
def stamp(sec):
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"


def main():
    shutil.rmtree(WORK, ignore_errors=True); os.makedirs(WORK); os.makedirs(OUT, exist_ok=True)
    now = datetime.now(NPT)
    edition = "बिहानको" if now.hour < 12 else "दिउँसोको" if now.hour < 17 else "साँझको"
    date_str = nepali_date(now)
    cands = news.fetch_candidates()
    if len(cands) < MINIMUM:
        print("Not enough fresh news with photos; skipping."); return
    ranked = ai.pick(cands)
    stories = select(ranked)
    if len(stories) < MINIMUM:
        print("Too few stories with usable photos; skipping."); return
    total = len(stories)
    # images
    render.make_transparent(f"{WORK}/clear.png")
    if INTRO:
        render.make_intro(f"{WORK}/intro.png", edition, date_str, total)
    if OUTRO:
        render.make_outro(f"{WORK}/outro.png", date_str)
    for i, s in enumerate(stories, 1):
        render.make_slide(s["photo"], s, i, total, edition, date_str, f"{WORK}/bg_{i}.png", f"{WORK}/ov_{i}.png")
    render.make_thumb(stories[0]["photo"], stories[0]["headline"], edition, date_str, total, f"{OUT}/thumb.jpg")
    # narration (like the reference video: news starts directly, no intro/outro card unless INTRO/OUTRO=1)
    texts, bgs, ovs = [], [], []
    if INTRO:
        texts.append(f"नमस्कार! यहाँ {date_str}, {edition} मुख्य {render.nd(total)} समाचार प्रस्तुत छन्।")
        bgs.append(f"{WORK}/intro.png"); ovs.append(f"{WORK}/clear.png")
    for i, s in enumerate(stories, 1):
        texts.append(s["narration"])
        bgs.append(f"{WORK}/bg_{i}.png"); ovs.append(f"{WORK}/ov_{i}.png")
    if OUTRO:
        texts.append("हेर्नुभएकोमा धन्यवाद। थप समाचारका लागि च्यानल सब्स्क्राइब गर्नुहोस्। समाचार स्रोत: अनलाइनखबर र सेतोपाटी।")
        bgs.append(f"{WORK}/outro.png"); ovs.append(f"{WORK}/clear.png")
    wavs = [f"{WORK}/narr_{i}.wav" for i in range(len(texts))]
    print("TTS engine used:", ai.tts_all(texts, wavs))
    # timeline
    n = len(texts)
    off = 1 if INTRO else 0  # index of the first story clip
    lead = [(0.8 if (INTRO and i == 0) else (render.T + 0.15 if i > 0 else 0.6)) for i in range(n)]
    tail = [0.6] * n
    tail[-1] = 3.5 if OUTRO else 1.8
    durs = [lead[i] + render.wav_dur(wavs[i]) + tail[i] for i in range(n)]
    starts = [0.0]
    for i in range(1, n):
        starts.append(starts[-1] + durs[i - 1] - render.T)
    total_len = starts[-1] + durs[-1]
    narr_starts = [starts[i] + lead[i] for i in range(n)]
    fade_at = ({1} if INTRO else set()) | ({n - 1} if OUTRO else set())
    clips = []
    for i in range(n):
        c = f"{WORK}/clip_{i}.mp4"
        render.render_clip(bgs[i], ovs[i], durs[i], c, lead[i])
        clips.append(c)
    render.build_audio(wavs, narr_starts, starts, total_len, f"{WORK}/mix.wav")
    video = f"{OUT}/news.mp4"
    render.build_video(clips, starts, total_len, f"{WORK}/mix.wav", video, fade_at)
    # description (with credits)
    lines = [f"{edition} मुख्य {render.nd(total)} समाचार | {date_str}", ""]
    last = None
    now = dt.datetime.now(news.NPT)
    slot = pick_slot(now)
    cfg = SLOTS[slot]
    if cfg["hours"]:
        since = now - dt.timedelta(hours=cfg["hours"])
    else:
        since = now.replace(hour=7, minute=0, second=0, microsecond=0)
    print(f"slot={slot} limit={cfg['limit']} since={since:%Y-%m-%d %H:%M} NPT")
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK); os.makedirs(OUT, exist_ok=True)
    stories = news.get_stories(since.astimezone(dt.timezone.utc), cfg["limit"], WORK)
    if len(stories) < 3:
        print("Photo sahit news pugena (3 bhanda kam) - video banaiyena.")
        return 0
    n = len(stories)
    n_txt = str(n).translate(DEV)
    date_txt = now.strftime("%Y-%m-%d").translate(DEV)
    # ---- script + voice ----
    items = []
    intro_text = (f"नमस्कार, {BRAND}मा तपाईंलाई स्वागत छ। {cfg['label']} {n_txt} मुख्य समाचारसहित "
                  f"हामी उपस्थित छौँ।")
    outro_text = (f"यतिमै {cfg['label']} समाचार समाप्त गर्दछौँ। थप समाचारका लागि {BRAND}सँगै रहनुहोस्। धन्यवाद।")
    render.make_card(BRAND, f"{cfg['label']} {n_txt} मुख्य समाचार", date_txt, f"{WORK}/intro.jpg")
    render.make_card(BRAND, "धन्यवाद", "च्यानल सब्सक्राइब गर्नुहोला", f"{WORK}/outro.jpg")
    items.append({"photo": f"{WORK}/intro.jpg", "overlay": None, "text": intro_text, "headline": None})
    for i, s in enumerate(stories):
        c = cat_of(s)
        if c != last:
            lines += ["", f"▶ {HEAD[c]}"]
            last = c
        lines += [f"{mmss(starts[i + off])} {s['headline']}", f"   स्रोत: {s['source']} — {s['link']}"]
    lines += ["", "क्रेडिट:",
              "समाचार स्रोत: अनलाइनखबर (https://www.onlinekhabar.com) र सेतोपाटी (https://www.setopati.com)",
              "तस्बिरहरू: सम्बन्धित समाचार स्रोतहरू",
              "समाचार छनोट, समाचार वाचन (AI आवाज) र भिडियो स्वचालित प्रविधिबाट तयार गरिएको हो।",
              "", "#नेपाल #समाचार #NepalNews #आजकासमाचार"]
    desc = "\n".join(lines)
    title = f"आजका मुख्य {render.nd(total)} समाचार | {edition} समाचार | {date_str}"
    open(f"{OUT}/description.txt", "w").write(title + "\n\n" + desc)
    if os.getenv("YT_REFRESH_TOKEN"):
        youtube.upload(video, f"{OUT}/thumb.jpg", title, desc,
                       ["Nepal news", "नेपाली समाचार", "आजका समाचार", "Nepali news", "समाचार"])
        h, narr = ai.write_script(s)
        print(f"[{i + 1}] {h}")
        ov = f"{WORK}/ov_{i:02d}.png"
        render.make_overlay(h, s["source"], ov)
        items.append({"photo": s["photo"], "overlay": ov, "text": narr, "headline": h})
    items.append({"photo": f"{WORK}/outro.jpg", "overlay": None, "text": outro_text, "headline": None})
    for i, it in enumerate(items):
        it["wav"] = f"{WORK}/voice_{i:02d}.wav"
        it["dur"] = ai.tts(it["text"], it["wav"])
    # ---- render ----
    render.make_transition_frames(f"{WORK}/tr")
    whoosh = render.find_asset("whoosh.mp3")
    music = render.find_asset("for news*.mp3", "bg.mp3")
    print("whoosh:", whoosh, "| music:", music)
    segs, t, chapters = [], 0.0, []
    for i, it in enumerate(items):
        out = f"{WORK}/seg_{i:02d}.mp4"
        if it["headline"]:
            chapters.append(f"{stamp(t)} {it['headline']}")
        t += render.build_segment(it["photo"], it["overlay"], it["wav"], it["dur"], out,
                                  i == 0, i == len(items) - 1, f"{WORK}/tr", whoosh)
        segs.append(out)
    final = f"{OUT}/news.mp4"
    render.join_with_music(segs, final, music, MUSIC_VOLUME)
    thumb = f"{OUT}/thumbnail.jpg"
    render.make_thumbnail(stories[0]["photo"], f"{cfg['label']} {n_txt} मुख्य समाचार", BRAND, thumb)
    # ---- publish ----
    title = f"{cfg['label']} {n_txt} मुख्य समाचार | {BRAND} | {date_txt}"
    desc = (f"{BRAND} - {cfg['label']} मुख्य समाचार ({date_txt})\n\n" + "\n".join(chapters) +
            "\n\nस्रोत: अनलाइनखबर, सेतोपाटी\n#नेपालीसमाचार #NepalNews #HamraiKhabar")
    failed = []
    if all(os.getenv(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")):
        try:
            youtube.upload(final, title, desc, PRIVACY, thumb, ["नेपाली समाचार", "Nepal news", "Hamrai Khabar"])
        except Exception as ex:
            print("YouTube FAILED:", ex); failed.append("youtube")
    else:
        print("YouTube secrets (YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN) chhainan - skip")
    if os.getenv("FB_PAGE_ID") and os.getenv("FB_PAGE_TOKEN"):
        try:
            facebook.upload(final, title, desc, thumb)
        except Exception as ex:
            print("Facebook FAILED:", ex); failed.append("facebook")
    else:
        print("YT secrets missing -> video saved in out/ only.")
        print("Facebook secrets chhainan - skip")
    return 1 if failed else 0


if __name__ == "__main__":
    main()
    sys.exit(main())
