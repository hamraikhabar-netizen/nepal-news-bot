import os, json, time, wave, base64, re
import requests
from google import genai
from google.genai import types


def _models(env, defaults):
    out = []
    for m in [os.getenv(env)] + defaults:
        if m and m not in out:
            out.append(m)
    return out


TEXT_MODELS = _models("GEMINI_TEXT_MODEL", ["gemini-3.8-flash", "gemini-3.5-flash-lite"])
TTS_MODELS = _models("GEMINI_TTS_MODEL", ["gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"])
VOICE = os.getenv("GEMINI_VOICE", "Charon")
STYLE = ("Speak in clear, natural Nepali (ne-NP) with the pronunciation and intonation of a native Nepali news anchor "
         "from Kathmandu. This is Nepali, NOT Hindi. Read like a calm, professional news anchor, medium pace, neutral tone")
_client = None
_good_tts = None


def client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


PROMPT = """You are the editor of a Nepali TV news bulletin. From the numbered Nepali news items below choose the {n} most
important and newsworthy ones, balanced between both sources, most important first. Never pick two items about the same event.
Try to include (if available): at least 4 national politics/government items, 3 accident/disaster/crime items,
4 international items and 3 sports items.
For each chosen item return JSON object:
 "id": the item id,
 "category": exactly one of "politics" (Nepal national politics, government, parliament, parties, economy, other national news),
             "accident" (accidents, disasters, deaths, fires, crime), "international" (news about other countries / world),
             "sports",
 "headline": Nepali, ONE short clear line, maximum 48 characters, no quotes,
 "narration": pure natural spoken Nepali (no Hindi words or Hindi grammar), 2 short sentences (maximum 35 words) for a news anchor, using ONLY facts from the item.
Return ONLY a JSON array.

ITEMS:
"""

KEYWORDS = {
    "accident": ["दुर्घटना", "मृत्यु", "मृत्यू", "बाढी", "पहिरो", "आगलागी", "शव", "हत्या", "घाइते", "भूकम्प"],
    "sports": ["क्रिकेट", "फुटबल", "खेल", "म्याच", "लिग", "कप", "खेलाडी", "टी-२०", "एसियन"],
    "international": ["अमेरिका", "चीन", "भारत", "रुस", "युक्रेन", "गाजा", "इजरायल", "बंगलादेश", "ट्रम्प", "पाकिस्तान", "इरान", "युरोप"],
}


def guess_category(text):
    for cat in ("accident", "sports", "international"):
        if any(k in text for k in KEYWORDS[cat]):
            return cat
    return "politics"


def _short(t, n=48):
    if len(t) <= n:
        return t
    return t[:n].rsplit(" ", 1)[0]


def _ask_json(prompt):
    for model in TEXT_MODELS:
        for a in range(3):
            try:
                r = client().models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json", temperature=0.3),
                )
                txt = re.sub(r"^```(?:json)?|```$", "", r.text.strip()).strip()
                print("text model ok:", model)
                return json.loads(txt)
            except Exception as ex:
                print(f"text {model} try {a + 1}:", str(ex)[:200])
                if "400" in str(ex) or "404" in str(ex):
                    break
                time.sleep(10 * (a + 1))
    return None


def pick(cands, n=22):
    items = [dict(id=i, source=c["source"], title=c["title"], text=c["summary"])
             for i, c in enumerate(cands)]
    out, seen = [], set()
    data = _ask_json(PROMPT.format(n=n) + json.dumps(items, ensure_ascii=False))
    for d in data or []:
        try:
            i = int(d["id"])
            if i in seen or i >= len(cands):
                continue
            seen.add(i)
            s = dict(cands[i])
            s["headline"] = d["headline"].strip()
            s["narration"] = d["narration"].strip()
            cat = str(d.get("category", "")).strip().lower()
            s["category"] = cat if cat in ("politics", "accident", "international", "sports") \
                else guess_category(s["title"] + " " + s["summary"])
            out.append(s)
        except Exception:
            continue
    if len(out) < 10:
        print("using fallback headlines")
        for c in cands:
            if len(out) >= n:
                break
            if c["link"] in [o["link"] for o in out]:
                continue
            s = dict(c)
            s["headline"] = _short(c["title"])
            s["narration"] = c["title"] + "।"
            s["category"] = guess_category(c["title"] + " " + c["summary"])
            out.append(s)
    return out


def _tts_call(model, text):
    key = os.environ["GEMINI_API_KEY"]
    last = None
    for use_lang in (True, False):
        speech = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}
        if use_lang:
            speech["languageCode"] = "ne-NP"
        body = {
            "contents": [{"parts": [{"text": f"{STYLE}:\n{text}"}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech},
        }
        for ver in ("v1beta", "v1alpha"):
            r = requests.post(
                f"https://generativelanguage.googleapis.com/{ver}/models/{model}:generateContent",
                headers={"x-goog-api-key": key}, json=body, timeout=120)
            if r.status_code == 200:
                d = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
                return base64.b64decode(d)
            last = f"{r.status_code} {r.text[:1500]}"
            if r.status_code == 429:
                raise RuntimeError(last)  # do not burn more quota
    raise RuntimeError(last)


def _retry_delay(msg):
    m = re.search(r"retry in ([0-9.]+)s", msg) or re.search(r'"retryDelay":\s*"([0-9.]+)s"', msg)
    return float(m.group(1)) if m else 30.0


def tts_gemini(text, path):
    global _good_tts
    models = ([_good_tts] + [m for m in TTS_MODELS if m != _good_tts]) if _good_tts else list(TTS_MODELS)
    last = None
    for model in models:
        for a in range(4):
            try:
                pcm = _tts_call(model, text)
                with wave.open(path, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(24000)
                    w.writeframes(pcm)
                if _good_tts != model:
                    print("TTS model ok:", model)
                _good_tts = model
                time.sleep(float(os.getenv("TTS_GAP", "8")))
                return
            except Exception as ex:
                last = ex
                msg = str(ex)
                print(f"TTS {model} try {a + 1}:", msg[:600])
                if "PerDay" in msg or "per day" in msg.lower():
                    break  # daily quota -> next model
                if "429" in msg:
                    wait = min(_retry_delay(msg) + 3, 75)
                    print(f"quota wait {wait:.0f}s")
                    time.sleep(wait)
                    continue
                if "400" in msg or "404" in msg:
                    break
                time.sleep(8 * (a + 1))
    raise RuntimeError(f"TTS failed: {last}")


def _tts_edge_all(texts, paths):
    import asyncio, subprocess
    import edge_tts
    voice = os.getenv("EDGE_VOICE", "ne-NP-SagarNeural")

    async def one(t, p):
        mp3 = p + ".mp3"
        await edge_tts.Communicate(t, voice).save(mp3)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3, "-ar", "24000", "-ac", "1", p], check=True)

    for t, p in zip(texts, paths):
        asyncio.run(one(t, p))


def tts_all(texts, paths):
    """All narration with ONE voice: Gemini first, edge-tts (free Nepali voice) if Gemini fails."""
    if os.getenv("TTS_ENGINE", "").lower() != "edge":
        try:
            for t, p in zip(texts, paths):
                tts_gemini(t, p)
            return "gemini"
        except Exception as ex:
            print("Gemini TTS failed -> using edge-tts:", str(ex)[:300])
    _tts_edge_all(texts, paths)
    return "edge"
