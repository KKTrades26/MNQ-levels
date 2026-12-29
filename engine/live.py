"""
Light update that runs every 5 minutes (no options download).
Writes docs/data/live.json:
  - session notes (Asia, London, US open, midday, close) built from MNQ 1-minute prices
  - market headlines (free news feeds, filtered for what moves NQ)
  - Trump posts (UNOFFICIAL free copy of his feed, may break)
  - the biggest recent 5-minute move and any headline that came out just before it
Every step is wrapped so one broken feed never stops the others.
"""
import json, os, re, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

DATA = os.path.join(os.path.dirname(__file__), "..", "docs", "data")
LIVE = os.path.join(DATA, "live.json")

FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("CNBC World", "https://www.cnbc.com/id/100727362/device/rss/rss.html"),
    ("CNBC Politics", "https://www.cnbc.com/id/10000113/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("MarketWatch Bulletins", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
]
TRUMP_FEED = "https://trumpstruth.org/feed"
KEYWORDS = ["fed", "federal reserve", "powell", "rate cut", "rate hike", "inflation", "cpi", "jobs report",
            "payroll", "tariff", "trump", "nasdaq", "s&p", "nvidia", "apple", "microsoft", "tesla", "amazon",
            "meta", "alphabet", "google", "treasury", "yield", "yields", "stocks", "wall street",
            "ai chip", "ai chips", "chip", "chips", "earnings",
            "oil", "dollar", "recession", "shutdown", "china",
            "war", "strike", "strikes", "attack", "attacks", "military", "missile", "missiles",
            "cuba", "iran", "israel", "russia", "ukraine", "taiwan", "sanction", "sanctions",
            "opec", "crude", "fomc", "export control", "export controls", "geopolitical"]

BLOCKS = [  # name, start hour offset from 18:00 ET, end offset (hours)
    ("6:00 PM \u00b7 Asia open", 0, 9),
    ("3:00 AM \u00b7 London", 9, 15.5),
    ("9:30 AM \u00b7 US open", 15.5, 18),
    ("12:00 PM \u00b7 Midday", 18, 21),
    ("3:00 PM \u00b7 Close", 21, 23),
]
PRIORITY = ["Call Wall", "Put Wall", "G-Flip", "King"]


BULL = ["rally", "rallies", "surge", "surges", "soar", "soars", "jump", "jumps", "gain", "gains", "rise", "rises",
        "record high", "all-time high", "beat", "beats", "tops estimates", "upgrade", "upgrades", "strong", "optimism",
        "rate cut", "rate cuts", "cuts rates", "easing", "boost", "boosts", "rebound", "rebounds", "climb", "climbs",
        "raises guidance", "raises forecast", "lower inflation", "cooling inflation", "trade deal", "agreement",
        "tax cut", "stimulus", "approved", "approves", "breakthrough", "eases", "relief", "pause tariffs"]
BEAR = ["fall", "falls", "drop", "drops", "plunge", "plunges", "slump", "slumps", "slide", "slides", "tumble",
        "tumbles", "selloff", "sell-off", "miss", "misses", "downgrade", "downgrades", "weak", "weaker", "recession",
        "fear", "fears", "rate hike", "rate hikes", "hot inflation", "hotter", "tariff", "tariffs", "ban", "bans",
        "probe", "lawsuit", "sues", "cut guidance", "cuts forecast", "warns", "warning", "layoffs", "crash", "sink",
        "sinks", "slashes", "export controls", "restrictions", "sanctions", "shutdown", "default", "curb", "curbs"]
BULL_FIX = ["tariff relief", "tariffs paused", "pause tariffs", "tariffs lifted", "drops tariffs", "ends tariffs"]


RELIEF = re.compile(r"\b(paus|delay|lift|drop|end|suspend|scrap|cancel)\w* (the |new |all )?tariff")
YIELD_UP = re.compile(r"\b(yield|yields|treasury)\b.{0,40}\b(rise|rises|rising|rose|jump|jumps|climb|climbs|above|high)\b")
YIELD_UP_REV = re.compile(r"\b(rise|rises|rising|rose|jump|jumps|climb|climbs)\b.{0,40}\b(yield|yields|treasury)\b")
INFLATION_HOT = re.compile(r"\binflation\b.{0,40}\b(elevated|hot|hotter|rise|rises|rising|high|sticky|accelerat\w*)\b")
INFLATION_HOT_REV = re.compile(r"\b(elevated|hot|hotter|sticky|high)\b.{0,20}\binflation\b")


def keyword_hit(title, keywords=None):
    """Word-boundary match so 'ai ' cannot tag a lifestyle story, and 'said' is not 'ai'."""
    keywords = KEYWORDS if keywords is None else keywords
    low = " " + re.sub(r"[^a-z0-9&+\- ]", " ", (title or "").lower()) + " "
    for raw in keywords:
        k = (raw or "").strip().lower()
        if not k:
            continue
        if " " in k or "&" in k:
            if f" {k} " in low or k in low:
                return True
        elif re.search(r"\b" + re.escape(k) + r"\b", low):
            return True
    return False


def sentiment(text):
    """Rule-based guess from the words only. Not AI. Returns bullish, bearish or neutral."""
    t = " " + re.sub(r"[^a-z0-9&\- ]", " ", text.lower()) + " "
    b_fix = sum(1 for w in BULL_FIX if w in t) + len(RELIEF.findall(t))
    b = sum(1 for w in BULL if " " + w + " " in t) + 2 * b_fix
    r = sum(1 for w in BEAR if " " + w + " " in t)
    if b_fix:
        r = max(0, r - 1)
    # Rising yields / sticky inflation are cautious for Nasdaq, even if the verb is "rises".
    if YIELD_UP.search(t) or YIELD_UP_REV.search(t) or INFLATION_HOT.search(t) or INFLATION_HOT_REV.search(t):
        r += 2
        for w in ("rise", "rises", "rising", "jump", "jumps", "climb", "climbs"):
            if " " + w + " " in t:
                b = max(0, b - 1)
    return "bullish" if b > r else "bearish" if r > b else "neutral"


def strip_trump_media(text):
    """Keep the post body when the unofficial feed appends View image / View video."""
    t = re.sub(r"\s*(view image|view video)\s*", " ", text or "", flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


def junk_trump_post(text):
    """Drop image-only / raw RT leftovers anywhere in the copied Truth Social text."""
    t = strip_trump_media(text)
    low = t.lower()
    if len(t) < 20:
        return True
    if low in ("view video", "image post", "video post"):
        return True
    if low.startswith("image post from ") or low.startswith("video post from "):
        return True
    if "rt: https://truthsocial.com/" in low or "rt:https://truthsocial.com/" in low:
        return True
    return False


TRUMP_IMPORTANT = [
    "tariff", "tariffs", "trade", "china", "chinese", "export control", "export controls",
    "fed", "federal reserve", "powell", "interest rate", "interest rates", "rate cut", "rate hike",
    "rate cuts", "rate hikes", "fomc",
    "war", "attack", "attacks", "strike", "strikes", "military", "missile", "missiles",
    "cuba", "iran", "israel", "russia", "ukraine", "taiwan", "invasion",
    "sanction", "sanctions", "shutdown", "executive order", "executive orders",
    "nasdaq", "nvidia", "apple", "microsoft", "tesla", "amazon", "meta", "google", "alphabet",
    "oil", "opec", "chip", "chips", "semiconductor",
]
TRUMP_NOISE = [
    "accomplishments", "legal victory", "defamation", "new york times", "nyt",
    "kennedy center", "watch it", "great show", "fake news media",
]


def _trump_blob(text):
    return " " + re.sub(r"[^a-z0-9&+\- ]", " ", (text or "").lower()) + " "


def trump_noise(text):
    """Self-promo, media/legal fights, and empty press-conference announcements."""
    t = strip_trump_media(text)
    low = t.lower()
    blob = _trump_blob(t)
    if "press conference" in low and len(t) < 140:
        return True
    if any(k in low for k in TRUMP_NOISE):
        # Keep a noisy headline only when it also has a real market hook.
        if not trump_important(t):
            return True
    if "newsmax.com" in low and not trump_important(t) and sentiment(t) == "neutral":
        return True
    if "roaring" in blob and "soaring" in blob and not trump_important(t):
        return True
    return False


def trump_important(text):
    blob = _trump_blob(strip_trump_media(text))
    for raw in TRUMP_IMPORTANT:
        k = raw.strip().lower()
        if " " in k:
            if k in blob:
                return True
        elif re.search(r"\b" + re.escape(k) + r"\b", blob):
            return True
    # Bare "rates" / "rate" is too broad unless it is about Fed policy or interest cost.
    if re.search(r"\b(rates?|interest expense)\b", blob) and re.search(r"\b(fed|powell|interest|hike|cut|cuts)\b", blob):
        return True
    return False


def trump_marketish(text):
    t = strip_trump_media(text)
    return trump_important(t) or keyword_hit(t)


def trump_tag(text):
    """bullish / bearish / important, or None if the post should be hidden."""
    t = strip_trump_media(text)
    if junk_trump_post(t) or trump_noise(t):
        return None
    sent = sentiment(t)
    if sent in ("bullish", "bearish") and trump_marketish(t):
        return sent
    if trump_important(t):
        return "important"
    return None


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (levels-bot)"})
    return urllib.request.urlopen(req, timeout=timeout).read()


# ---------------------------------------------------------------- sessions
def session_start(now):
    s = now.replace(hour=18, minute=0, second=0, microsecond=0)
    return s if now >= s else s - timedelta(days=1)


def classify(o, h, l, c, em):
    R, N = h - l, c - o
    if R <= 0:
        return "Balanced", "No movement."
    if R < 0.15 * em:
        return "Balanced", "Quiet, tight range."
    if abs(N) >= 0.6 * R:
        return ("Initiative buying", "Buyers pushed price up and kept it there.") if N > 0 else \
               ("Initiative selling", "Sellers pushed price down and kept it there.")
    if (h - c) / R >= 0.6 and (h - o) / R >= 0.5:
        return "Responsive", "Price pushed up, then got rejected and gave it back."
    if (c - l) / R >= 0.6 and (o - l) / R >= 0.5:
        return "Responsive", "Price pushed down, then got rejected and bounced."
    return "Balanced", "Two-sided trade, no side in control."


def sessions(df, levels, em, now=None):
    """df: DataFrame with ET index and Open/High/Low/Close (1-minute)."""
    now = now or df.index[-1]
    s0 = session_start(now)
    names = [(l["name"], l["mnq"]) for l in levels]
    out = []
    for label, a, b in BLOCKS:
        t0, t1 = s0 + timedelta(hours=a), s0 + timedelta(hours=b)
        if t0 > now:
            break
        seg = df[(df.index >= t0) & (df.index < t1)]
        if len(seg) < 3:
            continue
        o, h, l, c = float(seg["Open"].iloc[0]), float(seg["High"].max()), float(seg["Low"].min()), float(seg["Close"].iloc[-1])
        state, why = classify(o, h, l, c, em)
        touched = []
        for p in PRIORITY:
            for n, v in names:
                if n.startswith(p) and l - 5 <= v <= h + 5 and n not in touched:
                    touched.append(n)
        live = t1 > now
        txt = f"{why} Range {h - l:.0f} pts ({l:,.0f} to {h:,.0f}), net {c - o:+.0f} pts."
        if touched:
            txt += " Reached " + ", ".join(touched[:3]) + "."
        out.append({"label": label, "state": state, "text": txt, "live": live,
                    "open": round(o, 2), "high": round(h, 2), "low": round(l, 2), "close": round(c, 2)})
    return out


def big_move(df, headlines, hours=24):
    try:
        recent = df.iloc[-hours * 60:]
        d = recent["Close"].diff(5)
        i = d.abs().idxmax()
        pts = float(d.loc[i])
        t = i
        cause = []
        for h in headlines:
            if h.get("ts") and t - timedelta(minutes=25) <= datetime.fromtimestamp(h["ts"], t.tzinfo) <= t:
                cause.append(h["title"])
        return {"time": t.strftime("%a %-I:%M %p"), "points": round(pts, 1), "possible": cause[:2]}
    except Exception:
        return None


# ---------------------------------------------------------------- feeds
def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def headline_key(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()[:80]


def similar_headline(a, b):
    ka, kb = headline_key(a), headline_key(b)
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka:
        return True
    ta, tb = set(ka.split()), set(kb.split())
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.7


def fetch_headlines(now_ts):
    items, ok, feed_ok = [], False, {}
    for src, url in FEEDS:
        try:
            root = ET.fromstring(get(url))
            for it in root.iter("item"):
                title = clean(it.findtext("title"))
                if not keyword_hit(title):
                    continue
                try:
                    ts = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
                except Exception:
                    continue
                if now_ts - ts > 36 * 3600:
                    continue
                items.append({"title": title, "source": src, "link": it.findtext("link") or "", "ts": ts, "sentiment": sentiment(title)})
            ok = True
            feed_ok[src] = True
        except Exception as ex:
            feed_ok[src] = False
            print("headline feed failed:", src, ex)
            continue
    out = []
    for it in sorted(items, key=lambda x: -x["ts"]):
        if any(similar_headline(it["title"], prev["title"]) for prev in out):
            continue
        out.append(it)
    return ok, out[:15], feed_ok


def fetch_trump(now_ts):
    try:
        root = ET.fromstring(get(TRUMP_FEED))
        out = []
        for it in root.iter("item"):
            text = strip_trump_media(clean(it.findtext("description")) or clean(it.findtext("title")))
            try:
                ts = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
            except Exception:
                continue
            if now_ts - ts > 48 * 3600:
                continue
            tag = trump_tag(text)
            if not tag:
                continue
            out.append({"text": text[:280], "link": it.findtext("link") or "", "ts": ts,
                        "sentiment": sentiment(text), "tag": tag})
        return True, sorted(out, key=lambda x: -x["ts"])[:5]
    except Exception:
        return False, []


def previous_live():
    try:
        return json.load(open(LIVE))
    except Exception:
        return {}


# ---------------------------------------------------------------- main
def run(levels_data):
    import yfinance as yf
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/New_York")
    now = datetime.now(tz)
    em = levels_data.get("expected_move_mnq", 240)
    out = {"updated_et": now.strftime("%Y-%m-%d %H:%M"), "sessions": [], "headlines": [], "trump": [], "big_move": None,
           "ok": {}}
    df = None
    try:
        df = yf.Ticker("MNQ=F").history(period="5d", interval="1m")
        df.index = df.index.tz_convert(tz)
        out["sessions"] = sessions(df, levels_data["levels"], em, df.index[-1])
        out["ok"]["prices"] = True
        try:
            import score
            prev = None
            try:
                prev = json.load(open(os.path.join(DATA, "score.json")))
            except Exception:
                pass
            sc = score.run(df, df.index[-1], prev)
            out["ok"]["score"] = True
        except Exception as e:
            out["ok"]["score"] = False
            print("Scorecard skipped:", e)
        out["last_bar_et"] = df.index[-1].strftime("%Y-%m-%d %H:%M")
    except Exception as e:
        out["ok"]["prices"] = False
    prev = previous_live()
    ok, heads, feed_ok = fetch_headlines(now.timestamp())
    out["ok"]["headlines"], out["ok"]["feeds"] = ok, feed_ok
    if ok:
        out["headlines"] = heads
    else:
        out["headlines"] = prev.get("headlines") or []
        print("all headline feeds failed; keeping previous headlines")
    ok, tr = fetch_trump(now.timestamp())
    out["ok"]["trump"] = ok
    if ok:
        out["trump"] = tr
    else:
        kept = []
        for post in prev.get("trump") or []:
            tag = post.get("tag") or trump_tag(post.get("text", ""))
            if tag:
                post = dict(post)
                post["tag"] = tag
                kept.append(post)
        out["trump"] = kept
        print("Trump feed failed; keeping previous market-moving posts")
    if df is not None:
        out["big_move"] = big_move(df, out["headlines"])
    os.makedirs(DATA, exist_ok=True)
    with open(LIVE, "w") as f:
        json.dump(out, f, indent=1)
    return out
