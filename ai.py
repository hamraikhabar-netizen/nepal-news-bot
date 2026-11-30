"""Gemini: nepali script lekhne + TTS (speed 1.4x)"""
import os, json, base64, time, re, subprocess, requests

API = "https://generativelanguage.googleapis.com/v1beta/models"
TEXT_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"
TTS_MODEL = os.getenv("GEMINI_TTS_MODEL") or "gemini-3.8-flash-tts"
VOICE = os.getenv("TTS_VOICE") or "Charon"
SPEED = float(os.getenv("SPEECH_SPEED") or "1.4")


def _post(model, payload, tries=5):
    key = os.environ["GEMINI_API_KEY"]
    for t in range(tries):
        try:
            r = requests.post(f"{API}/{model}:generateContent", params={"key": key},
                              json=payload, timeout=180)
            if r.status_code == 200:
                return r.json()
            print("Gemini", model, r.status_code, r.text[:200])
        except requests.RequestException as ex:
            print("Gemini error", ex)
        time.sleep(4 * (t + 1))
    return None


PROMPT = """तपाईं नेपाली टेलिभिजनको अनुभवी समाचार लेखक हुनुहुन्छ। तलको समाचारबाट दुई कुरा तयार पार्नुहोस्:
1. headline: भिडियोको तल्लो पट्टीमा देखिने छोटो शीर्षक (बढीमा ७ शब्द)।
2. narration: समाचार वाचकले पढ्ने ठ्याक्कै दुई वाक्य (३५ देखि ४५ शब्द)।

नियम:
- प्रस्ट, शुद्ध र औपचारिक नेपाली भाषा प्रयोग गर्नुहोस्। समाचार प्रस्तुतिको शैली हुनुपर्छ।
- अङ्ग्रेजी शब्द नराख्नुहोस्; अङ्कहरू देवनागरीमा लेख्नुहोस्।
- समाचारमा नभएको कुरा नथप्नुहोस्; अनुमान नगर्नुहोस्।
- "नमस्कार", "यो समाचार" जस्ता शब्द, इमोजी वा विशेष चिह्न नराख्नुहोस्।
- उत्तर JSON मात्र: {"headline": "...", "narration": "..."}

शीर्षक: %s
समाचार: %s
"""


def write_script(story):
    p = PROMPT % (story["title"], story["text"][:1500])
    data = _post(TEXT_MODEL, {"contents": [{"parts": [{"text": p}]}],
                              "generationConfig": {"responseMimeType": "application/json",
                                                   "temperature": 0.4}})
    try:
        txt = data["candidates"][0]["content"]["parts"][0]["text"]
        txt = re.sub(r"^```(?:json)?|```$", "", txt.strip()).strip()
        obj = json.loads(txt)
        if isinstance(obj, list):
            obj = obj[0]
        h, n = obj["headline"].strip(), obj["narration"].strip()
        if h and n:
            return h, n
    except Exception as ex:
        print("script error:", ex)
    return story["title"], story["title"] + "।"


def tts(text, out_wav):
    """Gemini TTS -> atempo 1.4 -> wav. Duration (sec) return garcha."""
    style = ("Read aloud like a professional Nepali TV news presenter: formal, clear, steady "
             "and authoritative, in standard pure Nepali with correct pronunciation:\n\n")
    payload = {"contents": [{"parts": [{"text": style + text}]}],
               "generationConfig": {"responseModalities": ["AUDIO"],
                                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
    pcm = None
    for _ in range(4):
        data = _post(TTS_MODEL, payload)
        try:
            pcm = base64.b64decode(data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
            break
        except Exception:
            time.sleep(5)
    if not pcm:
        raise RuntimeError("TTS failed: " + text[:40])
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                    "-i", "pipe:0", "-af", f"atempo={SPEED},loudnorm=I=-16:TP=-1.5:LRA=11",
                    "-ar", "44100", out_wav], input=pcm, check=True)
    return duration(out_wav)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())
