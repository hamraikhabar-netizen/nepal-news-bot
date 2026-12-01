import os, re, glob, wave, subprocess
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


_LATIN = re.compile(r"[A-Za-z0-9@#&%+/:._\-]+")


@lru_cache(None)
def lfont(size):
    c = ["/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] \
        + glob.glob("/usr/share/fonts/**/NotoSans-Bold.ttf", recursive=True)
    for p in c:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return font(size)


def runs(text):
    out, pos = [], 0
    for m in _LATIN.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out


def tw(d, text, size):
    return sum(d.textlength(t, font=lfont(size) if lat else font(size)) for t, lat in runs(text))


def draw_text(d, xy, text, size, fill, anchor="l", stroke=0, stroke_fill=None):
    """Draws Nepali + Latin text (Latin runs use a Latin font so they never show as boxes)."""
    x, y = xy
    w = tw(d, text, size)
    if anchor == "m":
        x -= w / 2
    elif anchor == "r":
        x -= w
    for t, lat in runs(text):
        f = lfont(size) if lat else font(size)
        d.text((x, y), t, font=f, fill=fill, anchor="lm", stroke_width=stroke, stroke_fill=stroke_fill)
        x += d.textlength(t, font=f)


def fit_size(d, text, max_w, size, min_size=30):
    while size > min_size and tw(d, text, size) > max_w:
        size -= 2
    while tw(d, text, size) > max_w and len(text) > 5:
        text = text[:-2].rstrip() + "…"
    return text, size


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


def paste_logo(canvas, height, pos, center=False):
    if not os.path.exists(LOGO):
        return
    lg = Image.open(LOGO).convert("RGBA")
    lg = lg.resize((int(lg.width * height / lg.height), height), Image.LANCZOS)
    x = (canvas.width - lg.width) // 2 if center else (pos[0] if pos[0] >= 0 else canvas.width + pos[0] - lg.width)
    canvas.alpha_composite(lg, (x, pos[1]))


def vgrad_bg():
    y = np.linspace(0, 1, H)[:, None, None]
    top, bot = np.array([14, 40, 110]), np.array([4, 10, 35])
    arr = (top * (1 - y) + bot * y) * np.ones((1, W, 1))
    return Image.fromarray(arr.astype(np.uint8), "RGB").convert("RGBA")


def center(d, text, y, size, fill, maxw=W - 160):
    t, sz = fit_size(d, text, maxw, size)
    draw_text(d, (W / 2, y), t, sz, fill, "m")


# ---------- images ----------
BAR = (294, 949, 1629, 1037)  # x0, y0, x1, y1  (same place as the reference video)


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
    bg.save(out_bg, quality=95)

    x0, y0, x1, y1 = BAR
    bw, bh = x1 - x0, y1 - y0
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = np.broadcast_to(np.linspace(0, 1, bw)[None, :], (bh, bw))
    arr = np.zeros((bh, bw, 4), np.uint8)
    arr[..., 0] = 150 + 90 * g
    arr[..., 1] = 4 + 14 * g
    arr[..., 2] = 10 + 16 * g
    arr[..., 3] = 255
    ov.alpha_composite(Image.fromarray(arr, "RGBA"), (x0, y0))
    d = ImageDraw.Draw(ov)
    d.polygon([(x0, y0), (x0 + 231, y0), (x0 + 176, y1), (x0, y1)], fill=(242, 242, 242, 255))
    for i, col in enumerate([(222, 22, 32), (243, 128, 20), (250, 200, 20)]):
        cx = x0 + 36 + i * 44
        d.polygon([(cx, y0 + 22), (cx + 20, y0 + 22), (cx + 44, y0 + bh // 2), (cx + 20, y1 - 22),
                   (cx, y1 - 22), (cx + 24, y0 + bh // 2)], fill=col + (255,))
    t, sz = fit_size(d, s["headline"], (x1 - 30) - (x0 + 250), 50, 34)
    draw_text(d, ((x0 + 250 + x1 - 20) / 2, (y0 + y1) / 2 + 2), t, sz, WHITE, "m")
    paste_logo(ov, 100, (-40, 30))
    ov.save(out_ov)


def make_transparent(path):
    Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(path)


def make_intro(out, edition, date_str, total):
    bg = vgrad_bg()
    paste_logo(bg, 300, (0, 90), center=True)
    d = ImageDraw.Draw(bg)
    d.rectangle((0, 520, W, 650), fill=RED)
    center(d, f"आजका मुख्य {nd(total)} समाचार", 585, 110, WHITE)
    center(d, f"{edition} समाचार", 760, 72, GOLD)
    center(d, date_str, 860, 54, WHITE)
    bg.convert("RGB").save(out, quality=95)


def make_outro(out, date_str):
    bg = vgrad_bg()
    paste_logo(bg, 170, (0, 60), center=True)
    d = ImageDraw.Draw(bg)
    center(d, "धन्यवाद!", 380, 150, GOLD)
    d.rectangle((0, 470, W, 570), fill=RED)
    center(d, "थप समाचारका लागि च्यानल सब्स्क्राइब गर्नुहोस्", 520, 62, WHITE)
    center(d, "समाचार स्रोत: अनलाइनखबर • सेतोपाटी", 700, 46, (210, 215, 230))
    center(d, "तस्बिर: सम्बन्धित समाचार स्रोतहरू", 770, 46, (210, 215, 230))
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
    draw_text(d, (370, 83), f"आजका {nd(total)} मुख्य समाचार", 56, WHITE, "m")
    # wrap headline (max 3 lines)
    words, lines, cur = headline.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if tw(d, t, 96) > 780 and cur:
            lines.append(cur); cur = w_
        else:
            cur = t
    lines.append(cur)
    lines = lines[:3]
    y = 330
    for ln in lines:
        draw_text(d, (50, y), ln, 96, WHITE, "l", stroke=5, stroke_fill=(0, 0, 0))
        y += 120
    d.rectangle((50, 655, 470, 663), fill=GOLD)
    draw_text(d, (50, 690), f"{edition} समाचार • {date_str}", 38, GOLD, "l")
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


def build_video(clips, clip_starts, total, audio, out, fade_at=()):
    n = len(clips)
    inputs = []
    for c in clips:
        inputs += ["-i", c]
    inputs += ["-i", audio]
    trans = ["slideleft", "wipeleft"]
    parts, cur = [], "[0:v]"
    for k in range(1, n):
        tr = "fadeblack" if k in fade_at else trans[k % 2]
        parts.append(f"{cur}[{k}:v]xfade=transition={tr}:duration={T}:offset={clip_starts[k]:.3f}[v{k}]")
        cur = f"[v{k}]"
    parts.append(f"{cur}fade=t=out:st={total - 1.2:.2f}:d=1.2,format=yuv420p[vout]")
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", f"{n}:a",
         "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-b:a", "192k", "-movflags", "+faststart", out])
