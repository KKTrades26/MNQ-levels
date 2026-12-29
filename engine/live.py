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
from urllib.parse import urlparse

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
        "fear", "fears", "rate hike", "rate hikes", "hot inflation", "hotter", "tariff", "tariffs",
        "probe", "lawsuit", "sues", "cut guidance", "cuts forecast", "warns", "warning", "layoffs", "crash", "sink",
        "sinks", "slashes", "export controls", "restrictions", "sanctions", "shutdown", "default", "curb", "curbs"]
BULL_FIX = ["tariff relief", "tariffs paused", "pause tariffs", "tariffs lifted", "drops tariffs", "ends tariffs"]


RELIEF = re.compile(r"\b(paus|delay|lift|drop|end|suspend|scrap|cancel)\w* (the |new |all )?tariff")
YIELD_UP = re.compile(r"\b(yield|yields|treasury)\b.{0,40}\b(rise|rises|rising|rose|jump|jumps|climb|climbs|above|high)\b")
YIELD_UP_REV = re.compile(r"\b(rise|rises|rising|rose|jump|jumps|climb|climbs)\b.{0,40}\b(yield|yields|treasury)\b")
INFLATION_HOT = re.compile(r"\binflation\b.{0,40}\b(elevated|hot|hotter|rise|rises|rising|high|sticky|accelerat\w*)\b")
INFLATION_HOT_REV = re.compile(r"\b(elevated|hot|hotter|sticky|high)\b.{0,20}\binflation\b")
OIL_UP = re.compile(r"\b(oil|crude|brent|wti)\b.{0,48}\b(rise|rises|rising|rose|jump|jumps|surge|surges|soar|soars|climb|climbs|gain|gains|higher|rally|rallies)\b")
OIL_UP_REV = re.compile(r"\b(rise|rises|rising|rose|jump|jumps|surge|surges|soar|soars|climb|climbs|gain|gains|rally|rallies)\b.{0,48}\b(oil|crude|brent|wti)\b")
OIL_DOWN = re.compile(r"\b(oil|crude|brent|wti)\b.{0,48}\b(fall|falls|falling|fell|drop|drops|slide|slides|slump|slumps|sink|sinks|lower|plunge|plunges)\b")
OIL_DOWN_REV = re.compile(r"\b(fall|falls|falling|fell|drop|drops|slide|slides|slump|slumps|sink|sinks|lower|plunge|plunges)\b.{0,48}\b(oil|crude|brent|wti)\b")
MARKET_BAN = re.compile(r"\b(export ban|chip ban|flight ban|faa ban|trading ban|oil ban)\b")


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
    # Rising oil is usually a cost shock for Nasdaq / MNQ, even when the verb is "rise".
    if OIL_UP.search(t) or OIL_UP_REV.search(t):
        r += 2
        for w in ("rise", "rises", "rising", "jump", "jumps", "climb", "climbs", "gain", "gains", "rally", "rallies"):
            if " " + w + " " in t:
                b = max(0, b - 1)
    if OIL_DOWN.search(t) or OIL_DOWN_REV.search(t):
        b += 2
        for w in ("fall", "falls", "drop", "drops", "slide", "slides"):
            if " " + w + " " in t:
                r = max(0, r - 1)
    if MARKET_BAN.search(t):
        r += 1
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
    "oil", "opec", "chip", "chips", "semiconductor", "interest expense", "interest rate",
]
TRUMP_NOISE = [
    "accomplishments", "legal victory", "defamation", "new york times", "nyt",
    "kennedy center", "watch it", "great show", "fake news media",
]
TRUMP_OFFTOPIC = [
    "welfare", "immigrant", "immigrants", "immigration", "somali", "somalia",
    "remittance", "remittances", "scammer", "scammers", "money transfers",
]
TRUMP_MARKET_CORE = [
    "tariff", "tariffs", "fed", "federal reserve", "powell", "interest rate", "interest rates",
    "interest expense", "rate cut", "rate hike", "nasdaq", "stocks", "treasury", "yield",
    "oil", "opec", "china", "chip", "chips", "export control", "export controls",
    "cuba", "iran", "israel", "russia", "ukraine", "taiwan", "war", "missile", "nuclear",
    "nvidia", "shutdown", "sanction", "sanctions",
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
    if any(k in blob for k in TRUMP_OFFTOPIC) and not any(
        re.search(r"\b" + re.escape(k) + r"\b", blob) if " " not in k else k in blob
        for k in TRUMP_MARKET_CORE
    ):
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
PRIMARY_FEEDS = {
    "CNBC", "CNBC Economy", "CNBC Politics", "MarketWatch", "NPR", "BBC",
    "New York Times", "Federal Reserve", "Forex Factory", "Truth Social",
}
RELIABLE_SOURCES = (
    "cnbc", "marketwatch", "npr", "bbc", "new york times", "nyt", "federal reserve",
    "reuters", "bloomberg", "associated press", "ap news", "ap", "abc news", "cbs news",
    "nbc news", "cnn", "wall street journal", "wsj", "financial times", "ft",
    "yahoo finance", "politico", "axios", "washington post", "fox business",
    "barron's", "barrons", "the economist", "economist", "nikkei", "dow jones",
    "the hill", "semafor", "kitco", "pbs", "npr news",
)
HOST_SOURCES = (
    ("cnbc.com", "CNBC"),
    ("marketwatch.com", "MarketWatch"),
    ("npr.org", "NPR"),
    ("bbc.co.uk", "BBC"),
    ("bbc.com", "BBC"),
    ("nytimes.com", "New York Times"),
    ("federalreserve.gov", "Federal Reserve"),
    ("reuters.com", "Reuters"),
    ("bloomberg.com", "Bloomberg"),
    ("apnews.com", "Associated Press"),
    ("wsj.com", "WSJ"),
    ("ft.com", "Financial Times"),
    ("abcnews.go.com", "ABC News"),
    ("abcnews.com", "ABC News"),
)
LOW_RELEVANCE = (
    "mining co", "canadian mining", "cobalt industry", "seeks control of",
    "firm sells", "global stocks",
)
SUMMARY_LIMIT = 120
SUMMARY_STOP = {
    "a", "an", "the", "of", "to", "in", "on", "for", "and", "or", "as", "at", "by",
    "from", "with", "is", "are", "was", "were", "be", "been", "being", "that", "this",
    "it", "its", "their", "they", "he", "she", "his", "her", "our", "we", "you", "i",
    "me", "my", "not", "no", "than", "then", "so", "if", "but", "about", "into",
    "over", "after", "before", "up", "down", "out", "off", "just", "more", "most",
    "will", "would", "can", "could", "may", "might", "has", "have", "had", "do",
    "does", "did", "says", "said", "say", "who", "what", "why", "how", "when",
    "where", "which", "also", "via", "per",
}
KEY_SHORT = {
    "us", "uk", "eu", "un", "ai", "fed", "oil", "gdp", "cpi", "pce", "sec", "fda",
    "doj", "imf", "ecb", "opec", "wto", "faa",
}
SOURCE_ALIASES = {
    "fed": ("fed", "federal", "reserve"),
    "us": ("us", "usa", "u.s", "united"),
}


def hook_hit(text, hook):
    low = " " + (text or "").lower() + " "
    if " " in hook or "." in hook or "&" in hook:
        return hook in low
    return re.search(r"\b" + re.escape(hook) + r"\b", low) is not None


def clean_source_name(name):
    n = re.sub(r"\s+", " ", name or "").strip()
    n = re.split(r"\s+-\s+", n)[0].strip()
    return n


def sane_source(name):
    n = clean_source_name(name)
    if not n or len(n) < 2 or len(n) > 42:
        return False
    low = n.lower()
    if n.endswith("?") or n[:1].islower():
        return False
    if re.match(r"(what|why|how|who|when|where|which)\b", low):
        return False
    if any(j in low for j in GOOGLE_SRC_JUNK):
        return False
    if low in ("google news", "news", "unknown"):
        return False
    return True


def link_host(link):
    try:
        host = (urlparse(link or "").hostname or "").lower()
    except Exception:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def host_matches(host, domain):
    host = (host or "").lower()
    domain = (domain or "").lower()
    return bool(host and domain and (host == domain or host.endswith("." + domain)))


def source_from_link(link):
    host = link_host(link)
    for domain, name in HOST_SOURCES:
        if host_matches(host, domain):
            return name
    return ""


def source_name_reliable(source):
    """Match publisher names exactly or as whole words. Never scan the URL for short tokens."""
    low = clean_source_name(source).lower()
    if not low:
        return False
    if clean_source_name(source) in PRIMARY_FEEDS or low in {name.lower() for name in PRIMARY_FEEDS}:
        return True
    for name in RELIABLE_SOURCES:
        if low == name:
            return True
        if re.search(r"(^|[^a-z0-9])" + re.escape(name) + r"([^a-z0-9]|$)", low):
            return True
    return False


def reliable_source(source="", link=""):
    if source_name_reliable(source):
        return True
    return bool(source_from_link(link))


def split_google_source(title, default):
    text = (title or "").strip()
    parts = [p.strip() for p in text.split(" - ") if p.strip()]
    while len(parts) > 1 and (
        len(parts[-1]) > 42
        or any(j in parts[-1].lower() for j in GOOGLE_SRC_JUNK)
        or parts[-1].lower().startswith("http")
        or not sane_source(parts[-1])
    ):
        parts.pop()
    if len(parts) > 1 and sane_source(parts[-1]):
        return " - ".join(parts[:-1]), clean_source_name(parts[-1])
    return text, default


def parse_feed_item(item, default_src):
    """Use the RSS <source> tag when present. Never treat a BBC clause as a publisher."""
    raw_title = clean(item.findtext("title"))
    link = item.findtext("link") or ""
    tagged = ""
    source_el = item.find("source")
    if source_el is not None:
        tagged = clean_source_name(source_el.text or "")
    if default_src == "Google News":
        title, split_src = split_google_source(raw_title, default_src)
        source = tagged or split_src
        if not sane_source(source):
            source = source_from_link(link) or default_src
            title = raw_title
        return title, clean_source_name(source) or default_src, link
    source = source_from_link(link) or default_src
    return raw_title, source, link


def repair_cached_source(title, source, link, default=""):
    title = (title or "").strip()
    source = clean_source_name(source)
    if sane_source(source) and reliable_source(source, link):
        return title, source
    fixed = source_from_link(link) or (default if sane_source(default) else "")
    if not fixed and sane_source(source):
        fixed = source
    return title, fixed or source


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
    if "cuba" in low and any(w in low for w in (
        "struck", "strike", "strikes", "attack", "attacks", "attacked",
        "threat", "drone", "drones", "weapons", "flight", "flights", "faa",
    )):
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


def low_relevance_story(title):
    low = " " + _plain_punct(title).lower() + " "
    if any(p in low for p in LOW_RELEVANCE):
        return True
    if "mining" in low and any(w in low for w in ("cuba", "cobalt", "stake")):
        return True
    return False


def us_market_story(title, source="", link=""):
    if opinion_source(source, link, title):
        return False
    if source and not reliable_source(source, link):
        return False
    if low_relevance_story(title):
        return False
    low = " " + _plain_punct(title).lower() + " "
    if any(p in low for p in DROP_HEADLINE):
        return False
    if clickbait_headline(title) and not hard_reported_news(title):
        return False
    if any(p in low for p in FOREIGN_ONLY) and not any(hook_hit(title, h) for h in ("fed", "u.s.", "trump", "nasdaq", "cuba", "china")):
        return False
    return any(hook_hit(title, h) for h in STRONG_HOOKS)


def _norm_news(text):
    t = _plain_punct(text or "").lower()
    t = t.replace("u.s.", "us").replace("u.s", "us")
    return t


def _stem_word(word):
    w = (word or "").lower().strip("'")
    for suf in ("ingly", "edly", "ing", "ed", "es", "s"):
        if len(w) > 5 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def content_words(text):
    words = re.findall(r"[a-z0-9']+", _norm_news(text))
    out = []
    for raw in words:
        w = raw.strip("'")
        if not w or w in SUMMARY_STOP:
            continue
        if len(w) < 3 and w not in KEY_SHORT:
            continue
        out.append(_stem_word(w) if w not in KEY_SHORT else w)
    return out


def summary_invents_facts(summary, source):
    """True when the summary adds key nouns/verbs that are not in the source text."""
    src_words = set(content_words(source))
    src_raw = set(re.findall(r"[a-z0-9']+", _norm_news(source)))
    src_blob = " " + _norm_news(source) + " "
    missing = []
    for word in content_words(summary):
        aliases = SOURCE_ALIASES.get(word, (word,))
        if any(
            a in src_words
            or a in src_raw
            or re.search(r"\b" + re.escape(a) + r"\b", src_blob)
            for a in aliases
        ):
            continue
        if any(
            (len(s) >= 4 and len(word) >= 4 and (s.startswith(word) or word.startswith(s)))
            for s in src_words
        ):
            continue
        missing.append(word)
    return missing


def summary_quality_problems(summary, source, source_name=""):
    problems = []
    text = (summary or "").strip()
    if not text:
        problems.append("empty summary")
    if text.endswith("…") or text.endswith("...") or "…" in text:
        problems.append("trailing ellipsis")
    if source_name and not sane_source(source_name):
        problems.append("bad source label")
    invented = summary_invents_facts(text, source)
    if invented:
        problems.append("invented words: " + ", ".join(invented[:6]))
    return problems


def _clean_summary_source(text):
    t = strip_trump_media(_plain_punct(text or ""))
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s*[:\-]\s*Live updates?\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s+Live updates?\.?$", "", t, flags=re.I).strip(" -:,")
    t = re.sub(r"\s+[—-]\s+what .+\?$", "", t, flags=re.I).strip()
    t = re.sub(r"^(how|why)\s+(?!(has|have|is|are|was|were|did|do|does|can|could)\b)", "", t, flags=re.I).strip()
    t = re.sub(r":\s+(how|why)\s+", ": ", t, flags=re.I).strip()
    if t:
        t = t[0].upper() + t[1:]
    t = re.sub(r"\s+President DJT\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s+President DONALD J\. TRUMP\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"^A STATEMENT FROM THE PRESIDENT OF THE UNITED STATES\s*", "", t, flags=re.I).strip()
    return t


def _first_sentence(text):
    for m in re.finditer(r"[.!?][\"']?(?:\s+|$)", text or ""):
        chunk = text[: m.end()].strip()
        last = (chunk.rstrip("\"'").split() or [""])[-1]
        if re.search(r"(?:U\.S|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Mr|Mrs|Ms|Dr|Inc|Ltd|vs)\.$", last, re.I):
            continue
        if chunk.rstrip("\"'").endswith("U.S."):
            continue
        return chunk
    return (text or "").strip()


def _trim_clause(text, limit=SUMMARY_LIMIT):
    t = (text or "").strip()
    sentence = _first_sentence(t)
    if sentence and 24 <= len(sentence) <= max(limit, 140):
        t = sentence
    seps = [", following "]
    if len(t) > 88:
        seps.extend([", after ", " after ", ", amid ", " as ", " because ", " while ", "; "])
    if len(t) > limit:
        seps.extend([" to ", " which ", " that "])
    for sep in seps:
        idx = t.lower().find(sep)
        if idx >= 24:
            left = t[:idx].strip(" ,;:-")
            if 24 <= len(left) <= max(limit, 140):
                t = left
                break
    if len(t) <= max(limit, 140) and (t == sentence or len(t) <= limit or "Cuba" in t or "Fed" in t):
        return t.rstrip(" ,;:-")
    if len(t) <= limit:
        return t.rstrip(" ,;:-")
    cut = t[:limit]
    if "," in cut:
        left = cut.rsplit(",", 1)[0].strip(" ,;:-")
        if len(left) >= 40:
            return left
    left = cut.rsplit(" ", 1)[0].strip(" ,;:-")
    left = re.sub(r"\b\w+'s$", "", left).strip(" ,;:-")
    return left or t[:limit].strip()


def plain_summary(text):
    """Faithful short line. Never invents a topic that is not in the source."""
    cleaned = _clean_summary_source(text)
    short = _trim_clause(cleaned)
    short = short.replace("…", "").replace("...", "").strip(" ,;:-")
    if not short:
        short = cleaned[:SUMMARY_LIMIT].rsplit(" ", 1)[0].strip()
    if summary_invents_facts(short, text):
        fallback = _trim_clause(_clean_summary_source(text), SUMMARY_LIMIT)
        return fallback.replace("…", "").replace("...", "").strip(" ,;:-")
    return short


def workers_ai_summary(text):
    """Optional free-tier Cloudflare Workers AI rewrite. Returns None on any failure."""
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = (os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CLOUDFLARE_AI_TOKEN") or "").strip()
    if not account or not token or not text:
        return None
    body = json.dumps({
        "messages": [
            {"role": "system", "content": (
                "Rewrite the news in one short plain English sentence a teen understands. "
                "Use only facts that are in the text. Do not add places, people, or actions. "
                "No hype. No ellipsis. Max 16 words."
            )},
            {"role": "user", "content": text[:700]},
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
        out = out.replace("…", "").replace("...", "").strip()
        if 8 <= len(out) <= 120 and not summary_quality_problems(out, text):
            return out
    except Exception as ex:
        print("Workers AI summary skipped:", ex)
    return None


def make_summary(text):
    try:
        ai = workers_ai_summary(text)
        if ai and not summary_quality_problems(ai, text):
            return ai
        return plain_summary(text) or _clean_summary_source(text)[:SUMMARY_LIMIT]
    except Exception as ex:
        print("summary fallback:", ex)
        return _clean_summary_source(text)[:SUMMARY_LIMIT]


def polish_headline(item):
    item = dict(item or {})
    title, source = repair_cached_source(item.get("title", ""), item.get("source", ""), item.get("link", ""))
    item["title"] = title
    item["source"] = source
    item["summary"] = make_summary(title)
    item["sentiment"] = sentiment(title)
    return item


def polish_trump(item):
    item = dict(item or {})
    text = strip_trump_media(item.get("full_text") or item.get("text") or "")
    item["full_text"] = text
    item["text"] = text[:280]
    item["source"] = "Truth Social"
    item["summary"] = make_summary(text)
    item["sentiment"] = sentiment(text)
    tag = trump_tag(text)
    if tag:
        item["tag"] = tag
    return item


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
                title, source, link = parse_feed_item(it, src)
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
                "full_text": text,
                "summary": make_summary(text),
                "source": "Truth Social",
                "link": link,
                "ts": ts,
                "sentiment": sentiment(text),
                "tag": tag,
            })
        polished = []
        for post in dedupe_items(out, "text", 8):
            tag = trump_tag(post.get("full_text") or post.get("text") or "")
            if not tag:
                continue
            post = polish_trump(post)
            post["tag"] = tag
            polished.append(post)
        return True, polished[:5]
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
        out["headlines"] = [polish_headline(h) for h in heads if us_market_story(h.get("title", ""), h.get("source", ""), h.get("link", ""))]
        out["headlines"] = dedupe_items(out["headlines"], "title", 12)
    else:
        kept = []
        for h in prev.get("headlines") or []:
            h = polish_headline(h)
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
            post = polish_trump(post)
            tag = trump_tag(post.get("full_text") or post.get("text") or "")
            if tag:
                post["tag"] = tag
                kept.append(post)
        out["trump"] = dedupe_items(kept, "text", 5)
        print("Trump feed failed; keeping previous market-moving posts")
    out["summary_v"] = 2
    if df is not None:
        out["big_move"] = big_move(df, out["headlines"])
    os.makedirs(DATA, exist_ok=True)
    with open(LIVE, "w") as f:
        json.dump(out, f, indent=1)
    return out
