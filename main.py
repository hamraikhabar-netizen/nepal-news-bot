import os, shutil
from datetime import datetime, timezone, timedelta
import news, ai, render, youtube

NPT = timezone(timedelta(hours=5, minutes=45))
TARGET, MINIMUM = 10, 4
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


def mmss(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def main():
    shutil.rmtree(WORK, ignore_errors=True); os.makedirs(WORK); os.makedirs(OUT, exist_ok=True)
    now = datetime.now(NPT)
    edition = "बिहानको" if now.hour < 12 else "दिउँसोको" if now.hour < 17 else "साँझको"
    date_str = nepali_date(now)

    cands = news.fetch_candidates()
    if len(cands) < MINIMUM:
        print("Not enough fresh news with photos; skipping."); return
    ranked = ai.pick(cands)

    stories = []
    for s in ranked:
        if len(stories) >= TARGET:
            break
        p = f"{WORK}/photo_{len(stories)}.jpg"
        if news.download_photo(s["image"], p):
            s["photo"] = p
            stories.append(s)
        else:
            print("photo failed, skipped:", s["title"])
    if len(stories) < MINIMUM:
        print("Too few stories with usable photos; skipping."); return
    total = len(stories)

    # images
    render.make_transparent(f"{WORK}/clear.png")
    render.make_intro(f"{WORK}/intro.png", edition, date_str, total)
    render.make_outro(f"{WORK}/outro.png", date_str)
    for i, s in enumerate(stories, 1):
        render.make_slide(s["photo"], s, i, total, edition, date_str, f"{WORK}/bg_{i}.png", f"{WORK}/ov_{i}.png")
    render.make_thumb(stories[0]["photo"], stories[0]["headline"], edition, date_str, total, f"{OUT}/thumb.jpg")

    # narration
    texts = [f"नमस्कार! यहाँ {date_str}, {edition} मुख्य {render.nd(total)} समाचार प्रस्तुत छन्।"] + \
            [s["narration"] for s in stories] + \
            ["हेर्नुभएकोमा धन्यवाद। थप समाचारका लागि च्यानल सब्स्क्राइब गर्नुहोस्। समाचार स्रोत: अनलाइनखबर र सेतोपाटी।"]
    wavs = []
    for i, t in enumerate(texts):
        p = f"{WORK}/narr_{i}.wav"
        ai.tts(t, p)
        wavs.append(p)

    # timeline
    n = len(texts)
    bgs = [f"{WORK}/intro.png"] + [f"{WORK}/bg_{i}.png" for i in range(1, total + 1)] + [f"{WORK}/outro.png"]
    ovs = [f"{WORK}/clear.png"] + [f"{WORK}/ov_{i}.png" for i in range(1, total + 1)] + [f"{WORK}/clear.png"]
    lead = [0.8] + [render.T + 0.15] * (n - 1)
    tail = [0.6] * (n - 1) + [3.5]
    durs = [lead[i] + render.wav_dur(wavs[i]) + tail[i] for i in range(n)]
    starts = [0.0]
    for i in range(1, n):
        starts.append(starts[-1] + durs[i - 1] - render.T)
    total_len = starts[-1] + durs[-1]
    narr_starts = [starts[i] + lead[i] for i in range(n)]

    clips = []
    for i in range(n):
        c = f"{WORK}/clip_{i}.mp4"
        render.render_clip(bgs[i], ovs[i], durs[i], c, lead[i])
        clips.append(c)
    render.build_audio(wavs, narr_starts, starts, total_len, f"{WORK}/mix.wav")
    video = f"{OUT}/news.mp4"
    render.build_video(clips, starts, total_len, f"{WORK}/mix.wav", video)

    # description (with credits)
    lines = [f"{edition} मुख्य {render.nd(total)} समाचार | {date_str}", ""]
    for i, s in enumerate(stories):
        lines += [f"{mmss(starts[i + 1])} {s['headline']}", f"   स्रोत: {s['source']} — {s['link']}"]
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
    else:
        print("YT secrets missing -> video saved in out/ only.")


if __name__ == "__main__":
    main()
