"""Video render: photo + headline bar + logo + transition + whoosh + background music"""
import os, glob, subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter, features

W, H, FPS = 1280, 720, 25
LEAD, TAIL = 0.45, 0.55          # narration agadi/pachhi ko khali samay
NAVY, RED = (10, 20, 70, 255), (200, 16, 30, 255)


# ---------------- font / logo ----------------
def find_font():
    cands = ["assets/font.ttf", "font.ttf",
             "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"]
    cands += glob.glob("/usr/share/fonts/**/NotoSansDevanagari*Bold*.ttf", recursive=True)
    cands += glob.glob("/usr/share/fonts/**/NotoSansDevanagari*.ttf", recursive=True)
    for c in cands:
        if os.path.exists(c):
            return c
    raise RuntimeError("Devanagari font bhetiyena (apt: fonts-noto-core)")


def font(size):
    eng = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
    return ImageFont.truetype(find_font(), size, layout_engine=eng)


def find_asset(*patterns):
    for pat in patterns:
        for f in glob.glob(pat) + glob.glob(os.path.join("assets", pat)):
            return f
        for f in glob.glob("*"):
            if glob.fnmatch.fnmatch(f.lower(), pat.lower()):
                return f
    return None


def load_logo(height):
    p = find_asset("Logo.png")
    if not p:
        return None
    im = Image.open(p).convert("RGBA")
    return im.resize((int(im.width * height / im.height), height), Image.LANCZOS)


def fit_text(draw, text, max_w, start, minimum):
    s = start
    while s >= minimum:
        f = font(s)
        if draw.textlength(text, font=f) <= max_w:
            return f, text
        s -= 2
    f = font(minimum)
    while text and draw.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return f, text + "…"


# ---------------- overlay (headline bar) ----------------
def make_overlay(headline, credit, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # tala ko chhaya
    for y in range(440, H):
        a = int(170 * (y - 440) / (H - 440))
        d.line([(0, y), (W, y)], fill=(0, 0, 0, a))
    logo = load_logo(70)
    if logo:
        img.alpha_composite(logo, (22, 16))
    # photo credit
    cf = font(19)
    ct = f"फोटो साभार: {credit}"
    tw = d.textlength(ct, font=cf)
    d.rounded_rectangle([W - tw - 52, 18, W - 20, 54], 6, fill=(0, 0, 0, 150))
    d.text((W - tw - 36, 22), ct, font=cf, fill="white")
    # headline bar
    y0, bh = 560, 70
    d.rectangle([56, y0, 160, y0 + bh], fill=(255, 255, 255, 255))
    for i, col in enumerate([(255, 170, 0), (255, 110, 0), (210, 20, 30)]):
        x = 72 + i * 26
        d.polygon([(x, y0 + 16), (x + 16, y0 + 16), (x + 34, y0 + bh // 2),
                   (x + 16, y0 + bh - 16), (x, y0 + bh - 16), (x + 18, y0 + bh // 2)], fill=col)
    d.rectangle([160, y0, W - 56, y0 + bh], fill=RED)
    d.rectangle([160, y0, W - 56, y0 + 5], fill=(140, 8, 20, 255))
    f, txt = fit_text(d, headline, W - 56 - 160 - 50, 38, 24)
    d.text((184, y0 + bh // 2 + 2), txt, font=f, fill="white", anchor="lm")
    img.save(path)


# ---------------- intro / outro card, thumbnail ----------------
def _gradient():
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(8 + 10 * t), int(16 + 14 * t), int(60 + 50 * t)))
    return bg


def make_card(brand, line1, line2, path):
    bg = _gradient()
    d = ImageDraw.Draw(bg)
    logo = load_logo(200)
    y = 110
    if logo:
        bg.paste(logo, ((W - logo.width) // 2, y), logo)
        y += logo.height + 25
    d.text((W // 2, y), brand, font=font(64), fill="white", anchor="ma")
    d.rectangle([W // 2 - 140, y + 100, W // 2 + 140, y + 106], fill=RED[:3])
    f, t1 = fit_text(d, line1, W - 160, 52, 30)
    d.text((W // 2, y + 125), t1, font=f, fill=(255, 205, 40), anchor="ma")
    if line2:
        f2, t2 = fit_text(d, line2, W - 160, 34, 22)
        d.text((W // 2, y + 205), t2, font=f2, fill=(220, 225, 240), anchor="ma")
    bg.save(path, quality=92)


def make_thumbnail(photo, title, brand, path):
    im = Image.open(photo).convert("RGB")
    s = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for y in range(H):
        od.line([(0, y), (W, y)], fill=(0, 0, 0, int(200 * (y / H) ** 1.4)))
    im = Image.alpha_composite(im.convert("RGBA"), ov)
    d = ImageDraw.Draw(im)
    f, t = fit_text(d, title, W - 100, 96, 44)
    d.text((W // 2, 520), t, font=f, fill=(255, 205, 40), anchor="mm",
           stroke_width=5, stroke_fill=(0, 0, 0))
    d.rectangle([0, 610, W, 700], fill=RED)
    d.text((W // 2, 655), brand, font=font(56), fill="white", anchor="mm")
    logo = load_logo(80)
    if logo:
        im.alpha_composite(logo, (24, 20))
    im.convert("RGB").save(path, quality=90)


# ---------------- transition (tirchha navy patti + rato line) ----------------
def _ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def make_transition_frames(outdir, n=8):
    os.makedirs(outdir, exist_ok=True)
    strips, skew = 6, 140
    sw = 256
    for kind in ("in", "out"):
        for f in range(n):
            p = f / (n - 1)
            img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            for i in range(strips):
                local = _ease((p - i * 0.08) / 0.6)
                off = -(W + skew) * (1 - local) if kind == "in" else (W + skew) * local
                x0 = i * sw - skew + off
                col = (10, 20, 70, 255) if i % 2 == 0 else (14, 30, 95, 255)
                d.polygon([(x0 + skew, 0), (x0 + sw + skew + 12, 0), (x0 + sw + 12, H), (x0, H)], fill=col)
                d.polygon([(x0 + skew, 0), (x0 + skew + 10, 0), (x0 + 10, H), (x0, H)], fill=RED)
            img.save(os.path.join(outdir, f"{kind}_{f:02d}.png"))


# ---------------- ek segment ----------------
def build_segment(photo, overlay, wav, dur, out, first, last, tr_dir, whoosh):
    D = round(dur + LEAD + TAIL, 2)
    frames = int(D * FPS) + 1
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", photo]
    idx, ov_i, w_i, to_i, ti_i = 1, None, None, None, None
    if overlay:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", str(D), "-i", overlay]
        ov_i = idx; idx += 1
    cmd += ["-i", wav]
    a_i = idx; idx += 1
    if whoosh and not first:
        cmd += ["-i", whoosh]
        w_i = idx; idx += 1
    if not first:
        cmd += ["-framerate", str(FPS), "-i", f"{tr_dir}/out_%02d.png"]
        to_i = idx; idx += 1
    if not last:
        cmd += ["-framerate", str(FPS), "-i", f"{tr_dir}/in_%02d.png"]
        ti_i = idx; idx += 1

    f = [f"[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
         f"zoompan=z='min(1+0.0004*on,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
         f":d={frames}:s={W}x{H}:fps={FPS},setsar=1,format=rgba[v0]"]
    cur = "v0"
    if ov_i is not None:
        f.append(f"[{ov_i}:v]format=rgba,fade=t=in:st=0.25:d=0.4:alpha=1[ov]")
        f.append(f"[{cur}][ov]overlay=0:0:format=auto[v1]"); cur = "v1"
    if to_i is not None:
        f.append(f"[{to_i}:v]format=rgba[to]")
        f.append(f"[{cur}][to]overlay=0:0:eof_action=pass:format=auto[v2]"); cur = "v2"
    if ti_i is not None:
        st = round(D - 0.32, 2)
        f.append(f"[{ti_i}:v]format=rgba,setpts=PTS+{st}/TB[ti]")
        f.append(f"[{cur}][ti]overlay=0:0:enable='gte(t,{st})':eof_action=repeat:format=auto[v3]"); cur = "v3"
    f.append(f"[{cur}]format=yuv420p[vout]")

    lead_ms = int(LEAD * 1000)
    f.append(f"[{a_i}:a]adelay={lead_ms}|{lead_ms},aresample=44100,aformat=channel_layouts=stereo[n]")
    if w_i is not None:
        f.append(f"[{w_i}:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.55[w]")
        f.append("[n][w]amix=inputs=2:duration=longest:normalize=0,apad[aout]")
    else:
        f.append("[n]apad[aout]")

    cmd += ["-filter_complex", ";".join(f), "-map", "[vout]", "-map", "[aout]", "-t", str(D),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", out]
    subprocess.run(cmd, check=True)
    return D


# ---------------- jodne + music ----------------
def join_with_music(segments, out, music, volume):
    lst = out + ".txt"
    with open(lst, "w") as fh:
        for s in segments:
            fh.write(f"file '{os.path.abspath(s)}'\n")
    joined = out + ".joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c", "copy", joined], check=True)
    if not music:
        os.replace(joined, out)
        return
    total = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                  "-of", "default=nw=1:nk=1", joined], capture_output=True,
                                 text=True, check=True).stdout)
    fl = (f"[1:a]volume={volume},afade=t=out:st={max(total - 2, 0):.2f}:d=2[m];"
          f"[0:a][m]amix=inputs=2:duration=first:normalize=0[a]")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", joined, "-stream_loop", "-1", "-i", music,
                    "-filter_complex", fl, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
