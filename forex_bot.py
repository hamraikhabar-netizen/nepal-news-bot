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
TEMPLATE_FILE = os.getenv("TEMPLATE_FILE", "assets/forex_template.png")  # 1122x1402 design
SC = 2                                                                    # output = 2244x2804 (HD)
NAVY = (14, 24, 72)
# currency order (rows 1-11 left table, 12-22 right table) - same as the template
ORDER = ["USD","EUR","GBP","CHF","AUD","CAD","SGD","JPY","CNY","SAR","QAR",
         "THB","AED","MYR","KRW","SEK","DKK","HKD","KWD","BHD","OMR","INR"]
L_ROWS = [round(612.5 + 42.5 * i) for i in range(12)]
R_ROWS = [612, 655, 698, 740, 800, 842, 884, 927, 969, 1010, 1050, 1090]
# (name_x0, name_x1, buy_x0, buy_x1, sell_x0, sell_x1) in template pixels
L_COLS = (134, 343, 349, 447, 454, 550)
R_COLS = (698, 890, 896, 992, 999, 1104)

def _cell_color(img, box):
    px = list(img.crop(box).convert("RGB").getdata())
    light = [p for p in px if sum(p) > 600] or [(240, 242, 246)]
    med = lambda k: sorted(p[k] for p in light)[len(light) // 2]
    return (med(0), med(1), med(2))

def build_card(rates, now, path):
    assert features.check("raqm"), "Pillow needs libraqm for Devanagari (apt install libraqm0 libfribidi0)"
    tpl = Image.open(ROOT / TEMPLATE_FILE).convert("RGB")
    if tpl.size != (1122, 1402):                       # any size of the same 4:5 design works
        tpl = tpl.resize((1122, 1402), Image.LANCZOS)
    tw0, th0 = tpl.size
    card = tpl.resize((tw0 * SC, th0 * SC), Image.LANCZOS)
    d = ImageDraw.Draw(card)
    S = lambda v: int(round(v * SC))

    # ---- date / time inside the red pill (clean the old text, keep calendar icon)
    x0, x1, y0, y1 = 394, 782, 262, 304
    px = card.load()
    for y in range(S(y0), S(y1)):
        l = [px[S(390) + i, y] for i in range(-2, 3)]; r = [px[S(785) + i, y] for i in range(-2, 3)]
        lc = tuple(sum(c[k] for c in l) // 5 for k in range(3)); rc = tuple(sum(c[k] for c in r) // 5 for k in range(3))
        for x in range(S(x0), S(x1)):
            t = (x - S(x0)) / (S(x1) - S(x0))
            px[x, y] = tuple(int(lc[k] + (rc[k] - lc[k]) * t) for k in range(3))
    try:
        import nepali_datetime
        bs = nepali_datetime.date.today()
        months = ["बैशाख","जेठ","असार","श्रावण","भदौ","असोज","कार्तिक","मंसिर","पुष","माघ","फागुन","चैत"]
        date_txt = f"{nd(bs.year)} {months[bs.month-1]} {nd(bs.day)} गते"
    except Exception:
        date_txt = nd(now.strftime("%Y-%m-%d"))
    time_txt = f"समय: {nd(now.hour % 12 or 12)}:{nd(now.strftime('%M'))} बजे"
    pill = f"{date_txt}  |  {time_txt}"
    f = fit(d, pill, 36 * SC, S(x1 - x0), True)
    d.text((S((x0 + x1) / 2), S(283)), pill, font=f, fill="white", anchor="mm")

    # ---- tables: repaint name + number cells, keep flags / serials / grid from the template
    def rows(table_rows, cols, items):
        nx0, nx1, bx0, bx1, sx0, sx1 = cols
        for i, iso in enumerate(items):
            top, bot = table_rows[i], table_rows[i + 1]
            ya, yb = top + 3, bot - 3
            cy = (top + bot) / 2
            r = rates.get(iso)
            name = CUR[iso][0]
            unit = r["unit"] if r else 1
            for (xa, xb) in ((nx0, nx1), (bx0, bx1), (sx0, sx1)):
                box = (S(xa), S(ya), S(xb), S(yb))
                d.rectangle(box, fill=_cell_color(card, box))
            tall = (bot - top) > 50
            if unit != 1 and tall:
                d.text((S(nx0 + 11), S(cy - 12)), name, font=fit(d, name, 26 * SC, S(nx1 - nx0 - 10)), fill=NAVY, anchor="lm")
                d.text((S(nx0 + 11), S(cy + 15)), f"({nd(unit)})", font=F(25 * SC, True), fill=NAVY, anchor="lm")
            else:
                label = name + (f" ({nd(unit)})" if unit != 1 else "")
                d.text((S(nx0 + 11), S(cy)), label, font=fit(d, label, 26 * SC, S(nx1 - nx0 - 8)), fill=NAVY, anchor="lm")
            for (xa, xb, key) in ((bx0, bx1, "buy"), (sx0, sx1, "sell")):
                txt = nd("%.2f" % r[key]) if r else "-"
                d.text((S((xa + xb) / 2), S(cy)), txt, font=fit(d, txt, 25 * SC, S(xb - xa - 8)), fill=NAVY, anchor="mm")
    rows(L_ROWS, L_COLS, ORDER[:11])
    rows(R_ROWS, R_COLS, ORDER[11:])
    card.save(path)
    card.save(str(path).replace(".png", ".jpg"), quality=95, subsampling=0)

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
        print("SKIPPED: already posted today (" + st.get("last_posted", "") + "). Delete forex_state.json or run manually."); return

    print("NPT now:", now.isoformat())
    rates, rdate = fetch_rates(now.date())
    print("rates fetched:", len(rates), "currencies, date", rdate)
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
    post_facebook(str(img).replace(".png", ".jpg"), cap)
    st["last_posted"] = now.date().isoformat(); STATE.write_text(json.dumps(st))

if __name__ == "__main__":
    main()
