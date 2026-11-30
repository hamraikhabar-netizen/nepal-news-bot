import os, glob, wave, subprocess
from functools import lru_cache
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

W, H, FPS, T = 1920, 1080, 25, 0.6
NAVY, RED, WHITE, GOLD = (8, 22, 60), (206, 17, 38), (255, 255, 255), (255, 200, 0)
LOGO = "assets/logo.png"
MUSIC = "assets/bg.mp3"


# ---------- helpers ----------
def _font_path():
    c = ["assets/font.ttf"] + sorted(glob.glob("/usr/share/fonts/**/NotoSansDevanagari*Bold*.ttf", recursive=True)) \
        + sorted(glob.glob("/usr/share/fonts/**/NotoSansDevanagari*.ttf", recursive=True))
    for p in c:
        if os.path.exists(p):
            return p
    raise RuntimeError("Devanagari font not found (install fonts-noto-core or put assets/font.ttf)")


@lru_cache(None)
def font(size):
    try:
        return ImageFont.truetype(_font_path(), size, layout_engine=ImageFont.Layout.RAQM)
    except Exception:
        return ImageFont.truetype(_font_path(), size)


def nd(x):
    return str(x).translate(str.maketrans("0123456789", "०१२३४५६७८९"))


def fit_line(d, text, max_w, size, min_size=30):
    while size > min_size and d.textlength(text, font=font(size)) > max_w:
        size -= 2
    f = font(size)
    while d.textlength(text, font=f) > max_w and len(text) > 5:
        text = text[:-2].rstrip() + "…"
    return text, f


def cover(im, w, h):
    s = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def crop_watermark(im):
    """Cut the edges where news sites put their logo/watermark (mostly bottom corners)."""
    w, h = im.size
    return im.crop((int(w * .02), int(h * .02), int(w * .98), int(h * .90)))


def gradient(w, h, start=.45, strength=210, left=False):
    ys = np.linspace(0, 1, h)[:, None] if not left else np.linspace(0, 1, w)[None, :]
    a = np.clip((ys - start) / (1 - start), 0, 1) if not left else np.clip(1 - ys / (1 - start), 0, 1)
    a = np.broadcast_to(a, (h, w)) * strength
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., 3] = a.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def paste_logo(canvas, height, pos):
    if not os.path.exists(LOGO):
        return
    lg = Image.open(LOGO).convert("RGBA")
    lg = lg.resize((int(lg.width * height / lg.height), height), Image.LANCZOS)
    canvas.alpha_composite(lg, (pos[0] if pos[0] >= 0 else canvas.width + pos[0] - lg.width, pos[1]))


def vgrad_bg():
    y = np.linspace(0, 1, H)[:, None, None]
    top, bot = np.array([14, 40, 110]), np.array([4, 10, 35])
    arr = (top * (1 - y) + bot * y) * np.ones((1, W, 1))
    return Image.fromarray(arr.astype(np.uint8), "RGB").convert("RGBA")


def center(d, text, y, size, fill, maxw=W - 160):
    t, f = fit_line(d, text, maxw, size)
    d.text((W / 2, y), t, font=f, fill=fill, anchor="mm")


# ---------- images ----------
def make_slide(photo, s, idx, total, edition, date_str, out_bg, out_ov):
    im = crop_watermark(Image.open(photo).convert("RGB"))
    if im.width / im.height >= 1.5:
        bg = cover(im, W, H)
    else:  # portrait / square -> blurred backdrop + fitted photo
        blur = ImageEnhance.Brightness(cover(im, W, H).filter(ImageFilter.GaussianBlur(40))).enhance(.5)
        sc = H / im.height
        fit = im.resize((int(im.width * sc), H), Image.LANCZOS)
        blur.paste(fit, ((W - fit.width) // 2, 0))
        bg = blur
    bg = bg.convert("RGBA")
    bg.alpha_composite(gradient(W, H))
    bg.convert("RGB").save(out_bg, quality=95)

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rectangle((0, 830, W, 990), fill=NAVY + (238,))
    d.rectangle((0, 830, 28, 990), fill=RED)
    d.rectangle((60, 770, 340, 830), fill=RED)
    d.text((200, 800), "ताजा खबर", font=font(36), fill=WHITE, anchor="mm")
    d.rectangle((W - 60 - 190, 770, W - 60, 830), fill=GOLD)
    d.text((W - 60 - 95, 800), f"{nd(idx)} / {nd(total)}", font=font(36), fill=NAVY, anchor="mm")
    t, f = fit_line(d, s["headline"], W - 150, 64)
    d.text((75, 912), t, font=f, fill=WHITE, anchor="lm")
    d.rectangle((0, 990, W, H), fill=(120, 8, 22, 250))
    d.text((70, 1035), f"स्रोत: {s['source']}  •  फोटो: {s['source']}", font=font(32), fill=WHITE, anchor="lm")
    d.text((W - 70, 1035), f"{edition} समाचार  •  {date_str}", font=font(32), fill=GOLD, anchor="rm")
    paste_logo(ov, 120, (-40, 30))
    ov.save(out_ov)


def make_transparent(path):
    Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(path)


def make_intro(out, edition, date_str, total):
    bg = vgrad_bg()
    paste_logo(bg, 300, ((W - 300) // 2, 90))  # approx centred for square logos
    d = ImageDraw.Draw(bg)
    d.rectangle((0, 520, W, 650), fill=RED)
    center(d, f"आजका मुख्य {nd(total)} समाचार", 585, 110, WHITE)
    center(d, f"{edition} समाचार", 760, 72, GOLD)
    center(d, date_str, 860, 54, WHITE)
    bg.convert("RGB").save(out, quality=95)


def make_outro(out, date_str):
    bg = vgrad_bg()
    paste_logo(bg, 170, ((W - 170) // 2, 60))
    d = ImageDraw.Draw(bg)
    center(d, "धन्यवाद!", 380, 150, GOLD)
    d.rectangle((0, 470, W, 570), fill=RED)
    center(d, "थप समाचारका लागि च्यानल सब्स्क्राइब गर्नुहोस्", 520, 62, WHITE)
    center(d, "समाचार स्रोत: अनलाइनखबर (onlinekhabar.com) • सेतोपाटी (setopati.com)", 700, 44, (210, 215, 230))
    center(d, "तस्बिर: सम्बन्धित समाचार स्रोतहरू", 770, 44, (210, 215, 230))
    center(d, "समाचार छनोट, आवाज र भिडियो स्वचालित प्रविधिबाट तयार गरिएको", 840, 40, (170, 180, 200))
    bg.convert("RGB").save(out, quality=95)


def make_thumb(photo, headline, edition, date_str, total, out):
    TW, TH = 1280, 720
    im = cover(crop_watermark(Image.open(photo).convert("RGB")), TW, TH).convert("RGBA")
    im = ImageEnhance.Contrast(im).enhance(1.1)
    im.alpha_composite(gradient(TW, TH, start=.35, strength=235, left=True))
    im.alpha_composite(gradient(TW, TH, start=.55, strength=170))
    d = ImageDraw.Draw(im)
    d.rectangle((40, 40, 700, 125), fill=RED)
    d.text((370, 83), f"आजका {nd(total)} मुख्य समाचार", font=font(56), fill=WHITE, anchor="mm")
    # wrap headline (max 3 lines)
    words, lines, cur = headline.split(), [], ""
    f = font(96)
    for w_ in words:
        t = (cur + " " + w_).strip()
        if d.textlength(t, font=f) > 780 and cur:
            lines.append(cur); cur = w_
        else:
            cur = t
    lines.append(cur)
    lines = lines[:3]
    y = 330
    for ln in lines:
        d.text((50, y), ln, font=f, fill=WHITE, anchor="lm", stroke_width=5, stroke_fill=(0, 0, 0))
        y += 120
    d.rectangle((50, 655, 470, 663), fill=GOLD)
    d.text((50, 690), f"{edition} समाचार • {date_str}", font=font(38), fill=GOLD, anchor="lm")
    paste_logo(im, 120, (-40, 40))
    im.convert("RGB").save(out, quality=90)


# ---------- video / audio ----------
def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:])
        raise RuntimeError("ffmpeg failed")


def wav_dur(p):
    with wave.open(p) as w:
        return w.getnframes() / w.getframerate()


def render_clip(bg, ov, dur, out, lead):
    frames = int(dur * FPS) + 2
    a = lead - 0.45
    xexpr = f"if(lt(t,{a}),-w,if(lt(t,{a}+0.5),-w*pow(1-(t-{a})/0.5,2),0))"
    fc = (f"[0:v]scale=2880:1620,zoompan=z='min(1.0+0.00045*on,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
          f":d={frames}:s={W}x{H}:fps={FPS}[bg];[bg][1:v]overlay=x='{xexpr}':y=0:shortest=1,format=yuv420p[v]")
    run(["ffmpeg", "-y", "-i", bg, "-loop", "1", "-framerate", str(FPS), "-i", ov, "-filter_complex", fc,
         "-map", "[v]", "-t", f"{dur:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-an", out])


def _pcm44(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ar", "44100", "-ac", "2", "-f", "s16le", "-"],
                       capture_output=True)
    return np.frombuffer(r.stdout, np.int16).reshape(-1, 2).astype(np.float32) / 32768


def _whoosh(sr=44100):
    d = .7
    t = np.linspace(0, 1, int(sr * d))
    n = np.convolve(np.random.randn(len(t)), np.ones(14) / 14, "same")
    w = n * np.sin(np.pi * t) ** 2 * 0.9
    return np.stack([w, w], 1).astype(np.float32)


def build_audio(narr, narr_starts, clip_starts, total, out_wav):
    sr = 44100
    n = int(total * sr) + sr
    mix = np.zeros((n, 2), np.float32)
    for f, s in zip(narr, narr_starts):
        a = _pcm44(f)
        i = int(s * sr)
        mix[i:i + len(a)] += a[:n - i] * 1.15
    wh = _whoosh()
    for s in clip_starts[1:]:
        i = max(0, int((s - 0.05) * sr))
        mix[i:i + len(wh)] += wh[:n - i] * 0.35
    if os.path.exists(MUSIC):
        m = _pcm44(MUSIC)
        m = np.tile(m, (n // len(m) + 1, 1))[:n]
        t = np.arange(n) / sr
        g = np.interp(t, [0, 2.5, 4.5, total - 8, total - 4, total], [.28, .28, .09, .09, .25, 0.0])
        mix += m * g[:, None].astype(np.float32)
    peak = np.abs(mix).max()
    if peak > .97:
        mix /= peak / .97
    pcm = (mix[:int(total * sr)] * 32767).astype(np.int16)
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())


def build_video(clips, clip_starts, total, audio, out):
    n = len(clips)
    inputs = []
    for c in clips:
        inputs += ["-i", c]
    inputs += ["-i", audio]
    trans = ["slideleft", "wipeleft"]
    parts, cur = [], "[0:v]"
    for k in range(1, n):
        tr = "fadeblack" if k in (1, n - 1) else trans[k % 2]
        parts.append(f"{cur}[{k}:v]xfade=transition={tr}:duration={T}:offset={clip_starts[k]:.3f}[v{k}]")
        cur = f"[v{k}]"
    parts.append(f"{cur}fade=t=out:st={total - 1.2:.2f}:d=1.2,format=yuv420p[vout]")
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", f"{n}:a",
         "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac",
         "-b:a", "192k", "-movflags", "+faststart", out])
