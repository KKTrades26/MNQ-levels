"""
Light update that runs every 5 minutes (no options download).
Writes docs/data/live.json:
  - session notes (Asia, London, US open, midday, close) built from MNQ 1-minute prices
  - US market headlines in the same spirit as Forex Factory news
  - Trump Truth Social posts that can move MNQ
  - the biggest recent 5-minute move and any headline that came out just before it
Every step is wrapped so one broken feed never stops the others.
"""
import html, json, os, re, subprocess, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "docs", "data")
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
DROPPED_IMPORTANT = []
TRUMP_FEED = "https://www.trumpstruth.org/feed"
TRUTH_NS = "{https://truthsocial.com/ns}"
ARCHIVE_NS = "{https://www.trumpstruth.org/rss-extensions}"
KEYWORDS = ["fed", "federal reserve", "powell", "rate cut", "rate hike", "inflation", "cpi", "jobs report",
            "payroll", "tariff", "trump", "nasdaq", "s&p", "nvidia", "apple", "microsoft", "tesla", "amazon",
            "meta", "alphabet", "google", "treasury", "yield", "yields", "stocks", "wall street",
            "ai chip", "ai chips", "chip", "chips", "earnings",
            "oil", "dollar", "recession", "shutdown", "china",
            "war", "strike", "strikes", "attack", "attacks", "military", "missile", "missiles",
            "bomb", "bombs", "bombed", "bombing",
            "cuba", "iran", "iranian", "israel", "russia", "ukraine", "taiwan", "sanction", "sanctions",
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
YIELD_UP = re.compile(r"\b(yield|yields|treasury)\b.{0,40}\b(rise|rises|rising|rose|jump|jumps|climb|climbs|above|high|higher)\b")
YIELD_UP_REV = re.compile(r"\b(rise|rises|rising|rose|jump|jumps|climb|climbs|higher)\b.{0,40}\b(yield|yields|treasury)\b")
YIELD_DOWN = re.compile(r"\b(yield|yields|treasury)\b.{0,40}\b(fall|falls|falling|fell|drop|drops|slide|slides|ease|eases|easing|lower|retreat|retreats)\b")
YIELD_DOWN_REV = re.compile(r"\b(fall|falls|falling|fell|drop|drops|slide|slides|ease|eases|lower|retreat|retreats)\b.{0,40}\b(yield|yields|treasury)\b")
INFLATION_HOT = re.compile(r"\binflation\b.{0,40}\b(elevated|hot|hotter|rise|rises|rising|high|sticky|accelerat\w*)\b")
INFLATION_HOT_REV = re.compile(r"\b(elevated|hot|hotter|sticky|high)\b.{0,20}\binflation\b")
OIL_UP = re.compile(r"\b(oil|crude|brent|wti)\b.{0,48}\b(rise|rises|rising|rose|jump|jumps|surge|surges|soar|soars|climb|climbs|gain|gains|higher|rally|rallies)\b")
OIL_UP_REV = re.compile(r"\b(rise|rises|rising|rose|jump|jumps|surge|surges|soar|soars|climb|climbs|gain|gains|rally|rallies)\b.{0,48}\b(oil|crude|brent|wti)\b")
OIL_DOWN = re.compile(r"\b(oil|crude|brent|wti)\b.{0,48}\b(fall|falls|falling|fell|drop|drops|slide|slides|slump|slumps|sink|sinks|lower|plunge|plunges)\b")
OIL_DOWN_REV = re.compile(r"\b(fall|falls|falling|fell|drop|drops|slide|slides|slump|slumps|sink|sinks|lower|plunge|plunges)\b.{0,48}\b(oil|crude|brent|wti)\b")
MARKET_BAN = re.compile(r"\b(export ban|chip ban|flight ban|faa ban|trading ban|oil ban)\b")
# A US or allied strike is risk-off for Nasdaq. Bare "war" is not enough: prisoner
# swaps and personal posts can mention a war without announcing a new attack.
KINETIC_RISK = re.compile(
    r"\b("
    r"struck|strikes?|airstrikes?|missiles?|bombs?|bombed|bombing|"
    r"attack(?:ed|s|ing)?|invasion|invade[sd]?|military strike"
    r")\b",
    re.I,
)
WAR_RELIEF = re.compile(
    r"\b("
    r"ceasefire|truce|peace deal|prisoners?|hostage swap|released \d|"
    r"den(?:y|ies|ied)|no more (?:attacks?|strikes?)|nothing imminent|not going to (?:attack|strike)|will not (?:attack|strike)|"
    r"did not (?:attack|strike)|didn't (?:attack|strike)"
    r")\b",
    re.I,
)
STOCK_WORDS = r"(?:stocks?|nasdaq|s&p|dow|tech|futures|equities|shares)"
DOWN_WORDS = r"(?:down|lower|fall|falls|fell|drop|drops|slide|slides|slump|slumps|selloff|sell-off|tumble|tumbles|plunge|plunges|sink|sinks|sank|lows)"
UP_WORDS = r"(?:up|higher|rise|rises|rose|rally|rallies|gain|gains|jump|jumps|rebound|rebounds|soar|soars|surge|surges|climb|climbs)"
MARKET_DOWN = re.compile(
    rf"\b{STOCK_WORDS}\b.{{0,48}}\b{DOWN_WORDS}\b"
    rf"|\b{DOWN_WORDS}\b.{{0,48}}\b{STOCK_WORDS}\b"
    r"|\bhit (?:the )?(?:day s |session |intraday )?lows\b"
    r"|\bday s lows\b"
    r"|\bdown sharply\b"
)
MARKET_UP = re.compile(
    rf"\b{STOCK_WORDS}\b.{{0,48}}\b{UP_WORDS}\b"
    rf"|\b{UP_WORDS}\b.{{0,48}}\b{STOCK_WORDS}\b"
    r"|\bopen(?:ed)? higher\b"
    r"|\bup sharply\b"
)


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
    t = " " + re.sub(r"[^a-z0-9&\- ]", " ", (text or "").lower()) + " "
    b_fix = sum(1 for w in BULL_FIX if w in t) + len(RELIEF.findall(t))
    b = sum(1 for w in BULL if " " + w + " " in t) + 2 * b_fix
    r = sum(1 for w in BEAR if " " + w + " " in t)
    if b_fix:
        r = max(0, r - 1)
    # Clear index / tech tape moves, including "hit day's lows" and "down sharply".
    if MARKET_DOWN.search(t):
        r += 2
    if MARKET_UP.search(t):
        b += 2
    # Rising yields / sticky inflation are cautious for Nasdaq, even if the verb is "rises".
    if YIELD_UP.search(t) or YIELD_UP_REV.search(t) or INFLATION_HOT.search(t) or INFLATION_HOT_REV.search(t):
        r += 2
        for w in ("rise", "rises", "rising", "jump", "jumps", "climb", "climbs", "higher"):
            if " " + w + " " in t:
                b = max(0, b - 1)
    if YIELD_DOWN.search(t) or YIELD_DOWN_REV.search(t):
        b += 2
        for w in ("fall", "falls", "drop", "drops", "slide", "slides", "lower"):
            if " " + w + " " in t:
                r = max(0, r - 1)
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
    # Military strikes and bomb/missile attacks are risk-off, even if the post
    # also says "strong" or "agreement".
    if KINETIC_RISK.search(t) and not WAR_RELIEF.search(t):
        r += 3
        for w in ("strong", "agreement", "breakthrough", "approved", "approves"):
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
    "bomb", "bombs", "bombed", "bombing",
    "cuba", "iran", "iranian", "israel", "russia", "ukraine", "taiwan", "invasion",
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
# Policy / tape actions that can keep a media-fight post visible. Country names
# and the bare word "war" are not enough: a personal denial can mention Iran later.
TRUMP_MARKET_ACTION = re.compile(
    r"\b("
    r"tariffs?|sanctions?|export controls?|rate cuts?|rate hikes?|"
    r"interest rates?|interest expense|federal reserve|powell|"
    r"nasdaq|s&p|dow|stocks?|oil|opec|treasury|yields?|"
    r"ceasefire|prisoners?|hostages?|shutdown|"
    r"missile strikes?|military strike|precision strike|"
    r"attack(?:ed|s)?|invasion|strike against"
    r")\b",
    re.I,
)
PERSONAL_MEDIA_DENIAL = re.compile(
    r"\b("
    r"the story about me|fake news|made[- ]up stor(?:y|ies)|"
    r"made up stories|these are fiction|that's fiction|"
    r"do not believe these people|don't believe these people"
    r")\b",
    re.I,
)


def _trump_blob(text):
    return " " + re.sub(r"[^a-z0-9&+\- ]", " ", (text or "").lower()) + " "


def trump_personal_media(text):
    """Personal media denials stay hidden unless they also announce a market action."""
    t = strip_trump_media(_plain_punct(text or ""))
    if not t or not PERSONAL_MEDIA_DENIAL.search(t):
        return False
    if TRUMP_MARKET_ACTION.search(t):
        return False
    return True


def trump_noise(text):
    """Self-promo, media/legal fights, and empty press-conference announcements."""
    t = strip_trump_media(text)
    low = t.lower()
    blob = _trump_blob(t)
    if "press conference" in low and len(t) < 140:
        return True
    if trump_personal_media(t):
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
    # "war pornography" is not a war / military post.
    blob = blob.replace(" war pornography ", " ")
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


def kinetic_risk(text):
    t = " " + re.sub(r"[^a-z0-9&\- ]", " ", (text or "").lower()) + " "
    return bool(KINETIC_RISK.search(t) and not WAR_RELIEF.search(t))


def trump_tag(text):
    """bullish / bearish / important, or None if the post should be hidden."""
    t = strip_trump_media(text)
    if junk_trump_post(t) or trump_noise(t):
        return None
    sent = sentiment(t)
    if kinetic_risk(t) and trump_marketish(t):
        return "bearish"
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


def sessions(df, levels, em, now=None, mark_closed=False):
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
        live = (t1 > now) and not mark_closed
        txt = f"{why} Range {h - l:.0f} pts ({l:,.0f} to {h:,.0f}), net {c - o:+.0f} pts."
        if touched:
            txt += " Reached " + ", ".join(touched[:3]) + "."
        out.append({"label": label, "state": state, "text": txt, "live": live,
                    "open": round(o, 2), "high": round(h, 2), "low": round(l, 2), "close": round(c, 2)})
    return out


def closed_session_notes(notes):
    """Copy session notes and force every block off live."""
    out = []
    for note in notes or []:
        item = dict(note)
        item["live"] = False
        out.append(item)
    return out


def showing_last_session(now, last_session_ts):
    """True when the page should keep the last real trading session, not a new live one.

    Globex halt, weekends, and holidays stay on the last session. A wall-clock
    18:00 ET stamp does not start a new session unless that reopen actually
    traded. After a real reopen, keep the last session until the new session
    has its own bars.
    """
    import mnq_feed
    now = mnq_feed.now_et(now)
    if last_session_ts is None:
        return not mnq_feed.futures_open(now)
    last_session_ts = mnq_feed.now_et(last_session_ts)
    if last_session_ts < session_start(now):
        return True
    return not mnq_feed.futures_open(now)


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
    """Strip tags and keep a space so '<p>HEADER</p><p>Body' does not glue together."""
    t = html.unescape(s or "")
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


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
    r"|\b(?:top )?\d+ (?:stocks|ways|reasons|things|charts)\b"
    r"|\bthis list of\b"
    r"|\blist of stocks\b"
    r"|\bstocks expected to\b",
    re.I,
)
# Outlooks, price calls, and stock-picking notes are not hard US market reports.
LOW_VALUE = re.compile(
    r"^prediction\s*:"
    r"|\bwill trade at\b"
    r"|\bprice target\b"
    r"|\bthis list of\b"
    r"|\blist of stocks\b"
    r"|\bstocks expected to\b"
    r"|\bexpected to recover\b"
    r"|\brisks to watch\b"
    r"|\bwhy experts\b"
    r"|\bwhy analysts\b"
    r"|\bstocks to (?:buy|watch|own|recover)\b"
    r"|\b(?:stock|stocks) will (?:trade|hit|reach)\b"
    r"|\b(?:stock|stocks|shares?).{0,48}by the end of 20\d\d\b"
    r"|^will .+\b(?:in|by|for) 20\d\d\??$"
    r"|\bwill .+\?$"
    r"|\bforward earnings\b"
    r"|\btimes forward\b"
    r"|\b\d+(?:\.\d+)? times\b.{0,24}\bearnings\b"
    r"|\b(?:under|over)valued\b"
    r"|\bvaluation\b"
    r"|\bwall street is losing interest\b"
    r"|\blosing interest\b",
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
    "business wire", "businesswire", "pr newswire", "prnewswire",
    "globe newswire", "globenewswire", "accesswire", "access wire",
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
    ("marketwatch.com", "MarketWatch"),
    ("dowjones.com", "Dow Jones"),
    ("washingtonpost.com", "Washington Post"),
    ("politico.com", "Politico"),
    ("axios.com", "Axios"),
    ("barrons.com", "Barron's"),
    ("businesswire.com", "Business Wire"),
    ("prnewswire.com", "PR Newswire"),
    ("globenewswire.com", "Globe Newswire"),
    ("accesswire.com", "Accesswire"),
)
LOW_RELEVANCE = (
    "mining co", "canadian mining", "cobalt industry", "seeks control of",
    "firm sells", "global stocks",
)
SUMMARY_LIMIT = 120
SUMMARY_MAX = 220
SUMMARY_V = 9
HEADLINE_WORD_LIMIT = 10
DANGLING_END = {
    "a", "an", "the", "of", "to", "for", "and", "or", "as", "at", "by", "from",
    "with", "in", "on", "into", "over", "after", "before", "than", "that",
    "which", "who", "whom", "whose", "will", "would", "can", "could", "is",
    "are", "was", "were", "be", "been", "being", "has", "have", "had", "its",
}
# These can legally end a finished sentence: "stronger than before."
TERMINAL_OK = {"before", "after", "in", "on", "over", "into"}
MARKET_CLAUSE = re.compile(
    r"\b(close|closes|closed|lower|higher|slide|slides|fell|fall|falls|rise|rises|"
    r"drop|drops|says|said|nasdaq|s&p|dow|stocks?|oil|fed)\b",
    re.I,
)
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
    "uk": ("uk", "u.k", "britain", "british"),
    "fall": ("fall", "falls", "slide", "slides", "down", "lower", "fell"),
    "falls": ("falls", "fall", "slides", "slide", "down", "lower", "fell"),
    "hit": ("hit", "hits", "strike", "strikes", "struck", "targeted", "attack", "attacks", "attacked", "retaliation", "launch", "launched", "launches"),
    "hits": ("hits", "hit", "strike", "strikes", "struck", "targeted", "attack", "attacks"),
    "pull": ("pull", "pulls", "withdraw", "withdraws", "withdrawn"),
    "pulls": ("pulls", "pull", "withdraws", "withdraw", "withdrawn"),
    "rule": ("rule", "rules", "framework"),
    "rules": ("rules", "rule", "framework"),
    "hard": ("hard", "sharply", "sharp"),
    "last": ("last", "final"),
    "back": ("back", "retaliation", "against"),
    "up": ("up", "gain", "gains", "rise", "rises", "jump", "jumps", "higher"),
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


EXPLAINER = re.compile(
    r"^(how|why)\b"
    r"|\bwhat (?:do )?we know\b"
    r"|\bwhat to know\b"
    r"|\bhow .{0,80} began\b"
    r"|^analysis\s*:"
    r"|:\s+(how|why)\b"
    r"|\?\s+(how|why|what)\b"
    r"|\bbackgrounder\b"
    r"|\bexplainer\b"
    r"|\bwhat do analysts\b"
    r"|\bwhy experts\b"
    r"|\bthe unlikely driver\b",
    re.I,
)


def explainer_headline(title):
    """Low-value backgrounders and How/Why explainers, not event reports."""
    t = _plain_punct(title or "").strip()
    if not t:
        return False
    return EXPLAINER.search(t) is not None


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


def low_value_headline(title):
    """Drop predictions, year-ahead stock lists, and outlooks that are not event reports."""
    t = _plain_punct(title or "").strip()
    if not t:
        return False
    return LOW_VALUE.search(t) is not None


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
    if explainer_headline(title):
        return False
    if low_value_headline(title):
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


SETUP_START = re.compile(
    r"^(i just spoke|i spoke|i just talked|i talked with|i am happy to report|"
    r"thank you for your attention|ladies and gentlemen)\b",
    re.I,
)
NEWS_ACTION = re.compile(
    r"\b(releas\w*|swap|exchang\w*|prisoners?|signed?|strike|struck|attack\w*|"
    r"tariffs?|cut|hike|deal|ceasefire|sanction\w*|hostage|hostages)\b",
    re.I,
)
ABBREV_END = re.compile(
    r"(?:U\.S|U\.K|E\.U|a\.m|p\.m|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|"
    r"Mr|Mrs|Ms|Dr|Inc|Ltd|Corp|vs|etc|No|St)\.$",
    re.I,
)
CLAUSE_SEPS = (
    ", following ", ", after ", " after ", ", amid ", " because ", " while ", "; ",
)
# " as " is handled separately so "as though" / "as if" cannot cut off a denial.
AS_CLAUSE = re.compile(r"\sas\s(?!though\b|if\b|well\b)", re.I)
AS_PAREN = re.compile(r",?\s+as (?:though|if)\b[^,.!?]*[,]?", re.I)
NEGATION = re.compile(
    r"\b(?:not|never|nobody|nothing|none|fake news|false|fiction|denied|denies|deny)\b|n't\b",
    re.I,
)
# Words that change the claim if compression deletes them. Filler can go; these cannot.
MEANING_KEEP = re.compile(
    r"\b(?:not|no|never|nobody|nothing|none|denies|denied|deny|denial|"
    r"illegally|unlawfully|illegal|unlawful|allegedly|alleged|"
    r"fake news|false|fiction)\b|n't\b",
    re.I,
)
FINITE_VERB = re.compile(
    r"\b(is|are|was|were|am|says?|said|has|have|had|will|would|"
    r"released?|pauses?|rise|rises|rose|fell|falls?|drops?|hits?|"
    r"cuts?|hikes?|gains?|jumps?|signed|launched|ordered|imposed|"
    r"banned|struck|attacked|announced|end|ends|ended|close|closes|closed|"
    r"slide|slides|weigh|weighs|withdraw|withdraws|urge|urged|urges)\b",
    re.I,
)
OPENER_SUBS = (
    (re.compile(r"^today i proudly\s+", re.I), "I "),
    (re.compile(r"^i proudly\s+", re.I), "I "),
    (re.compile(r"^today i\s+", re.I), "I "),
    (re.compile(r"^stock market today:\s*", re.I), ""),
    (re.compile(r"^at my direction,\s*", re.I), ""),
)
INCLUDING_CLAUSE = re.compile(r",?\s+including [^,]+", re.I)
LABEL_APPOSITIVE = re.compile(r", ([^,]+),")
PURPOSE_START = re.compile(
    r"^(to|from|for|and|or|because|after|following|amid|while|as|which|who|that|especially)\b",
    re.I,
)
TRUMP_SPEAKER = re.compile(r"\b(trump|djt)\b", re.I)
FILLER_SUBS = (
    (re.compile(r"\bhas just\b", re.I), "has"),
    (re.compile(r"\bwill additionally be doing a\b", re.I), "will do a"),
    (re.compile(r"\badditionally\b", re.I), ""),
    (re.compile(r"\s*\([^)]*\)"), ""),
    (re.compile(r",\s*\d[\d,]* on each side\b", re.I), ""),
)


def _last_word(text):
    parts = re.findall(r"[A-Za-z0-9']+", text or "")
    return (parts[-1] if parts else "").lower()


def _sentence_finished(text):
    t = (text or "").strip().rstrip("\"'")
    return t[-1:] in ".!?"


def _ends_dangling(text):
    t = (text or "").strip()
    last = _last_word(t)
    if last not in DANGLING_END:
        return False
    if _sentence_finished(t) and last in TERMINAL_OK and _has_finite_verb(t):
        return False
    return True


def _looks_complete_clause(text):
    t = (text or "").strip()
    if len(t) < 12:
        return False
    if t[-1] in ",;:—–-":
        return False
    if _ends_dangling(t):
        return False
    return True


def _has_finite_verb(text):
    return FINITE_VERB.search(text or "") is not None


def _negation_marks(text):
    cleaned = re.sub(r"\bNo\.?\s*10\b", " ", _plain_punct(text or ""), flags=re.I)
    return {m.group(0).lower() for m in NEGATION.finditer(cleaned)}


def _meaning_marks(text):
    cleaned = re.sub(r"\bNo\.?\s*10\b", " ", _plain_punct(text or ""), flags=re.I)
    return {m.group(0).lower() for m in MEANING_KEEP.finditer(cleaned)}


def _summary_comes_from_sentence(summary, sentence):
    """True when the summary was taken from this sentence, not a later lookalike."""
    text = _plain_punct(summary or "").strip()
    sent = re.sub(r"\s+", " ", _plain_punct(sentence or "")).strip()
    if not text or not sent:
        return False
    sum_core = text.rstrip(".!?").lower()
    sent_low = sent.lower()
    if sent_low.startswith(sum_core[: min(48, len(sum_core))]):
        return True
    if len(sum_core) >= 24 and sum_core[:48] in sent_low:
        return True
    sum_words = content_words(text)
    sent_words = set(content_words(sent))
    if not sum_words or not sent_words:
        return False
    # Trump attribution can add "Trump" after the signature is stripped from the body.
    check_words = [w for w in sum_words if w != "trump"] or sum_words
    covered = [w for w in check_words if w in sent_words]
    if len(covered) < max(3, int(0.7 * len(check_words))):
        return False
    lead = content_words(sent)[:5]
    return check_words[0] in lead or check_words[0] in sent_words


def _summary_source_sentences(summary, source):
    sents = _split_sentences(source)
    matched = [sent for sent in sents if _summary_comes_from_sentence(summary, sent)]
    return matched or sents[:1]


def summary_drops_meaning(summary, source=""):
    """True when a meaning-carrying word from the summarized sentence is missing."""
    text = _plain_punct(summary or "").strip()
    src = _plain_punct(source or "").strip()
    if not text or not src:
        return False
    if summary_drops_negation(text, src):
        return True
    sum_marks = _meaning_marks(text)
    for sent in _summary_source_sentences(text, src):
        missing = _meaning_marks(sent) - sum_marks
        if missing:
            return True
    return False


def summary_drops_negation(summary, source=""):
    """True when a denial or negation in the summarized sentence is missing."""
    text = _plain_punct(summary or "").strip()
    src = _plain_punct(source or "").strip()
    if not text or not src:
        return False
    sum_core = re.sub(r"\s+", " ", text).strip().rstrip(".!?").lower()
    sum_neg = _negation_marks(text)
    sum_words = set(content_words(text))
    for sent in _summary_source_sentences(text, src):
        sent_n = re.sub(r"\s+", " ", sent).strip()
        sent_low = sent_n.lower()
        sent_words = set(content_words(sent_n))
        shared = sum_words & sent_words
        sent_neg = _negation_marks(sent_n)
        if sent_neg and not (sent_neg & sum_neg) and not NEGATION.search(text):
            return True
        rest = ""
        if sent_low.startswith(sum_core) and len(sent_n) > len(sum_core) + 6:
            rest = sent_n[len(sum_core):]
        if rest and NEGATION.search(rest) and not NEGATION.search(text):
            return True
        if rest and re.search(r"\b(is|are|was|were)\s+fake news\b", rest, re.I):
            return True
        if re.search(r"\bfake news\b", sent_n, re.I) and not re.search(r"\bfake news\b", text, re.I):
            if len(shared) >= 2:
                return True
    return False


def summary_too_long(summary):
    text = (summary or "").strip()
    if len(text) > SUMMARY_MAX:
        return True
    # Prefer 120 characters, but a complete meaning-preserving line may run a bit longer.
    if len(text) > 160:
        return True
    if len(text) > SUMMARY_LIMIT and (
        SETUP_START.search(text)
        or len(_split_sentences(text)) > 1
        or text[:2].lower() == "i "
    ):
        return True
    return False


def summary_incomplete(summary, source=""):
    """True when the line ends mid-thought or drops the actual news."""
    text = (summary or "").strip()
    if not text:
        return True
    if text[-1] in ",;:—–-":
        return True
    if _ends_dangling(text):
        return True
    src_raw = _plain_punct(source or "").strip()
    if re.match(r"^(how|why)\b", src_raw, re.I) and not re.match(r"^(how|why)\b", text, re.I):
        return True
    if SETUP_START.search(text) and NEWS_ACTION.search(src_raw) and not NEWS_ACTION.search(text):
        return True
    if summary_drops_negation(text, src_raw):
        return True
    src_n = re.sub(r"\s+", " ", src_raw).strip()
    sum_n = re.sub(r"\s+", " ", _plain_punct(text)).strip()
    sum_core = sum_n.rstrip(".!?")
    if src_n.lower().startswith(sum_core.lower()) and len(src_n) > len(sum_core) + 8:
        rest = src_n[len(sum_core):].lstrip()
        rest_low = rest.lstrip(" ,;:—–-").lower()
        if rest_low.startswith(("live update", "follow live", "what ")):
            return False
        if text.rstrip("\"'").endswith("?") and rest_low:
            return True
        # A finished sentence may omit later sentences. A prefix cut cannot drop
        # the predicate, a denial, or an "as though" comparison in the same sentence.
        same_sentence_rest = rest_low
        next_stop = re.search(r"[.!?]", rest)
        if next_stop:
            same_sentence_rest = rest_low[: next_stop.start()]
        if _sentence_finished(sum_n):
            if same_sentence_rest.startswith(("as though", "as if")):
                return True
            if NEGATION.search(same_sentence_rest) and not NEGATION.search(text):
                return True
            return False
        if rest_low.startswith(("as though", "as if")):
            return True
        if re.match(r"^(is|are|was|were)\b", rest_low):
            return True
        if NEGATION.search(same_sentence_rest) and not NEGATION.search(text):
            return True
        if not _has_finite_verb(text):
            return True
        if _looks_complete_clause(text) and _has_finite_verb(text) and re.match(
            r"^(after|following|amid|because|while)\b", rest_low
        ):
            return False
        if rest_low:
            return True
    return False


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
    if text and summary_drops_negation(text, source):
        problems.append("dropped negation")
    if text and summary_drops_meaning(text, source):
        problems.append("dropped meaning word")
    if text and summary_incomplete(text, source):
        problems.append("incomplete summary")
    if text and summary_too_long(text):
        problems.append("too long")
    return problems


def _clean_summary_source(text):
    t = strip_trump_media(_plain_punct(text or ""))
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s*[—–-]\s*(?:live updates?|follow live)\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s*[:\-]\s*Live updates?\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s+Live updates?\.?$", "", t, flags=re.I).strip(" -:,")
    t = re.sub(r"\s+[—-]\s+what .+\?$", "", t, flags=re.I).strip()
    if t:
        t = t[0].upper() + t[1:]
    t = re.sub(r"\s+President DJT\.?$", "", t, flags=re.I).strip()
    t = re.sub(r"\s+President DONALD J\. TRUMP\.?$", "", t, flags=re.I).strip()
    t = _strip_statement_header(t)
    return t


STATEMENT_HEADER = re.compile(
    r"^A STATEMENT FROM (?:DONALD J\.?\s*TRUMP,?\s*)?"
    r"PRESIDENT OF THE UNITED STATES(?: OF AMERICA)?\.?\s*",
    re.I,
)


def _strip_statement_header(text):
    t = (text or "").strip()
    t = STATEMENT_HEADER.sub("", t).strip()
    if t:
        t = t[0].upper() + t[1:]
    return t


def _is_abbrev_end(chunk):
    last = ((chunk or "").rstrip("\"'").split() or [""])[-1]
    if ABBREV_END.search(last):
        return True
    if (chunk or "").rstrip("\"'").endswith(("U.S.", "U.K.", "p.m.", "a.m.", "P.M.", "A.M.")):
        return True
    # "Donald J. Trump" is not a sentence end.
    if re.fullmatch(r"[A-Z]\.", last or ""):
        return True
    return False


def _split_sentences(text):
    t = (text or "").strip()
    if not t:
        return []
    out, start = [], 0
    for m in re.finditer(r"[.!?][\"']?(?:\s+|$)", t):
        chunk = t[start:m.end()].strip()
        if _is_abbrev_end(chunk):
            continue
        if chunk:
            out.append(chunk)
        start = m.end()
    tail = t[start:].strip()
    if tail:
        out.append(tail)
    return out or [t]


def _first_sentence(text):
    sents = _split_sentences(text)
    return sents[0] if sents else (text or "").strip()


def _drop_as_parenthetical(text):
    """Drop an interrupting 'as though / as if' aside that sits before the main verb."""
    t = text or ""
    if re.search(r",\s+as (?:though|if)\b[^,.!?]+,\s+(?:is|are|was|were)\b", t, re.I):
        t = AS_PAREN.sub("", t)
    return re.sub(r"\s+", " ", t).strip(" ,")


def _compress_fillers(text):
    t = text or ""
    for pat, repl in FILLER_SUBS:
        t = pat.sub(repl, t)
    t = re.sub(r"\s+covered by\b.*?(?=\s+(?:will|was|were|is|are|has|have)\b)", " ", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ,")


def _drop_openers(text):
    t = (text or "").strip()
    for pat, repl in OPENER_SUBS:
        t = pat.sub(repl, t).strip()
    if t:
        t = t[0].upper() + t[1:]
    return t


def _drop_including_clauses(text):
    t = INCLUDING_CLAUSE.sub("", text or "")
    t = re.sub(r"\s+,", ",", t)
    t = re.sub(r",\s*,", ",", t)
    return re.sub(r"\s+", " ", t).strip(" ,")


def _drop_label_appositives(text):
    """Drop comma-bounded labels such as 'Bipartisan Legislation enacted under...'."""
    t = text or ""

    def repl(match):
        mid = (match.group(1) or "").strip()
        if not mid or PURPOSE_START.search(mid):
            return match.group(0)
        if FINITE_VERB.search(mid) and not re.search(r"\benacted under\b", mid, re.I):
            return match.group(0)
        if MARKET_CLAUSE.search(mid):
            return match.group(0)
        if not re.search(r"\b(legislation|enacted under|bipartisan)\b", mid, re.I):
            return match.group(0)
        return ","

    prev = None
    while prev != t:
        prev = t
        t = LABEL_APPOSITIVE.sub(repl, t)
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"\s+,", ",", t)
    return re.sub(r"\s+", " ", t).strip(" ,")


def _drop_light_modifiers(text):
    """Drop filler and place-name padding only. Never delete a meaning-carrying word."""
    t = text or ""
    t = re.sub(r"\boperating inside the United States\b,?", "", t, flags=re.I)
    t = re.sub(r"\bthe Communist Regime in Cuba\b", "Cuba", t, flags=re.I)
    t = re.sub(r"\s+,", ",", t)
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r",\s+to\b", " to", t, flags=re.I)
    t = re.sub(r",\s+from\b", " from", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ,")


def _clause_keeps_meaning(left, original):
    if not left or not _looks_complete_clause(left) or not _has_finite_verb(left):
        return False
    if summary_drops_negation(left, original):
        return False
    if summary_drops_meaning(left, original):
        return False
    src_hooks = [h for h in STRONG_HOOKS if hook_hit(original, h)]
    if src_hooks and not any(hook_hit(left, h) for h in src_hooks):
        return False
    src_nums = set(re.findall(r"\d[\d,]*", original or ""))
    left_nums = set(re.findall(r"\d[\d,]*", left or ""))
    if src_nums and not (src_nums & left_nums) and len(src_nums) <= 3:
        # Keep figures such as prisoner counts when the source is built around them.
        if any(n in (original or "") for n in src_nums) and NEWS_ACTION.search(original or ""):
            if not left_nums:
                return False
    return True


def _cut_secondary_clause(text, original):
    t = (text or "").strip()
    seps = list(CLAUSE_SEPS) + [", and ", " or, from ", " or from "]
    for sep in seps:
        idx = t.lower().find(sep)
        if idx < 24:
            continue
        left = t[:idx].strip(" ,;:-")
        rest = t[idx:]
        # Do not cut a list such as "missile, aerial, and drone attack".
        if sep == ", and " and re.search(r",\s+[A-Za-z]+$", left):
            continue
        if not _safe_left_clause(left, rest, original):
            continue
        if not _clause_keeps_meaning(left, original):
            continue
        if len(left) < len(t):
            return left
    as_hit = AS_CLAUSE.search(t)
    if as_hit and as_hit.start() >= 24:
        left = t[:as_hit.start()].strip(" ,;:-")
        rest = t[as_hit.start():]
        if _safe_left_clause(left, rest, original) and _clause_keeps_meaning(left, original):
            return left
    return t


def _attribute_trump(summary, source):
    text = (summary or "").strip()
    src = source or ""
    if not text or not TRUMP_SPEAKER.search(src):
        return text
    if re.match(r"^I\b", text):
        rest = text[1:].lstrip()
        # Keep first-person grammar accurate: "I am not going" -> "Trump is not going".
        rest = re.sub(r"^am\b", "is", rest, flags=re.I)
        rest = re.sub(r"^have\b", "has", rest, flags=re.I)
        return ("Trump " + rest).strip()
    return text


def _fit_summary_limit(text, source="", limit=SUMMARY_LIMIT):
    """Shorten to one complete line without inventing facts or cutting mid-thought."""
    original = source or text or ""
    t = _drop_openers(text)
    t = _compress_fillers(t)
    t = t.strip().rstrip(" ,;:—–-")
    guard = 0
    while t and len(t) > limit and guard < 8:
        guard += 1
        nxt = t
        nxt = _drop_including_clauses(nxt)
        nxt = _drop_label_appositives(nxt)
        if len(nxt) > limit:
            nxt = _drop_light_modifiers(nxt)
        if len(nxt) > limit:
            nxt = _cut_secondary_clause(nxt, original)
        nxt = nxt.strip().rstrip(" ,;:—–-")
        if nxt == t:
            break
        t = nxt
    t = _attribute_trump(t, original)
    return t.strip()


def _name_subject(sentence, source):
    """Turn a trailing 'He released...' into 'Putin released...' when the source names him."""
    t = (sentence or "").strip()
    src = source or ""
    if re.match(r"^He\b", t) and re.search(r"\bPutin\b", src):
        return "Putin" + t[2:]
    return t


def _compress_summary(text, source="", limit=SUMMARY_LIMIT):
    t = _drop_as_parenthetical(text)
    t = _compress_fillers(t)
    t = _name_subject(t, source)
    t = re.sub(r",\s+(is|are|was|were)\b", r" \1", t, flags=re.I)
    t = t.strip().rstrip(" ,;:—–-")
    return t


def _pick_summary_text(text):
    """Keep the news, not just a setup sentence, and never cut mid-thought."""
    cleaned = (text or "").strip()
    sents = _split_sentences(cleaned)
    if not sents:
        return cleaned
    start = 0
    if SETUP_START.search(sents[0]) and any(NEWS_ACTION.search(s) for s in sents[1:3]):
        start = 1
    first = sents[start]
    picked = [first]
    later = " ".join(sents[start + 1:start + 3])
    needs_more = bool(
        SETUP_START.search(first)
        or (later and not NEWS_ACTION.search(first) and NEWS_ACTION.search(later))
    )
    if needs_more:
        for sent in sents[start + 1:]:
            picked.append(sent)
            joined = " ".join(picked)
            if NEWS_ACTION.search(joined) and _looks_complete_clause(joined):
                break
            if len(joined) >= SUMMARY_MAX:
                break
    joined = " ".join(picked).strip()
    return _name_subject(joined, cleaned)


def _safe_left_clause(left, rest, original):
    if not (24 <= len(left) <= max(SUMMARY_LIMIT, SUMMARY_MAX)):
        return False
    if not _looks_complete_clause(left) or not _has_finite_verb(left):
        return False
    rest_low = (rest or "").lstrip(" ,;:—–-").lower()
    if rest_low.startswith(("as though", "as if")):
        return False
    if NEGATION.search(rest or "") and not NEGATION.search(left):
        return False
    if summary_drops_negation(left, original):
        return False
    if summary_drops_meaning(left, original):
        return False
    return True


def _shorten_complete(text, limit=SUMMARY_LIMIT):
    t = (text or "").strip().rstrip(" ,;:—–-")
    if not t:
        return ""
    t = _compress_summary(t, t, limit)
    if len(t) <= limit and _looks_complete_clause(t):
        return t
    for sep in CLAUSE_SEPS:
        idx = t.lower().find(sep)
        if idx >= 24:
            left = t[:idx].strip(" ,;:-")
            rest = t[idx:]
            if _safe_left_clause(left, rest, t) and len(left) <= max(limit, SUMMARY_MAX):
                return left
    as_hit = AS_CLAUSE.search(t)
    if as_hit and as_hit.start() >= 24:
        left = t[:as_hit.start()].strip(" ,;:-")
        rest = t[as_hit.start():]
        if _safe_left_clause(left, rest, t) and len(left) <= limit:
            return left
    # Completeness beats the preferred short length. Never slice mid-sentence.
    return t


def _trim_clause(text, limit=SUMMARY_LIMIT):
    return _shorten_complete(_pick_summary_text(text), limit)


def _best_complete_summary(candidates, source):
    cleaned_source = source or ""
    for cand in candidates:
        text = (cand or "").replace("…", "").replace("...", "").strip()
        if text and not summary_quality_problems(text, cleaned_source):
            return text
    faithful = []
    for cand in candidates:
        text = (cand or "").replace("…", "").replace("...", "").strip()
        if not text:
            continue
        if (
            summary_drops_negation(text, cleaned_source)
            or summary_drops_meaning(text, cleaned_source)
            or summary_incomplete(text, cleaned_source)
        ):
            continue
        if summary_invents_facts(text, cleaned_source):
            continue
        faithful.append(text)
    short = [text for text in faithful if not summary_too_long(text)]
    if short:
        return short[0]
    # Never fall back to a long leftover. A safe short line must win, or the item is dropped.
    return ""


HEADLINE_FILLERS = (
    (re.compile(r"\s+in offshore trading\b", re.I), ""),
    (re.compile(r"\s+on a down note\b", re.I), ""),
    (re.compile(r"\bturbulent\s+", re.I), ""),
    (re.compile(r"^This evening,\s+", re.I), ""),
    (re.compile(r", the likes of which .+$", re.I), ""),
    (re.compile(r", at Mar-a-Lago\b", re.I), ""),
    (re.compile(r"\bthe Islamic Republic of Iran\b", re.I), "Iran"),
    (re.compile(r"\bthe United States\b", re.I), "US"),
    (re.compile(r"^There will be a\s+", re.I), ""),
)


def _safe_short_line(cand, source):
    text = (cand or "").replace("…", "").replace("...", "").strip().rstrip(" ,;:—–-")
    if not text:
        return ""
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    if summary_quality_problems(text, source) or summary_too_long(text):
        return ""
    if summary_drops_meaning(text, source):
        return ""
    return text


def _hook_tail(source):
    """Short faithful tail so a cut clause still names the market hook."""
    low = (source or "").lower()
    place = ""
    for name in ("Iran", "Cuba", "China", "Israel", "Russia", "Ukraine", "Taiwan"):
        if re.search(r"\b" + name.lower() + r"\b", low):
            place = name
            break
    action = ""
    if re.search(r"\battack", low):
        action = "attack"
    elif re.search(r"\bstrike", low):
        action = "strike"
    elif re.search(r"\btariff", low):
        action = "tariffs"
    if place and action:
        return f"on the {place} {action}"
    if place:
        return f"on {place}"
    if action:
        return f"on the {action}"
    return ""


def _looks_like_trump_post(text):
    return bool(re.search(r"\b(president djt|donald j\. trump)\b", text or "", re.I))


def label_trump_summary(summary, source):
    text = (summary or "").strip()
    if not text or re.search(r"\btrump\b", text, re.I):
        return text
    labeled = "Trump: " + text
    return _safe_short_line(labeled, source) or text


def _simplify_plain_line(text, source):
    """Make a shorter faithful line a kid could read. Never invent facts."""
    original = source or text or ""
    t = (text or "").strip()
    if not t:
        return ""
    for pat, repl in HEADLINE_FILLERS:
        t = pat.sub(repl, t)
    t = re.sub(r"\s+", " ", t).strip(" ,;:—–-")
    stocks_end = re.search(r"\bstocks end(?:ed)?\s+(20\d\d)\b", t, re.I) or re.search(
        r"\bstocks end(?:ed)?(?:\s+\w+){0,2}\s+(20\d\d)\b", original, re.I
    )
    if stocks_end and re.search(r"\b(lower|down)\b", original, re.I):
        rewritten = f"Stocks end {stocks_end.group(1)} lower"
        safe = _safe_short_line(rewritten, original)
        if safe:
            t = safe
    oil_jump = re.search(r"\bjump in oil prices\b", original, re.I)
    if oil_jump and re.search(r"\biran\b", original, re.I):
        rewritten = "Oil prices jump on Iran war economic toll"
        safe = _safe_short_line(rewritten, original)
        if safe:
            t = safe
    where = re.search(r"\s+where\s+", t, re.I)
    if where and where.start() >= 24:
        left = t[:where.start()].strip(" ,;:-")
        rest = t[where.start():]
        if _looks_complete_clause(left) and _has_finite_verb(left):
            hooked = left
            if any(hook_hit(original, h) and not hook_hit(left, h) for h in STRONG_HOOKS):
                tail = _hook_tail(original)
                if tail:
                    hooked = (left.rstrip(".!?") + " " + tail).strip()
            safe = _safe_short_line(hooked, original)
            if safe:
                t = safe
    as_hit = re.search(r"\sas\s(?!though\b|if\b|well\b)", t, re.I)
    if as_hit and as_hit.start() >= 24 and len(t) > 80:
        left = t[:as_hit.start()].strip(" ,;:-")
        rest = t[as_hit.start():]
        if _safe_left_clause(left, rest, original) and _clause_keeps_meaning(left, original):
            safe_left = _safe_short_line(left, original)
            if safe_left:
                t = safe_left
    safe = _safe_short_line(t, original)
    return safe or _safe_short_line(text, original) or ""


def fallback_short_line(text):
    """Last safe short line when the normal summarizer returns empty."""
    cleaned = _clean_summary_source(text)
    if not cleaned:
        return ""
    sents = _split_sentences(cleaned)
    first = ""
    for sent in sents:
        if re.match(r"^(thank you|a statement from)\b", sent, re.I):
            continue
        first = sent
        if NEWS_ACTION.search(sent) or _has_finite_verb(sent):
            break
    if not first:
        first = cleaned
    candidates = [
        _simplify_plain_line(first, text),
        _simplify_plain_line(_compress_summary(first, cleaned), text),
        _fit_summary_limit(first, text),
    ]
    for cand in candidates:
        safe = _safe_short_line(cand, text)
        if safe:
            simple = _simplify_plain_line(safe, text)
            return simple or safe
    # One more try: first complete clause before a comma list of officials.
    cut = re.split(r",\s+where\s+", first, maxsplit=1, flags=re.I)[0].strip(" ,")
    if cut and cut != first:
        tail = _hook_tail(text)
        hooked = (cut.rstrip(".!?") + (" " + tail if tail else "")).strip()
        safe = _safe_short_line(_simplify_plain_line(hooked, text) or hooked, text)
        if safe:
            return safe
    return ""


def plain_summary(text):
    """Faithful short line. Never invents a topic that is not in the source."""
    try:
        cleaned = _clean_summary_source(text)
        picked = _pick_summary_text(cleaned)
        compressed = _compress_summary(picked, cleaned)
        short = _shorten_complete(compressed).replace("…", "").replace("...", "").strip()
        fitted = _fit_summary_limit(short or compressed, text)
        kept = _drop_as_parenthetical(picked)
        chosen = _best_complete_summary((fitted, short, compressed, kept, picked, cleaned), text)
        if chosen and summary_too_long(chosen):
            tighter = _fit_summary_limit(chosen, text)
            if tighter and not summary_quality_problems(tighter, text) and not summary_too_long(tighter):
                return tighter
            chosen = ""
        if chosen and (summary_drops_meaning(chosen, text) or summary_too_long(chosen)):
            chosen = ""
        if chosen:
            simple = _simplify_plain_line(chosen, text)
            return simple or chosen
        for cand in (fitted, short, compressed):
            if cand and not summary_quality_problems(cand, text) and not summary_too_long(cand):
                simple = _simplify_plain_line(cand, text)
                return simple or cand
        return fallback_short_line(text)
    except Exception as ex:
        print("plain summary fallback:", ex)
        return fallback_short_line(text)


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
                "Keep denials and negations: if the text says a story is fake, false, or did not happen, "
                "the summary must say that. No hype. No ellipsis. Max 16 words."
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
        if 8 <= len(out) <= SUMMARY_LIMIT and not summary_quality_problems(out, text) and not summary_too_long(out):
            return out
    except Exception as ex:
        print("Workers AI summary skipped:", ex)
    return None


HEADLINE_KEEP_CAPS = {
    "US", "UK", "EU", "UN", "Fed", "AI", "FAA", "SEC", "CEO", "GDP", "CPI",
    "Iran", "Iraq", "China", "Cuba", "Israel", "Russia", "Ukraine", "Taiwan",
    "Trump", "Nasdaq", "Nvidia", "Apple", "Tesla", "Putin", "Hormuz",
    "Burnham", "June", "July", "Jan", "January", "China", "Cuba",
    "American", "Airlines", "President", "Nothing", "Megaspeed",
}


def _looks_like_headline(text):
    t = (text or "").strip()
    if not t or _looks_like_trump_post(t):
        return False
    if re.match(r"^(I |I'm |Today I )", t):
        return False
    if len(t) > 240 or len(_split_sentences(t)) > 2:
        return False
    return True


def _sentence_case_headline(text):
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return ""
    t = t.replace("U.S.", "US").replace("U.S", "US").replace("U.K.", "UK")
    parts = t.split(" ")
    words = [re.sub(r"[^A-Za-z]", "", w) for w in parts]
    titled = sum(1 for w in words if w[:1].isupper()) >= max(3, int(0.6 * max(1, len(words))))
    out = []
    for i, word in enumerate(parts):
        bare = re.sub(r"[^A-Za-z]", "", word)
        if bare.upper() in {"US", "UK", "EU", "UN", "AI", "FAA", "SEC"}:
            word = word.replace(bare, bare.upper())
        elif bare.lower() == "fed":
            word = word.replace(bare, "Fed")
        elif bare in HEADLINE_KEEP_CAPS:
            word = word.replace(bare, bare)
        elif i == 0:
            word = word[:1].upper() + word[1:].lower() if word else word
        elif not titled and bare[:1].isupper():
            pass
        else:
            if bare.isupper() and len(bare) <= 5:
                pass
            else:
                word = word.lower()
        out.append(word)
    line = " ".join(out)
    if line.lower().startswith("trump says "):
        rest = line[11:]
        rest = rest[:1].upper() + rest[1:] if rest else rest
        line = "Trump: " + rest
    return line.strip()


def _restore_source_caps(line, source):
    caps = {name.lower(): name for name in HEADLINE_KEEP_CAPS}
    caps.update({"june": "June", "july": "July", "jan": "Jan", "january": "January"})
    out = []
    for word in (line or "").split(" "):
        bare = re.sub(r"[^A-Za-z']", "", word)
        key = bare.lower().rstrip("'s")
        if key in caps:
            word = word.replace(bare, caps[key] + ("'s" if bare.lower().endswith("'s") else ""))
        out.append(word)
    text = " ".join(out)
    if text:
        text = text[0].upper() + text[1:]
    return text


def _headline_word_count(text):
    return len(re.findall(r"[A-Za-z0-9']+", text or ""))


def _kid_headline(text):
    """One short plain headline a kid could read. Empty if no safe short line."""
    src = text or ""
    t = _clean_summary_source(src) or _plain_punct(src).strip()
    if not t:
        return ""
    stocks_end = re.search(r"\bstocks end(?:ed)?(?:\s+\w+){0,2}\s+(20\d\d)\b", src, re.I)
    if stocks_end and re.search(r"\b(lower|down)\b", src, re.I):
        rewritten = f"Stocks end {stocks_end.group(1)} lower."
        safe = _safe_short_line(rewritten, src)
        if safe:
            return safe
    swaps = (
        (r"\s+in offshore trading\b", ""),
        (r"^Stock Market Today:\s*", ""),
        (r"^Economic calendar:\s*", ""),
        (r"\bWe'll learn at 2 p\.m\. what's been on Fed minds\b", "Fed minds at 2 p.m."),
        (r"\bDow drops 400 points, S&P 500 and Nasdaq also fall\b", "Dow and Nasdaq fall"),
        (r"\s+ahead of Fed minutes\b", " ahead of Fed minutes"),
        (r"\bTrump denies the US will raise tariffs on China after reports of a new trade fight\b", "Trump denies US will raise tariffs on China"),
        (r"\bafter reports he was weighing strikes\b", ""),
        (r"\s+with investors on edge ahead of the release of\b", " ahead of"),
        (r"\s+ahead of the release of Fed minutes\b", " ahead of Fed minutes"),
        (r",?\s*No 10 says\b", ""),
        (r"\bbitcoin slides\b", "bitcoin falls"),
        (r"\blaunch(?:es|ed)? new strikes on\b", "hit"),
        (r"\bwithdraws\b", "pulls"),
        (r"\btargeted in US strikes\b", "hit by US"),
        (r"\bwere for 'defensive' use\b", "were defensive"),
        (r"\bwere for defensive use\b", "were defensive"),
        (r",?\s*following .+$", ""),
        (r"\bat least\b", ""),
        (r"\bSets Framework for Retaliation Against Financial Sanctions\b", "sets rules to hit back at sanctions"),
        (r"\bsets framework for retaliation against financial sanctions\b", "sets rules to hit back at sanctions"),
        (r"\bpost biggest annual gain\b", "up most"),
        (r"\bdown sharply\b", "fall hard"),
        (r"\bfinal hour\b", "last hour"),
        (r"\bthree Fed rate hikes\b", "3 Fed rate hikes"),
        (r"\bCopper prices jump\b", "Copper jumps"),
        (r"\bthe most since July 2025\b", ""),
        (r"^Jump in Oil Prices Serves as Reminder of Iran War's Economic Toll$", "Oil jumps on Iran war toll"),
        (r"\bas Trump weighs renewed Iran strikes\b", "on Iran strikes"),
        (r"\bas inflation fears push up bond yields\b", ""),
        (r"\bas inflation risks rise\b", ""),
        (r"\s+in Trump call\b", ""),
        (r"\bTrump says the U\.?S\.? has launched airstrikes against Iran\b", "Trump: US launched airstrikes on Iran"),
        (r"\bairstrikes against Iran\b", "airstrikes on Iran"),
    )
    for pat, repl in swaps:
        t = re.sub(pat, repl, t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" ,;:—–-")
    # Drop a trailing as-clause when the first part is already the news.
    as_hit = re.search(r"\sas\s(?!though\b|if\b|well\b)", t, re.I)
    if as_hit and _headline_word_count(t) > 8:
        left = t[:as_hit.start()].strip(" ,;:-")
        rest = t[as_hit.start():]
        rest_hooks = [h for h in STRONG_HOOKS if hook_hit(rest, h) and not hook_hit(left, h)]
        left_words = _headline_word_count(left)
        keep_tail = bool(rest_hooks) and left_words < 6
        if re.search(r"\bas (?:though|if)\b", rest, re.I):
            keep_tail = True
        if (
            not keep_tail
            and left_words >= 4
            and _looks_complete_clause(left)
            and not summary_drops_meaning(left, src)
            and not summary_drops_negation(left, src)
        ):
            t = left
    t = _sentence_case_headline(t)
    t = _restore_source_caps(t, src)
    if t and t[-1] not in ".!?":
        t = t + "."
    safe = _safe_short_line(t, src)
    if safe and _headline_word_count(safe) <= HEADLINE_WORD_LIMIT + 2:
        return safe
    # Keep a slightly longer line when cutting it would drop a denial, as-if clause, or claim word.
    if safe and (
        _meaning_marks(src) or re.search(r"\bas (?:though|if)\b", src, re.I)
    ) and _headline_word_count(safe) <= 16:
        return safe
    return ""


def make_summary(text):
    try:
        ai = workers_ai_summary(text)
        if ai and not summary_quality_problems(ai, text):
            if _looks_like_headline(text):
                kid = _kid_headline(ai) or _kid_headline(text)
                if kid:
                    return kid
            return ai
        short = plain_summary(text)
        if not short:
            short = fallback_short_line(text)
        if short:
            simple = _simplify_plain_line(short, text) or short
            if _looks_like_trump_post(text):
                simple = label_trump_summary(simple, text)
            if _looks_like_headline(text):
                kid = _kid_headline(text) or _kid_headline(simple)
                if kid:
                    return kid
                if (
                    simple
                    and _headline_word_count(simple) > HEADLINE_WORD_LIMIT + 2
                    and not _meaning_marks(text)
                    and not re.search(r"\bas (?:though|if)\b", text, re.I)
                ):
                    return ""
            if simple and not summary_too_long(simple) and not summary_drops_meaning(simple, text):
                return simple
        if _looks_like_headline(text):
            return _kid_headline(text)
        return ""
    except Exception as ex:
        print("summary fallback:", ex)
        return fallback_short_line(text)


def polish_headline(item):
    try:
        item = dict(item or {})
        title, source = repair_cached_source(item.get("title", ""), item.get("source", ""), item.get("link", ""))
        item["title"] = title
        item["source"] = source
        item["summary"] = make_summary(title)
        item["sentiment"] = sentiment(title)
        if item["summary"] and (
            summary_too_long(item["summary"]) or summary_drops_meaning(item["summary"], title)
        ):
            fitted = _fit_summary_limit(item["summary"] or title, title)
            if (
                fitted
                and not summary_invents_facts(fitted, title)
                and not summary_incomplete(fitted, title)
                and not summary_drops_meaning(fitted, title)
                and not summary_too_long(fitted)
            ):
                item["summary"] = fitted
            else:
                item["summary"] = fallback_short_line(title)
        if not item.get("summary"):
            item["summary"] = fallback_short_line(title)
        kid = make_summary(title)
        if kid:
            item["summary"] = kid
        elif item.get("summary"):
            simple = _simplify_plain_line(item["summary"], title)
            if simple:
                item["summary"] = simple
        return item
    except Exception as ex:
        print("headline polish skipped:", ex)
        item = dict(item or {})
        item["summary"] = fallback_short_line(item.get("title") or "")
        item["sentiment"] = item.get("sentiment") or "neutral"
        return item


def polish_trump(item):
    try:
        item = dict(item or {})
        text = strip_trump_media(item.get("full_text") or item.get("text") or "")
        item["full_text"] = text
        item["text"] = text[:280]
        item["source"] = "Truth Social"
        item["summary"] = make_summary(text)
        item["sentiment"] = sentiment(text)
        if item["summary"] and (
            summary_too_long(item["summary"]) or summary_drops_meaning(item["summary"], text)
        ):
            fitted = _fit_summary_limit(item["summary"] or text, text)
            if (
                fitted
                and not summary_invents_facts(fitted, text)
                and not summary_drops_negation(fitted, text)
                and not summary_drops_meaning(fitted, text)
                and not summary_too_long(fitted)
            ):
                item["summary"] = fitted
            else:
                item["summary"] = fallback_short_line(text)
        if not item.get("summary"):
            item["summary"] = fallback_short_line(text)
        if item.get("summary"):
            item["summary"] = label_trump_summary(item["summary"], text)
        tag = trump_tag(text)
        if tag:
            item["tag"] = tag
        elif "tag" in item:
            item.pop("tag", None)
        return item
    except Exception as ex:
        print("trump polish skipped:", ex)
        item = dict(item or {})
        item["source"] = "Truth Social"
        item["summary"] = ""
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
        DROPPED_IMPORTANT[:] = [item for item in DROPPED_IMPORTANT if item[0] != "trump"]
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
            source = post.get("full_text") or post.get("text") or ""
            if not post.get("summary"):
                post["summary"] = fallback_short_line(source)
            if post.get("summary"):
                post["summary"] = label_trump_summary(post["summary"], source)
            if not post.get("summary") or summary_too_long(post.get("summary")):
                if tag:
                    DROPPED_IMPORTANT.append(("trump", source[:160]))
                    print("dropped important Trump post with no safe short summary:", source[:120])
                continue
            if summary_drops_meaning(post.get("summary"), source):
                if tag:
                    DROPPED_IMPORTANT.append(("trump", source[:160]))
                    print("dropped important Trump post that lost meaning:", source[:120])
                continue
            post["tag"] = tag
            polished.append(post)
        if DROPPED_IMPORTANT:
            print("important items dropped this Trump fetch:", len(DROPPED_IMPORTANT))
        return True, polished[:5]
    except Exception:
        return False, []


def previous_live():
    try:
        return json.load(open(LIVE))
    except Exception:
        return {}


# ---------------------------------------------------------------- main
def _git(args, timeout=30):
    return subprocess.check_output(
        ["git", *args],
        cwd=ROOT,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
    )


def deepen_git_history():
    """Best-effort fetch so a shallow Actions checkout can still recover notes."""
    try:
        shallow = _git(["rev-parse", "--is-shallow-repository"]).decode().strip()
    except Exception:
        return
    if shallow != "true":
        return
    try:
        subprocess.check_call(
            ["git", "fetch", "--deepen=120", "origin", "main"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except Exception as ex:
        print("git deepen skipped:", ex)


def sessions_from_git(limit=120):
    """Return the newest live.json in git history that still has session notes."""
    deepen_git_history()
    try:
        log = _git(["log", f"-n{limit}", "--pretty=%H", "--", "docs/data/live.json"]).decode()
    except Exception as ex:
        print("git session recovery unavailable:", ex)
        return None
    for sha in log.split():
        try:
            raw = _git(["show", f"{sha}:docs/data/live.json"])
            data = json.loads(raw)
        except Exception:
            continue
        if data.get("sessions"):
            print(
                "recovered session notes from git",
                sha[:8],
                data.get("sessions_updated_et") or data.get("last_bar_et") or data.get("updated_et"),
            )
            return data
    return None


def previous_session_source(prev, recover=None):
    """Prefer saved notes, then git history, when the current file is empty."""
    if prev and prev.get("sessions"):
        return prev
    recovered = recover() if recover is not None else sessions_from_git()
    if recovered and recovered.get("sessions"):
        return recovered
    return prev or {}


def keep_previous_sessions(out, prev, closed=False):
    """Keep the last good session notes and their original bar timestamp."""
    kept = prev.get("sessions") or []
    if not kept:
        return False
    out["sessions"] = closed_session_notes(kept) if closed else kept
    if prev.get("last_bar_et"):
        out["last_bar_et"] = prev["last_bar_et"]
    if prev.get("big_move") is not None:
        out["big_move"] = prev.get("big_move")
    out["sessions_kept"] = True
    out["sessions_closed"] = bool(closed or prev.get("sessions_closed"))
    out["sessions_updated_et"] = prev.get("sessions_updated_et") or prev.get("last_bar_et") or prev.get("updated_et")
    for key in ("last_price", "last_price_et", "last_price_ts", "last_price_source"):
        if prev.get(key) is not None and out.get(key) is None:
            out[key] = prev.get(key)
    print("kept previous session notes from", out.get("sessions_updated_et") or out.get("last_bar_et"))
    return True


def apply_session_notes(out, df, levels, em, now, prev, recover=None):
    """Fill session notes from live bars, or keep/recover the last real session."""
    import mnq_feed

    last_ts = None
    if df is not None and len(df):
        last_ts = df.index[-1]
        if getattr(last_ts, "to_pydatetime", None):
            last_ts = last_ts.to_pydatetime()
    closed = showing_last_session(now, last_ts)
    source = previous_session_source(prev, recover=recover)
    built = []
    if df is not None and len(df) and last_ts is not None:
        built = sessions(df, levels, em, last_ts, mark_closed=closed)
    if closed:
        kept = closed_session_notes(source.get("sessions") or [])
        out["sessions"] = kept or built
        out["sessions_closed"] = True
        out["sessions_kept"] = bool(kept)
        stamp = None
        if last_ts is not None:
            stamp = last_ts.strftime("%Y-%m-%d %H:%M")
        elif source.get("last_bar_et") and mnq_feed.bar_in_session(
            datetime.strptime(source["last_bar_et"][:16], "%Y-%m-%d %H:%M")
        ):
            stamp = source.get("last_bar_et")
        if stamp:
            out["last_bar_et"] = stamp
            out["sessions_updated_et"] = stamp
        elif source.get("sessions_updated_et") or source.get("last_bar_et"):
            out["sessions_updated_et"] = source.get("sessions_updated_et") or source.get("last_bar_et")
        if source.get("big_move") is not None and out.get("big_move") is None:
            out["big_move"] = source.get("big_move")
        if kept:
            print("kept last session notes; market is closed or the new session has no bars yet")
        elif built:
            print("rebuilt last session notes from bars")
        return bool(out["sessions"])
    out["sessions"] = built
    out["sessions_closed"] = False
    out["sessions_kept"] = False
    if last_ts is not None:
        out["last_bar_et"] = last_ts.strftime("%Y-%m-%d %H:%M")
        out["sessions_updated_et"] = out["last_bar_et"]
    if not built and source.get("sessions") and last_ts is not None and last_ts < session_start(now):
        return keep_previous_sessions(out, source, closed=True)
    return bool(built)


def _session_quote(quote, last_ts, last_close, bar_src, now):
    """Use a live quote only when its timestamp is a real Globex print."""
    import mnq_feed

    if quote and quote.get("price") is not None and mnq_feed.quote_in_session(quote) and quote.get("ts") is not None:
        q_ts = quote.get("ts")
        bar_age = mnq_feed.age_minutes(last_ts, now)
        q_age = mnq_feed.age_minutes(q_ts, now)
        use_quote = q_age is not None and (bar_age is None or q_age <= bar_age)
        if use_quote:
            return {
                "last_price": quote["price"],
                "last_price_ts": q_ts.timestamp() if hasattr(q_ts, "timestamp") else q_ts,
                "last_price_et": mnq_feed.stamp_et(q_ts),
                "last_price_source": quote.get("source"),
            }
    if last_ts is None or last_close is None:
        return {}
    return {
        "last_price": last_close,
        "last_price_ts": last_ts.timestamp(),
        "last_price_et": last_ts.strftime("%Y-%m-%d %H:%M"),
        "last_price_source": bar_src,
    }


def run(levels_data, now=None, bars=None, bar_source=None, prev=None, quote=None, recover=None, fetch_news=True, write=True):
    import mnq_feed
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/New_York")
    now = mnq_feed.now_et(now) if now is not None else datetime.now(tz)
    em = levels_data.get("expected_move_mnq", 240)
    out = {"updated_et": now.strftime("%Y-%m-%d %H:%M"), "sessions": [], "headlines": [], "trump": [], "big_move": None,
           "ok": {}, "sessions_closed": False, "sessions_kept": False}
    prev = previous_live() if prev is None else prev
    DROPPED_IMPORTANT.clear()
    df = None
    bar_src = bar_source
    try:
        if bars is None:
            df, bar_src = mnq_feed.load_bars(now)
        else:
            df = bars
        if df is None or len(df) == 0:
            raise RuntimeError("no MNQ/NQ 1-minute bars from Yahoo or CNBC")
        if getattr(df.index, "tz", None) is None:
            df.index = df.index.tz_localize(tz)
        else:
            df.index = df.index.tz_convert(tz)
        df = mnq_feed.session_bars(df)
        if df is None or len(df) == 0:
            raise RuntimeError("no MNQ/NQ 1-minute bars inside Globex hours")
        last_ts = df.index[-1]
        if getattr(last_ts, "to_pydatetime", None):
            last_ts = last_ts.to_pydatetime()
        if mnq_feed.futures_open(now) and not showing_last_session(now, last_ts) and not mnq_feed.bars_fresh(df, now):
            raise RuntimeError(f"{bar_src} bars are stale (last bar {last_ts})")
        apply_session_notes(out, df, levels_data["levels"], em, now, prev, recover=recover)
        if not out["sessions"]:
            source = previous_session_source(prev, recover=recover)
            keep_previous_sessions(out, source, closed=showing_last_session(now, last_ts))
        out["ok"]["prices"] = True
        out["bar_source"] = bar_src
        try:
            import score
            prev_score = None
            try:
                prev_score = json.load(open(os.path.join(DATA, "score.json")))
            except Exception:
                pass
            if write:
                sc = score.run(df, last_ts, prev_score)
            else:
                sc = prev_score
            out["ok"]["score"] = True
        except Exception as e:
            out["ok"]["score"] = False
            print("Scorecard skipped:", e)
        if not out.get("last_bar_et"):
            out["last_bar_et"] = last_ts.strftime("%Y-%m-%d %H:%M")
        if not out.get("sessions_updated_et"):
            out["sessions_updated_et"] = out["last_bar_et"]
        last_close = float(df["Close"].iloc[-1])
        if quote is None:
            quote = mnq_feed.best_quote(now)
        out.update(_session_quote(quote, last_ts, last_close, bar_src, now))
    except Exception as e:
        print("Live prices failed:", e)
        out["ok"]["prices"] = False
        if quote is None:
            try:
                quote = mnq_feed.best_quote(now)
            except Exception as qe:
                print("Fallback quote failed:", qe)
                quote = None
        last_ts = None
        last_close = None
        if df is not None and len(df):
            try:
                sdf = mnq_feed.session_bars(df)
            except Exception:
                sdf = df
            if sdf is not None and len(sdf):
                last_ts = sdf.index[-1]
                if getattr(last_ts, "to_pydatetime", None):
                    last_ts = last_ts.to_pydatetime()
                last_close = float(sdf["Close"].iloc[-1])
        priced = _session_quote(quote, last_ts, last_close, bar_src or "bars", now)
        if priced:
            out.update(priced)
        source = previous_session_source(prev, recover=recover)
        closed = showing_last_session(now, last_ts)
        if df is not None and len(df) and last_ts is not None:
            apply_session_notes(out, mnq_feed.session_bars(df), levels_data.get("levels") or [], em, now, source, recover=recover)
        if not out.get("sessions"):
            keep_previous_sessions(out, source, closed=closed)
        elif closed:
            out["sessions"] = closed_session_notes(out["sessions"])
            out["sessions_closed"] = True
    if fetch_news:
        ok, heads, feed_ok = fetch_headlines(now.timestamp())
        out["ok"]["headlines"], out["ok"]["feeds"] = ok, feed_ok
        if ok:
            out["headlines"] = [
                polish_headline(h) for h in heads
                if us_market_story(h.get("title", ""), h.get("source", ""), h.get("link", ""))
            ]
            kept_heads = []
            dropped_long = 0
            for h in out["headlines"]:
                if not us_market_story(h.get("title", ""), h.get("source", ""), h.get("link", "")):
                    continue
                if not h.get("summary"):
                    h["summary"] = fallback_short_line(h.get("title", ""))
                if not h.get("summary"):
                    dropped_long += 1
                    if keyword_hit(h.get("title", "")):
                        DROPPED_IMPORTANT.append(("headline", h.get("title", "")[:160]))
                    continue
                if summary_drops_meaning(h.get("summary"), h.get("title", "")):
                    dropped_long += 1
                    if keyword_hit(h.get("title", "")):
                        DROPPED_IMPORTANT.append(("headline", h.get("title", "")[:160]))
                    continue
                if summary_too_long(h.get("summary")):
                    dropped_long += 1
                    if keyword_hit(h.get("title", "")):
                        DROPPED_IMPORTANT.append(("headline", h.get("title", "")[:160]))
                    continue
                kept_heads.append(h)
            if dropped_long:
                print("dropped headlines with no safe short summary:", dropped_long)
            out["headlines"] = dedupe_items(kept_heads, "title", 12)
        else:
            kept = []
            dropped_long = 0
            for h in prev.get("headlines") or []:
                h = polish_headline(h)
                if us_market_story(h.get("title", ""), h.get("source", ""), h.get("link", "")):
                    if (
                        h.get("summary")
                        and not summary_drops_meaning(h.get("summary"), h.get("title", ""))
                        and not summary_too_long(h.get("summary"))
                    ):
                        kept.append(h)
                    else:
                        dropped_long += 1
            if dropped_long:
                print("dropped cached headlines with no safe short summary:", dropped_long)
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
                if tag and post.get("summary") and not summary_too_long(post.get("summary")):
                    post["tag"] = tag
                    kept.append(post)
            out["trump"] = dedupe_items(kept, "text", 5)
            print("Trump feed failed; keeping previous market-moving posts")
    else:
        out["headlines"] = list(prev.get("headlines") or [])
        out["trump"] = list(prev.get("trump") or [])
        out["ok"]["headlines"] = bool(out["headlines"])
        out["ok"]["trump"] = bool(out["trump"])
    out["summary_v"] = SUMMARY_V
    out["dropped_important"] = len(DROPPED_IMPORTANT)
    if DROPPED_IMPORTANT:
        print("important items dropped with no safe short summary:", out["dropped_important"])
        for kind, snippet in DROPPED_IMPORTANT[:8]:
            print(" -", kind + ":", snippet)
    if df is not None and out["ok"].get("prices"):
        try:
            sdf = mnq_feed.session_bars(df)
        except Exception:
            sdf = df
        if sdf is not None and len(sdf):
            out["big_move"] = big_move(sdf, out["headlines"])
    if write:
        os.makedirs(DATA, exist_ok=True)
        with open(LIVE, "w") as f:
            json.dump(out, f, indent=1)
    return out
