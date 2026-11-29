#!/usr/bin/env python3
from pathlib import Path
import re, shutil

P = Path("main.py")
if not P.exists():
    raise SystemExit("main.py भेटिएन। Repository root बाट चलाउनुहोस्।")
s = P.read_text(encoding="utf-8")
original = s

def replace(old, new, label):
    global s
    if old not in s:
        raise SystemExit(f"Patch target भेटिएन: {label}. कुनै परिवर्तन गरिएको छैन।")
    s = s.replace(old, new, 1)

replace(
'''    pngs = sorted(f for f in os.listdir(".") if f.lower().endswith(".png"))
    print("repo मा भेटिएका png:", pngs)
    for f in pngs:''',
'''    pngs = sorted(f for f in os.listdir(".") if f.lower().endswith(".png"))
    print("repo मा भेटिएका png:", pngs)
    exact = next((f for f in pngs if f.lower() == "logo.png"), None)
    if exact:
        return exact
    for f in pngs:''', "Logo.png")

replace(
'''    music = [f for f, (d, _) in info.items() if f != trans and d > 10]
    print("आवाज फाइलहरू:", {f: f"{info[f][0]:.0f}s" for f in files}, "| transition:", trans, "| music:", music)
    return trans, music, info''',
'''    music = [f for f, (d, _) in info.items() if f != trans and d > 10]
    exact_music = next((f for f in files if f.lower() == "news background.mp3"), None)
    if exact_music:
        music = [exact_music] + [f for f in music if f != exact_music]
    print("आवाज फाइलहरू:", {f: f"{info[f][0]:.0f}s" for f in files}, "| transition:", trans, "| music:", music)
    return trans, music, info''', "News background.mp3")

replace(
'''        run([FFMPEG, "-y", "-i", raw, "-af",
             f"atempo={SPEED},loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=7", "-ar", "44100", "-ac", "2", out])''',
'''        run([FFMPEG, "-y", "-i", raw, "-af",
             f"silenceremove=start_periods=1:start_duration=0.03:start_threshold=-45dB,"
             f"atempo={SPEED},loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=7",
             "-ar", "44100", "-ac", "2", out])''', "voice start sync")

replace(
'''    while size >= 44:
        f = font(size)
        if tmp.textlength(headline, font=f) <= maxw:
            lines = [headline]
            break
        size -= 4
    if lines is None:
        size = 50
        f = font(size)
        lines = wrap(tmp, headline, f, maxw)[:2]''',
'''    while size >= 24:
        f = font(size)
        if tmp.textlength(headline, font=f) <= maxw:
            lines = [headline]
            break
        size -= 2
    if lines is None:
        size = 24
        f = font(size)
        lines = [headline]''', "one-line headline")

replace(
'''    "headline अत्यन्त छोटो (अधिकतम ३० अक्षर, ३-५ शब्द), समाचारको मुख्य कुरा पूरै बुझिने, "
    "अधुरो नटुङ्गिने (क्रिया वा नतिजासहित, जस्तै 'पोखरामा बस दुर्घटना, ३ को मृत्यु')। "
    "एउटै घटनाका दुई समाचार नछान; 'sensitive' प्रकारका समाचार (बलात्कार, बाल दुर्व्यवहार, आत्महत्या) नछान। "
    "'ref' मा सूचीको नम्बर (integer) राख; प्रत्येक items को ref फरक-फरक हुनुपर्छ। "''',
'''    "headline १ लाइनमा अट्ने गरी अधिकतम २४-२८ अक्षर र ३-५ शब्दमा लेख; छोटो तर अर्थ स्पष्ट होस्। "
    "Feature, मनोरञ्जन, जीवनशैली, विचार/Opinion, अन्तर्वार्ता, प्रोफाइल, विज्ञापन र Sponsored सामग्री नछान। "
    "category मा national_politics, accident, international, sports, other, weather मध्ये एउटा राख। "
    "नेपालको राजनीति/सरकार/संसदलाई national_politics, दुर्घटना/विपद्लाई accident, विदेशका घटनालाई international, "
    "खेललाई sports, मौसमलाई weather राख। मौसम सधैँ अन्तिममा आउनेछ। "
    "एउटै घटनाका दुई समाचार नछान; 'sensitive' प्रकारका समाचार (बलात्कार, बाल दुर्व्यवहार, आत्महत्या) नछान। "
    "'ref' मा सूचीको नम्बर (integer) राख; प्रत्येक items को ref फरक-फरक हुनुपर्छ। "''',
"editorial rules")

if '"type": "general"}]}. ' not in s:
    raise SystemExit("Patch target भेटिएन: category schema. कुनै परिवर्तन गरिएको छैन।")
s = s.replace('"type": "general"}]}. ', '"type": "general", "category": "national_politics"}]}. ', 1)

replace(
'''            "१५ ओटा समाचार महत्त्वको क्रममा छान (नेपालको समाचार प्राथमिकता)। "''',
'''            "२० ओटा समाचार छान; राष्ट्रिय राजनीति, दुर्घटना, अन्तर्राष्ट्रिय, खेलकुद, अन्य र मौसम समेट। "''',
"prompt count")

helper = r'''
def find_video_asset(filename):
    target = filename.lower()
    return next((f for f in os.listdir(".") if f.lower() == target), None)


def prepare_bookend(src, dst):
    # Intro/outro लाई 1080p/25fps मा रूपान्तरण र उपलब्ध मूल अडियो कायम
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", src], capture_output=True, text=True)
    info = p.stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    if not m:
        raise FFError("Intro/outro duration पढ्न सकिएन")
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    vf = ("scale=1920:1080:force_original_aspect_ratio=decrease,"
          "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25,format=yuv420p")
    if re.search(r"Audio:", info):
        cmd = [FFMPEG, "-y", "-i", src, "-vf", vf, "-af", "aresample=44100,apad",
               "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast",
               "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", dst]
    else:
        cmd = [FFMPEG, "-y", "-i", src, "-f", "lavfi", "-i",
               "anullsrc=channel_layout=stereo:sample_rate=44100",
               "-vf", vf, "-map", "0:v:0", "-map", "1:a:0", "-t", f"{dur:.3f}",
               "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
               "-b:a", "160k", "-ar", "44100", "-ac", "2", dst]
    run(cmd, timeout=600)
    return dst, dur


'''
replace(
'''# ---------------------------------------------------------------- YouTube
def upload(video, thumb, meta):''',
helper + '''# ---------------------------------------------------------------- YouTube
def upload(video, thumb, meta):''', "intro/outro helper")

replace(
'''    cand = data["items"]
    fix_headlines(cand)''',
'''    cand = data["items"]
    fix_headlines(cand)
    category_order = {"national_politics": 0, "accident": 1, "international": 2,
                      "sports": 3, "other": 4, "weather": 5}
    cand.sort(key=lambda x: category_order.get(x.get("category", "other"), 4))''',
"category order")

# Replace concat function.
start = s.find("def concat(")
end = s.find("\\n\\n# ---------------------------------------------------------------- YouTube", start)
if start < 0 or end < 0:
    raise SystemExit("concat() भेटिएन। कुनै परिवर्तन गरिएको छैन।")
concat_code = '''def concat(clips, final, music, gain_db, music_start=0.0, music_end=None):
    with open(f"{OUT}/list.txt", "w") as f:
        for c in clips:
            f.write(f"file '{c}'\\n")
    raw = f"{OUT}/_nomusic.mp4"
    run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", f"{OUT}/list.txt", "-c", "copy", raw])
    if music_end is None:
        music_end = 999999
    enable = f"between(t,{music_start:.3f},{music_end:.3f})"
    run([FFMPEG, "-y", "-i", raw, "-stream_loop", "-1", "-i", music, "-filter_complex",
         f"[1:a]volume=0:enable='not({enable})',volume={gain_db:.1f}dB[m];"
         f"[0:a][m]amix=inputs=2:duration=first:normalize=0,"
         f"loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=9[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", final])
'''
s = s[:start] + concat_code + s[end:]

replace(
'''    clips, credits, total, thumb_imgs = [], [], 0.0, []
    for i, it in enumerate(items, 1):''',
'''    clips, credits, total, thumb_imgs = [], [], 0.0, []
    intro_duration = 0.0
    intro_asset = find_video_asset("Intro video .mp4")
    outro_asset = find_video_asset("outro_thank_you.mp4")
    if intro_asset:
        intro_clip, intro_duration = prepare_bookend(intro_asset, f"{OUT}/intro_normalized.mp4")
        clips.append(os.path.basename(intro_clip))
        print(f"Intro जोडियो: {intro_asset} ({intro_duration:.1f}s)")
    else:
        print("Intro video .mp4 भेटिएन; Intro skip")
    for i, it in enumerate(items, 1):''', "insert intro")

replace(
'''    print(f"कुल अवधि: {total / 60:.1f} मिनेट")
    final = f"{OUT}/final_{MODE}.mp4"
    concat(clips, final, music, music_gain)''',
'''    if outro_asset:
        outro_clip, outro_duration = prepare_bookend(outro_asset, f"{OUT}/outro_normalized.mp4")
        clips.append(os.path.basename(outro_clip))
        print(f"Outro जोडियो: {outro_asset} ({outro_duration:.1f}s)")
    else:
        print("outro_thank_you.mp4 भेटिएन; Outro skip")
    print(f"कुल समाचार अवधि: {total / 60:.1f} मिनेट")
    final = f"{OUT}/final_{MODE}.mp4"
    concat(clips, final, music, music_gain, music_start=intro_duration,
           music_end=intro_duration + total)''', "insert outro")

if s == original:
    raise SystemExit("कुनै परिवर्तन भएन।")
backup = Path("main.py.bak")
if backup.exists():
    raise SystemExit("main.py.bak पहिल्यै छ; backup overwrite गरिँदैन।")
shutil.copy2(P, backup)
P.write_text(s, encoding="utf-8")
print("SUCCESS: main.py अपडेट भयो। Backup: main.py.bak")
print("अर्को चरण: python -m py_compile main.py")
