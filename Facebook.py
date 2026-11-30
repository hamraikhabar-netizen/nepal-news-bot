"""Facebook Page ma video upload (Graph API)"""
import os, requests


def upload(path, title, description, thumb=None):
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    data = {"access_token": token, "title": title[:250], "description": description[:5000],
            "published": "true"}
    files = {"source": open(path, "rb")}
    if thumb:
        files["thumb"] = open(thumb, "rb")
    try:
        r = requests.post(f"https://graph-video.facebook.com/v21.0/{page}/videos",
                          data=data, files=files, timeout=3600)
    finally:
        for f in files.values():
            f.close()
    if r.status_code != 200:
        raise RuntimeError(f"Facebook error {r.status_code}: {r.text[:300]}")
    print("Facebook uploaded, video id:", r.json().get("id"))
    return r.json().get("id")
