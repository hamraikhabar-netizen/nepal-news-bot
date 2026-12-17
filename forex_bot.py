#!/usr/bin/env python3
"""
Hamro Chitwan - daily NRB foreign exchange card -> Facebook Page (8:00 AM Nepal time)

Source : Nepal Rastra Bank official API (the same data Onlinekhabar & others publish)
Output : 1080x1350 PNG card (2 tables, 22 currencies) + Facebook photo post

Env vars : FB_PAGE_ID, FB_PAGE_TOKEN   (required for posting)
           LOGO_FILE   (default assets/logo.png)
           BG_FILE     (optional, default assets/forex_bg.jpg - top banner image)
           WAIT_UNTIL_8 = 1  -> if run early, sleep until 08:00 Nepal time (max 40 min)
Usage    : python forex_bot.py             # build + post
           python forex_bot.py --dry-run   # build card only (out/forex_card.png)
"""
import os, sys, json, time, argparse, datetime as dt
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont, ImageChops, features

NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))
ROOT = Path(__file__).parent
OUT = ROOT / "out"; OUT.mkdir(exist_ok=True)
FONT_DIR = ROOT / "fonts"; FONT_DIR.mkdir(exist_ok=True)
FLAG_DIR = ROOT / "assets" / "flags"; FLAG_DIR.mkdir(parents=True, exist_ok=True)
STATE = ROOT / "forex_state.json"
LOGO_FILE = os.getenv("LOGO_FILE", "assets/logo.png")
BG_FILE = os.getenv("BG_FILE", "assets/forex_bg.jpg")

# iso3 -> (Nepali name, flag country code)  (display order)
CUR = {
    "USD": ("अमेरिकी डलर", "us"), "EUR": ("युरोपियन युरो", "eu"),
    "GBP": ("युके पाउन्ड स्टर्लिङ", "gb"), "CHF": ("स्विस फ्र्याङ्क", "ch"),
    "AUD": ("अष्ट्रेलियन डलर", "au"), "CAD": ("क्यानेडियन डलर", "ca"),
    "SGD": ("सिङ्गापुर डलर", "sg"), "JPY": ("जापानी येन", "jp"),
    "CNY": ("चिनियाँ युआन", "cn"), "SAR": ("साउदी अरेबियन रियाल", "sa"),
    "QAR": ("कतारी रियाल", "qa"), "THB": ("थाई भाट", "th"),
    "AED": ("युएई दिराम", "ae"), "MYR": ("मलेसियन रिङ्गेट", "my"),
    "KRW": ("साउथ कोरियन वन", "kr"), "SEK": ("स्वीडिस क्रोनर", "se"),
    "DKK": ("डेनिस क्रोनर", "dk"), "HKD": ("हङकङ डलर", "hk"),
    "KWD": ("कुवेती दिनार", "kw"), "BHD": ("बहराइन दिनार", "bh"),
    "OMR": ("ओमानी रियाल", "om"), "INR": ("भारतीय रुपैयाँ", "in"),
}
ND = str.maketrans("0123456789", "०१२३४५६७८९")
def nd(s): return str(s).translate(ND)

# ---------------------------------------------------------------- data
def fetch_rates(date):
    """Return (rates_dict, published_date) from NRB. rates_dict[iso]={'unit','buy','sell'}"""
    d = date.isoformat()
    url = "https://www.nrb.org.np/api/forex/v1/rates"
    params = {"page": 1, "per_page": 100, "from": d, "to": d}
    for attempt in range(6):                     # NRB sometimes publishes a bit late
        try:
            r = requests.get(url, params=params, timeout=30,
                             headers={"User-Agent": "Mozilla/5.0 HamroChitwanBot"})
            r.raise_for_status()
            payload = r.json()["data"]["payload"]
            if payload:
                day = payload[0]
                out = {}
                for it in day["rates"]:
                    c = it["currency"]
                    try:
                        out[c["iso3"]] = {"unit": int(c.get("unit", 1)),
                                          "buy": float(it["buy"]), "sell": float(it["sell"])}
                    except (ValueError, TypeError, KeyError):
                        continue
                if len(out) >= 10:
                    return out, day.get("date", d)
        except Exception as e:
            print("fetch error:", e)
        print(f"rates for {d} not ready, retry {attempt+1}/6 in 5 min")
        time.sleep(300)
    sys.exit("NRB rates not available - not posting stale data.")

# ---------------------------------------------------------------- fonts / helpers
def ensure_fonts():
    base = "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/"
    for n in ("Mukta-ExtraBold.ttf", "Mukta-Bold.ttf"):
        p = FONT_DIR / n
        if not p.exists():
            p.write_bytes(requests.get(base + n, timeout=60).content)
def F(size, bold=False):
    return ImageFont.truetype(str(FONT_DIR / ("Mukta-ExtraBold.ttf" if bold else "Mukta-Bold.ttf")), size)

def fit(d, text, font_size, max_w, bold=True):
    while font_size > 10:
        f = F(font_size, bold)
        if d.textlength(text, font=f) <= max_w: return f
        font_size -= 1
    return F(10, bold)

def flag(cc, size=(40, 27)):
    p = FLAG_DIR / f"{cc}.png"
    if not p.exists():
        try:
            r = requests.get(f"https://flagcdn.com/w80/{cc}.png", timeout=20)
            r.raise_for_status(); p.write_bytes(r.content)
        except Exception:
            return None
    return Image.open(p).convert("RGB").resize(size, Image.LANCZOS)

def vgrad(w, h, top, bottom):
    g = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(h - 1, 1)
        g.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return g.resize((w, h))

# ---------------------------------------------------------------- card
def build_card(rates, now, path):
    assert features.check("raqm"), "Pillow needs libraqm for Devanagari (apt install libraqm0 libfribidi0)"
    W, H = 1080, 1350
    NAVY, RED, YEL = (8, 24, 70), (205, 20, 40), (255, 214, 0)
    card = vgrad(W, H, (10, 40, 110), (4, 12, 45))
    d = ImageDraw.Draw(card)

    # top banner (optional photo)
    if Path(ROOT / BG_FILE).exists():
        bg = Image.open(ROOT / BG_FILE).convert("RGB")
        r = max(W / bg.width, 300 / bg.height)
        bg = bg.resize((int(bg.width * r), int(bg.height * r)), Image.LANCZOS)
        bg = bg.crop(((bg.width - W) // 2, 0, (bg.width - W) // 2 + W, 300))
        fade = vgrad(W, 300, (255, 255, 255), (0, 0, 0)).convert("L")   # photo fades into navy
        card.paste(bg, (0, 0), fade); d = ImageDraw.Draw(card)
    else:
        for i, s in enumerate("$€£¥"):
            cx = 560 + i * 120
            d.ellipse((cx - 48, 120 - 48, cx + 48, 120 + 48), outline=(90, 200, 255), width=5)
            d.text((cx, 118), s, font=F(60, True), fill=(120, 215, 255), anchor="mm")

    # logo
    lp = ROOT / LOGO_FILE
    if lp.exists():
        lg = Image.open(lp).convert("RGBA")
        box = lg.getbbox()
        if box: lg = lg.crop(box)
        lw = 400; lh = int(lg.height * lw / lg.width)
        lg = lg.resize((lw, lh), Image.LANCZOS)
        card.paste(lg, (30, 28), lg)

    # date pill
    try:
        import nepali_datetime
        bs = nepali_datetime.date.today()
        months = ["बैशाख","जेठ","असार","श्रावण","भदौ","असोज","कार्तिक","मंसिर","पुष","माघ","फागुन","चैत"]
        date_txt = f"{nd(bs.year)} {months[bs.month-1]} {nd(bs.day)} गते"
    except Exception:
        date_txt = nd(now.strftime("%Y-%m-%d"))
    hour12 = now.hour % 12 or 12
    time_txt = f"समय: {nd(hour12)}:{nd(now.strftime('%M'))} बजे"
    pill = f"{date_txt}   |   {time_txt}"
    f = F(34, True); tw = d.textlength(pill, font=f)
    px0, px1 = W / 2 - tw / 2 - 40, W / 2 + tw / 2 + 40
    d.polygon([(px0 + 20, 262), (px1 - 20, 262), (px1, 306), (px0, 306)], fill=RED)
    d.text((W / 2, 284), pill, font=f, fill="white", anchor="mm")

    # title block
    d.rounded_rectangle((40, 318, W - 40, 470), 22, fill=(6, 20, 62), outline=(60, 110, 230), width=3)
    d.text((W / 2, 354), "आजका लागि विदेशी मुद्राको", font=F(46, True), fill="white", anchor="mm")
    d.text((W / 2, 428), "विनिमयदर निर्धारण", font=fit(d, "विनिमयदर निर्धारण", 90, W - 120), fill=YEL, anchor="mm")
    d.rounded_rectangle((40, 482, W - 40, 532), 25, fill=(235, 242, 255))
    s = "नेपाल राष्ट्र बैंकले आजका लागि विदेशी मुद्राको विनिमयदर निर्धारण गरेको छ ।"
    d.text((W / 2, 508), s, font=fit(d, s, 30, W - 110), fill=NAVY, anchor="mm")

    # tables
    order = [c for c in CUR if c in rates]
    half = (len(order) + 1) // 2
    cols = [56, 236, 110, 110]
    def table(x0, items, start_no, y0=548):
        tw_ = sum(cols); hh, rh = 46, 42
        d.rectangle((x0, y0, x0 + tw_, y0 + hh), fill=RED)
        xs = [x0]
        for c in cols: xs.append(xs[-1] + c)
        for i, h in enumerate(["क्र.स.", "मुद्रा", "खरिददर", "बिक्रीदर"]):
            d.text(((xs[i] + xs[i+1]) / 2, y0 + hh / 2), h, font=F(24, True), fill="white", anchor="mm")
        for n, iso in enumerate(items):
            y = y0 + hh + n * rh
            d.rectangle((x0, y, x0 + tw_, y + rh), fill=(255, 255, 255) if n % 2 == 0 else (232, 240, 252))
            d.line((x0, y + rh, x0 + tw_, y + rh), fill=(170, 185, 215), width=1)
            name, cc = CUR[iso]; r = rates[iso]
            unit = r["unit"]
            label = name + (f" ({nd(unit)})" if unit != 1 else "")
            d.text(((xs[0] + xs[1]) / 2, y + rh / 2), nd(start_no + n) + ".", font=F(25, True), fill=NAVY, anchor="mm")
            fl = flag(cc)
            if fl: card.paste(fl, (xs[1] + 6, y + (rh - 27) // 2))
            else: d.rectangle((xs[1] + 6, y + 8, xs[1] + 46, y + rh - 8), fill=(150, 160, 190))
            fn = fit(d, label, 25, cols[1] - 56)
            d.text((xs[1] + 52, y + rh / 2), label, font=fn, fill=NAVY, anchor="lm")
            for k, key in ((2, "buy"), (3, "sell")):
                d.text(((xs[k] + xs[k+1]) / 2, y + rh / 2), nd(f"{r[key]:.2f}"), font=F(26, True), fill=NAVY, anchor="mm")
        d.rectangle((x0, y0, x0 + tw_, y0 + hh + len(items) * rh), outline=(150, 165, 200), width=2)
    table(20, order[:half], 1)
    table(W - 20 - sum(cols), order[half:], half + 1)

    # notes
    d.polygon([(0, 1062), (W, 1062), (W, 1150), (0, 1150)], fill=(10, 30, 90))
    d.polygon([(0, 1062), (160, 1062), (120, 1150), (0, 1150)], fill=RED)
    n1 = "राष्ट्र बैंकका अनुसार, यो विनिमयदरलाई आवश्यकतानुसार जुनसुकै समयमा पनि संशोधन गर्न सकिने छ ।"
    d.text((W / 2 + 70, 1106), n1, font=fit(d, n1, 28, 790), fill="white", anchor="mm")
    d.rounded_rectangle((40, 1166, W - 40, 1236), 30, fill=YEL)
    d.ellipse((58, 1180, 100, 1222), fill=RED); d.text((79, 1201), "i", font=F(30, True), fill="white", anchor="mm")
    n2a = "वाणिज्य बैंकले तोक्ने विनिमयदर भने फरक हुनसक्ने र अद्यावधिक विनिमयदर"
    n2b = "केन्द्रीय बैंकको वेबसाइटमा उपलब्ध हुने छ ।"
    d.text((W / 2 + 36, 1190), n2a, font=fit(d, n2a, 25, 880), fill=NAVY, anchor="mm")
    d.text((W / 2 + 36, 1220), n2b, font=F(25, True), fill=NAVY, anchor="mm")

    # footer
    d.rectangle((0, 1258, W, H), fill=(6, 18, 58))
    d.polygon([(0, 1258), (470, 1258), (430, H), (0, H)], fill=RED)
    d.text((30, 1304), "सधै खबर, सत्य खबर", font=F(52, True), fill="white", anchor="lm")
    d.text((W - 40, 1304), "hamrochitwan", font=F(30, True), fill=(150, 190, 255), anchor="rm")
    card.save(path)

# ---------------------------------------------------------------- facebook
def post_facebook(img_path, caption):
    pid, tok = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    with open(img_path, "rb") as fh:
        r = requests.post(f"https://graph.facebook.com/v21.0/{pid}/photos",
                          data={"caption": caption, "access_token": tok, "published": "true"},
                          files={"source": fh}, timeout=120)
    print(r.status_code, r.text)
    r.raise_for_status()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="post even if already posted today")
    a = ap.parse_args()
    ensure_fonts()
    now = dt.datetime.now(NPT)

    if os.getenv("WAIT_UNTIL_8") == "1" and not a.dry_run:
        target = now.replace(hour=8, minute=0, second=0, microsecond=0)
        wait = (target - now).total_seconds()
        if 0 < wait <= 2400:
            print(f"waiting {int(wait)}s until 08:00 NPT"); time.sleep(wait); now = dt.datetime.now(NPT)

    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not a.dry_run and not a.force and st.get("last_posted") == now.date().isoformat():
        print("already posted today"); return

    rates, rdate = fetch_rates(now.date())
    img = OUT / "forex_card.png"
    build_card(rates, now, img)
    print("card saved", img)
    if a.dry_run: return

    usd = rates.get("USD")
    usd_line = ""
    if usd:
        b, sl = nd("%.2f" % usd["buy"]), nd("%.2f" % usd["sell"])
        usd_line = "🇺🇸 अमेरिकी डलर: खरिद रु. " + b + " | बिक्री रु. " + sl + "\n"
    cap = ("💱 आजका लागि विदेशी मुद्राको विनिमयदर (नेपाल राष्ट्र बैंक)\n" + usd_line
           + "\n२२ वटा मुद्राको पूरा तालिका माथिको तस्बिरमा हेर्नुहोस्।\n"
           "✅ सधै खबर, सत्य खबर\n\n#हाम्रोचितवन #विनिमयदर #नेपालराष्ट्रबैंक #ExchangeRate")
    post_facebook(img, cap)
    st["last_posted"] = now.date().isoformat(); STATE.write_text(json.dumps(st))

if __name__ == "__main__":
    main()
