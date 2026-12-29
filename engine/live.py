"""
Light update that runs every 5 minutes (no options download).
Writes docs/data/live.json:
  - session notes (Asia, London, US open, midday, close) built from MNQ 1-minute prices
  - US market headlines in the same spirit as Forex Factory news
  - Trump Truth Social posts that can move MNQ
  - the biggest recent 5-minute move and any headline that came out just before it
Every step is wrapped so one broken feed never stops the others.
"""
import json, os, re, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

DATA = os.path.join(os.path.dirname(__file__), "..", "docs", "data")
LIVE = os.path.join(DATA, "live.json")

# Forex Factory news HTML is behind a Cloudflare challenge from GitHub runners
# and from our Cloudflare Worker, and FF has no public news RSS/JSON. These are
# the free wire-style sources FF itself aggregates, filtered to US market news.
FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("CNBC Politics", "https://www.cnbc.com/id/10000113/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_realtimeheadlines"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    ("NPR", "https://feeds.npr.org/1006/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Google News", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en"),
]
FF_NEWS_URL = "https://www.forexfactory.com/news"
TRUMP_FEED = "https://www.trumpstruth.org/feed"
TRUTH_NS = "{https://truthsocial.com/ns}"
ARCHIVE_NS = "{https://www.trumpstruth.org/rss-extensions}"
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


DROP_HEADLINE = [
    "dogs of the dow", "how to read", "candlestick", "psychic", "christmas present",
    "travel insurance", "investing club", "dividend", "coiled spring", "here's how",
    "gift guide", "shop slop", "size 10", "return christmas", "what to do first",
    "3-etf portfolio", "moneyist", "retirement cost", "student-loan", "drugstore",
    "here's the price", "start buying", "families are moving", "affordable places",
    "truth social fantasy", "motley fool", "trillion dollar valuation",
    "investment case", "here's why", "here is why", "should you buy", "should you sell",
    "is it time to buy", "playbook",
]
# Retail opinion / promo publishers. Forex Factory-style hard US news only.
OPINION_SOURCES = (
    "motley fool", "fool.com", "seeking alpha", "zacks", "investorplace",
    "investor place", "benzinga", "thestreet", "the street", "marketbeat",
    "tipranks", "gurufocus", "insider monkey", "insidermonkey", "24/7 wall",
    "247wallst", "kiplinger", "nerdwallet", "investopedia",
)
OPINION_LINKS = (
    "fool.com", "motleyfool", "seekingalpha.com", "zacks.com", "investorplace.com",
    "benzinga.com", "thestreet.com", "cnbc.com/investingclub", "marketbeat.com",
    "tipranks.com",
)
LISTICLE = re.compile(
    r"\bin (?:\d+|two|three|four|five|six|seven|eight|nine|ten) charts\b"
    r"|\b(?:top )?\d+ (?:stocks|ways|reasons|things|charts)\b",
    re.I,
)
US_HOOKS = [
    "fed", "federal reserve", "powell", "fomc", "treasury", "nasdaq", "s&p", "dow",
    "wall street", "stocks", "futures", "tariff", "china", "cuba", "iran", "trump",
    "oil", "dollar", "inflation", "cpi", "jobs", "payroll", "nvidia", "chip",
    "shutdown", "sanction", "export control", "white house", "u.s.", "united states",
]
STRONG_HOOKS = [
    "fed", "federal reserve", "powell", "fomc", "treasury", "nasdaq", "s&p", "dow",
    "wall street", "stocks", "futures", "tariff", "china", "cuba", "iran",
    "inflation", "cpi", "payroll", "nvidia", "chip", "shutdown", "sanction",
    "export control", "oil", "dollar",
]
FOREIGN_ONLY = [
    "bank of england", "swiss national", "germany flash", "britain", "uk rail",
    "boxing day", "kospi", "south korea",
]
GOOGLE_SRC_JUNK = ("breaking news", "latest news", "latest headlines")


def hook_hit(text, hook):
    low = " " + (text or "").lower() + " "
    if " " in hook or "." in hook or "&" in hook:
        return hook in low
    return re.search(r"\b" + re.escape(hook) + r"\b", low) is not None


def split_google_source(title, default):
    text = (title or "").strip()
    parts = [p.strip() for p in text.split(" - ") if p.strip()]
    while len(parts) > 1 and (
        len(parts[-1]) > 42
        or any(j in parts[-1].lower() for j in GOOGLE_SRC_JUNK)
        or parts[-1].lower().startswith("http")
    ):
        parts.pop()
    if len(parts) > 1 and 2 <= len(parts[-1]) <= 42:
        return " - ".join(parts[:-1]), parts[-1]
    return text, default


def _plain_punct(text):
    return (text or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def opinion_source(source="", link="", title=""):
    blob = f"{source or ''} {link or ''} {title or ''}".lower()
    return any(s in blob for s in OPINION_SOURCES) or any(s in blob for s in OPINION_LINKS)


def clickbait_headline(title):
    """Question bait, Here's why / should you buy, and chart/listicle roundups."""
    t = _plain_punct(title).strip()
    low = t.lower()
    if t.endswith("?"):
        return True
    if any(p in low for p in (
        "here's why", "here is why", "here's how", "here is how",
        "should you buy", "should you sell", "should you own",
        "is it time to buy", "is it time to sell", "investment case", "playbook",
    )):
        return True
    return LISTICLE.search(low) is not None


def hard_reported_news(title):
    """Keep wire-style event reports even when the headline is phrased as a question."""
    low = _plain_punct(title).lower()
    if "cuba" in low and any(w in low for w in ("struck", "strike", "strikes", "attack", "attacks", "attacked")):
        return True
    if any(w in low for w in ("nasdaq", "s&p", "dow", "stocks", "wall street")) and any(
        w in low for w in ("fell", "fall", "falls", "lower", "drop", "drops", "sink", "sank")
    ):
        return True
    if "china" in low and any(w in low for w in ("chip", "chips", "export control", "export controls", "export ban")):
        return True
    if ("federal reserve" in low or re.search(r"\bfed\b", low)) and "?" not in low and "playbook" not in low:
        if "here's" not in low and "here is" not in low:
            return True
    return False


def us_market_story(title, source="", link=""):
    if opinion_source(source, link, title):
        return False
    low = " " + _plain_punct(title).lower() + " "
    if any(p in low for p in DROP_HEADLINE):
        return False
    if clickbait_headline(title) and not hard_reported_news(title):
        return False
    if any(p in low for p in FOREIGN_ONLY) and not any(hook_hit(title, h) for h in ("fed", "u.s.", "trump", "nasdaq", "cuba", "china")):
        return False
    return any(hook_hit(title, h) for h in STRONG_HOOKS)


def plain_summary(text):
    """Short rule-based line a teen trader can read instantly."""
    raw = strip_trump_media(text or "")
    low = raw.lower()
    if "cuba" in low and any(w in low for w in ("attack", "strike", "bomb", "struck", "military")):
        return "Trump says US attacked Cuba" if "trump" in low or "president" in low else "US attacked Cuba"
    if "cuba" in low and "flight" in low:
        return "US Cuba strike disrupted flights"
    if ("fed" in low or "federal reserve" in low) and "trump" in low:
        return "Trump attacked the Fed"
    if any(w in low for w in ("nasdaq", "s&p", "dow", "stocks", "wall street")) and any(w in low for w in ("fall", "fell", "lower", "drop", "sink")):
        return "US stocks fell"
    if any(w in low for w in ("nasdaq", "s&p", "dow", "stocks")) and any(w in low for w in ("rise", "rose", "higher", "rally", "jump")):
        return "US stocks rose"
    if "export control" in low or ("chip" in low and "china" in low):
        return "US chip export fight with China"
    if "iran" in low and any(w in low for w in ("war", "strike", "nuclear", "military")):
        return "Iran military news in focus"
    t = re.sub(r"\s+", " ", raw).strip()
    t = re.sub(r"\s*(here's why|here is why|live updates?).*$", "", t, flags=re.I).strip(" -:")
    t = re.sub(r"\s+[—\-]\s+.*$", "", t).strip()
    if len(t) > 88:
        t = t[:85].rsplit(" ", 1)[0] + "…"
    return t or raw[:88]


def workers_ai_summary(text):
    """Optional free-tier Cloudflare Workers AI rewrite. Returns None on any failure."""
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = (os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CLOUDFLARE_AI_TOKEN") or "").strip()
    if not account or not token or not text:
        return None
    body = json.dumps({
        "messages": [
            {"role": "system", "content": "Rewrite the news in one short plain English sentence a teen understands. No hype. Max 12 words."},
            {"role": "user", "content": text[:500]},
        ]
    }).encode()
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/google/gemma-4-26b-a4b-it",
        data=body,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            payload = json.loads(r.read().decode())
        out = (((payload.get("result") or {}).get("response")) or "").strip().strip('"')
        if 8 <= len(out) <= 110:
            return out
    except Exception as ex:
        print("Workers AI summary skipped:", ex)
    return None


def make_summary(text):
    return workers_ai_summary(text) or plain_summary(text) or (text or "")[:88]


def fetch_ff_news(now_ts):
    """Try Forex Factory news HTML. Returns None when the page is challenged or unreadable."""
    try:
        raw = get(FF_NEWS_URL)
        html = raw.decode("utf-8", "replace")
        if "Just a moment" in html or "challenge-platform" in html or len(html) < 2000:
            print("Forex Factory news blocked by Cloudflare challenge")
            return None
        items = []
        for m in re.finditer(r"<a[^>]+href=\"([^\"]+)\"[^>]*>([^<]{20,180})</a>", html, re.I):
            title = clean(m.group(2))
            link = m.group(1) if m.group(1).startswith("http") else "https://www.forexfactory.com" + m.group(1)
            if not us_market_story(title, "Forex Factory", link):
                continue
            items.append({
                "title": title,
                "summary": make_summary(title),
                "source": "Forex Factory",
                "link": link,
                "ts": now_ts,
                "sentiment": sentiment(title),
            })
        return dedupe_items(items, "title", 15) or None
    except Exception as ex:
        print("Forex Factory news failed:", ex)
        return None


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


def near_duplicate_item(item, prev, text_key="title"):
    """True when title/text or summary is near-identical to an already kept item."""
    text = item.get(text_key) or item.get("title") or item.get("text") or ""
    summary = item.get("summary") or text
    prev_text = prev.get(text_key) or prev.get("title") or prev.get("text") or ""
    prev_summary = prev.get("summary") or prev_text
    return (
        similar_headline(text, prev_text)
        or similar_headline(summary, prev_summary)
        or similar_headline(summary, prev_text)
        or similar_headline(text, prev_summary)
    )


def dedupe_items(items, text_key="title", limit=12):
    out = []
    for it in sorted(items, key=lambda x: -float(x.get("ts") or 0)):
        if any(near_duplicate_item(it, prev, text_key) for prev in out):
            continue
        out.append(it)
    return out[:limit]


def fetch_headlines(now_ts):
    ff_items = fetch_ff_news(now_ts)
    if ff_items:
        return True, ff_items, {"Forex Factory": True}
    items, ok, feed_ok = [], False, {"Forex Factory": False}
    for src, url in FEEDS:
        try:
            root = ET.fromstring(get(url))
            for it in root.iter("item"):
                title, source = split_google_source(clean(it.findtext("title")), src)
                link = it.findtext("link") or ""
                if not us_market_story(title, source, link):
                    continue
                try:
                    ts = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
                except Exception:
                    continue
                if now_ts - ts > 36 * 3600:
                    continue
                items.append({
                    "title": title,
                    "summary": make_summary(title),
                    "source": source,
                    "link": link,
                    "ts": ts,
                    "sentiment": sentiment(title),
                })
            ok = True
            feed_ok[src] = True
        except Exception as ex:
            feed_ok[src] = False
            print("headline feed failed:", src, ex)
            continue
    return ok, dedupe_items(items, "title", 12), feed_ok


def fetch_trump(now_ts):
    try:
        root = ET.fromstring(get(TRUMP_FEED + "?limit=80"))
        out = []
        for it in root.iter("item"):
            post_type = (it.findtext(ARCHIVE_NS + "postType") or "original").strip().lower()
            if post_type and post_type != "original":
                continue
            text = strip_trump_media(clean(it.findtext("description")) or clean(it.findtext("title")))
            if "newsmax.com" in text.lower():
                continue
            try:
                ts = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
            except Exception:
                continue
            if now_ts - ts > 48 * 3600:
                continue
            tag = trump_tag(text)
            if not tag:
                continue
            link = it.findtext(TRUTH_NS + "originalUrl") or it.findtext("link") or ""
            out.append({
                "text": text[:280],
                "summary": make_summary(text),
                "source": "Truth Social",
                "link": link,
                "ts": ts,
                "sentiment": sentiment(text),
                "tag": tag,
            })
        return True, dedupe_items(out, "text", 5)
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
        kept = []
        for h in prev.get("headlines") or []:
            if us_market_story(h.get("title", ""), h.get("source", ""), h.get("link", "")):
                kept.append(h)
        out["headlines"] = dedupe_items(kept, "title", 12)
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
                post["source"] = "Truth Social"
                post["summary"] = post.get("summary") or make_summary(post.get("text", ""))
                kept.append(post)
        out["trump"] = dedupe_items(kept, "text", 5)
        print("Trump feed failed; keeping previous market-moving posts")
    if df is not None:
        out["big_move"] = big_move(df, out["headlines"])
    os.makedirs(DATA, exist_ok=True)
    with open(LIVE, "w") as f:
        json.dump(out, f, indent=1)
    return out
