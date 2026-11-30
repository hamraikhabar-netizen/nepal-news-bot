"""YouTube upload (resumable) - plain requests, refresh token bata"""
import os, requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UP_URL = "https://www.googleapis.com/upload/youtube/v3/videos"


def _access_token():
    r = requests.post(TOKEN_URL, data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"YouTube token error {r.status_code}: {r.text[:300]}")
    return r.json()["access_token"]


def upload(path, title, description, privacy="private", thumb=None, tags=None):
    token = _access_token()
    size = os.path.getsize(path)
    meta = {"snippet": {"title": title[:100], "description": description[:4900],
                        "tags": tags or [], "categoryId": "25",
                        "defaultLanguage": "ne", "defaultAudioLanguage": "ne"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}
    init = requests.post(UP_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                         headers=h, json=meta, timeout=60)
    if init.status_code != 200:
        raise RuntimeError(f"YouTube init error {init.status_code}: {init.text[:300]}")
    with open(path, "rb") as fh:
        r = requests.put(init.headers["Location"], data=fh,
                         headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
                         timeout=3600)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"YouTube upload error {r.status_code}: {r.text[:300]}")
    vid = r.json()["id"]
    print("YouTube uploaded:", f"https://youtu.be/{vid}", f"({privacy})")
    if thumb:
        try:
            with open(thumb, "rb") as fh:
                t = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                                  params={"videoId": vid, "uploadType": "media"},
                                  headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                                  data=fh, timeout=120)
            print("thumbnail:", t.status_code)
        except Exception as ex:
            print("thumbnail skip:", ex)
    return vid
