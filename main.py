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
        print("Facebook secrets chhainan - skip")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
