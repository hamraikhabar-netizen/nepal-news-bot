import os, json, time, wave, base64, re
from google import genai
from google.genai import types

TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash")
TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
VOICE = os.getenv("GEMINI_VOICE", "Charon")
STYLE = "Read like a calm, professional news anchor, medium pace, neutral tone"
_client = None


def client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


PROMPT = """You are the editor of a Nepali TV news bulletin. From the numbered Nepali news items below choose the {n} most
important and newsworthy ones (politics, economy, disasters, major events before trivial stories), balanced between both
sources, most important first. Never pick two items about the same event.
For each chosen item return JSON object:
 "id": the item id,
 "headline": Nepali, ONE short clear line, maximum 48 characters, no quotes,
 "narration": Nepali, 1-2 short sentences (maximum 30 words) for a news anchor, using ONLY facts from the item.
Return ONLY a JSON array.

ITEMS:
"""


def _short(t, n=48):
    if len(t) <= n:
        return t
    return t[:n].rsplit(" ", 1)[0]


def pick(cands, n=16):
    items = [dict(id=i, source=c["source"], title=c["title"], text=c["summary"]) for i, c in enumerate(cands)]
    out, seen = [], set()
    try:
        r = client().models.generate_content(
            model=TEXT_MODEL, contents=PROMPT.format(n=n) + json.dumps(items, ensure_ascii=False),
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3))
        data = json.loads(re.sub(r"^```(?:json)?|```$", "", r.text.strip()).strip())
        for d in data:
            i = int(d["id"])
            if i in seen or i >= len(cands):
                continue
            seen.add(i)
            s = dict(cands[i])
            s["headline"] = d["headline"].strip()
            s["narration"] = d["narration"].strip()
            out.append(s)
    except Exception as ex:
        print("Gemini text failed, fallback:", ex)
    if len(out) < 10:  # fallback: interleave sources
        for c in cands:
            if len(out) >= n:
                break
            if c["link"] in [o["link"] for o in out]:
                continue
            s = dict(c)
            s["headline"] = _short(c["title"])
            s["narration"] = c["title"] + "।"
            out.append(s)
    return out


def tts(text, path):
    last = None
    for a in range(5):
        try:
            r = client().models.generate_content(
                model=TTS_MODEL, contents=f"{STYLE}:\n{text}",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)))))
            pcm = r.candidates[0].content.parts[0].inline_data.data
            if isinstance(pcm, str):
                pcm = base64.b64decode(pcm)
            with wave.open(path, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
            time.sleep(2)
            return
        except Exception as ex:
            last = ex
            print("TTS retry", a + 1, ex)
            time.sleep(8 * (a + 1))
    raise RuntimeError(f"TTS failed: {last}")
