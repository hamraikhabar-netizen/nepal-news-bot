
import os
import sys
import json
import requests

PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
TOKEN = os.environ.get("FB_PAGE_TOKEN", "").strip()
MODE = os.environ.get("MODE", "morning")

# main.py ले बनाएको भिडियो
VIDEO_CANDIDATES = [
    "daily_news.mp4",
    f"out/final_{MODE}.mp4",
    "out/final_morning.mp4",
    "out/final_afternoon.mp4",
]

VIDEO = next(
    (path for path in VIDEO_CANDIDATES if os.path.isfile(path)),
    None
)

if not PAGE_ID or not TOKEN:
    print("Facebook PAGE_ID वा PAGE_TOKEN उपलब्ध छैन।")
    sys.exit(1)

if not VIDEO:
    print("भिडियो भेटिएन। जाँच गरिएका फाइलहरू:")
    for path in VIDEO_CANDIDATES:
        print(" -", path)
    sys.exit(1)

# Metadata पढ्ने
META_CANDIDATES = [
    "out/meta.json",
    "meta.json",
]

meta = {}

for path in META_CANDIDATES:
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            break
        except Exception as e:
            print("Metadata पढ्न समस्या:", e)

title = (
    meta.get("fb_title")
    or meta.get("title")
    or "आजका प्रमुख समाचार | हाम्रै खबर"
)

if meta.get("fb_text"):
    description = meta["fb_text"]
else:
    description = (
        f"{title}\n\n"
        "सधैँ समाचार, सत्य समाचार।\n"
        "हाम्रो चितवन राम्रो चितवन\n\n"
        "#HamroChitwan #NepalNews #NepaliNews #HamraiKhabar"
    )

file_size = os.path.getsize(VIDEO)

print("भिडियो:", VIDEO)
print("आकार:", round(file_size / 1024 / 1024, 2), "MB")
print("शीर्षक:", title)
print("Facebook मा Upload सुरु हुँदैछ...")

url = f"https://graph-video.facebook.com/v21.0/{PAGE_ID}/videos"

try:
    with open(VIDEO, "rb") as video_file:
        response = requests.post(
            url,
            data={
                "access_token": TOKEN,
                "title": title[:250],
                "description": description[:5000],
            },
            files={
                "source": (
                    os.path.basename(VIDEO),
                    video_file,
                    "video/mp4",
                )
            },
            timeout=(60, 1800),
        )

    print("Facebook Response:", response.status_code)
    print(response.text)

    if not response.ok:
        sys.exit(1)

    result = response.json()

    video_id = result.get("id")

    if not video_id:
        print("Facebook ले Video ID दिएन।")
        sys.exit(1)

    print("--------------------------------")
    print("Facebook Video Upload सफल!")
    print("Video ID:", video_id)
    print("--------------------------------")

except requests.exceptions.Timeout:
    print("Facebook Upload Timeout भयो।")
    sys.exit(1)

except requests.exceptions.RequestException as e:
    print("Facebook Upload Error:", e)
    sys.exit(1)
