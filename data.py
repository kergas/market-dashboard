"""Downloads everything the dashboard shows. No API keys needed.

Functions raise on failure so that app.py never caches a bad result.
"""
import calendar
import html
import io
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser
import pandas as pd
import requests
import yfinance as yf

EASTERN = ZoneInfo("America/New_York")
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "application/json, text/xml, */*",
}

FRED_SERIES = [
    "FEDFUNDS", "DFEDTARU", "DFEDTARL", "DGS2", "DGS10", "T10Y2Y", "T10Y3M",
    "MORTGAGE30US", "CPIAUCSL", "CPILFESL", "PCEPILFE", "UNRATE", "PAYEMS",
    "ICSA", "SAHMREALTIME", "A191RL1Q225SBEA", "RSAFS", "INDPRO", "HOUST",
    "UMCSENT", "BAMLH0A0HYM2", "BAMLH0A3HYC",
]

INDEXES = {
    "^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^DJI": "Dow Jones",
    "^RUT": "Russell 2000 (small caps)", "^VIX": "VIX (volatility)",
    "CL=F": "Oil (WTI)", "BTC-USD": "Bitcoin", "DX-Y.NYB": "US dollar index",
}
ASSETS = {
    "SPY": "Large caps", "IWM": "Small caps", "QQQ": "Nasdaq 100",
    "TLT": "Long-term Treasuries", "GLD": "Gold",
}
SECTORS = {
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy",
    "XLV": "Health care", "XLY": "Consumer discretionary",
    "XLP": "Consumer staples", "XLI": "Industrials", "XLU": "Utilities",
    "XLB": "Materials", "XLRE": "Real estate", "XLC": "Communications",
}

FEEDS = {
    "CNBC Top News": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "CNBC Markets": "https://www.cnbc.com/id/15839069/device/rss/rss.html",
    "CNBC Economy": "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "CNBC Earnings": "https://www.cnbc.com/id/15839135/device/rss/rss.html",
    "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
}
TOPICS = {
    "Fed & rates": r"\bfed\b|federal reserve|fomc|interest rate|rate (?:cut|hike)|"
                   r"treasur|bond|yield|mortgage",
    "Economy": r"inflation|\bcpi\b|\bpce\b|jobs report|payroll|unemployment|jobless|"
               r"\bgdp\b|recession|econom|(?:labor|jobs?) market|consumer spending|retail sales|tariff",
    "Earnings": r"earnings|quarterly|revenue|guidance|profit|forecast",
    "Markets": r"stock|s&p|nasdaq|\bdow\b|wall street|(?<!labor )(?<!jobs )(?<!job )market|shares|rally|sell-?off|"
               r"investor|\bipo\b|\betf|futures",
    "Big tech": r"nvidia|jensen huang|chip|semiconductor|apple|microsoft|alphabet|google|"
                 r"amazon|\bmeta\b|tesla|openai|broadcom",
    "Energy & commodities": r"\boil\b|crude|opec|natural gas|\bgold\b|silver|copper",
    "Deals": r"merger|acqui|takeover|buyout",
}


def _fred(series_id):
    r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                     params={"id": series_id, "cosd": "1990-01-01"}, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), na_values=".")
    s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").values,
                  index=pd.to_datetime(df.iloc[:, 0]), name=series_id)
    if s.dropna().empty:
        raise ValueError("FRED returned no data for " + series_id)
    return s


def _parallel(fn, items, workers=6):
    """Run fn over items. Returns ({item: result}, [items that failed])."""
    def safe(item):
        try:
            return item, fn(item)
        except Exception:
            return item, None
    with ThreadPoolExecutor(workers) as pool:
        pairs = list(pool.map(safe, items))
    return ({k: v for k, v in pairs if v is not None},
            [k for k, v in pairs if v is None])


def get_fred():
    good, failed = _parallel(_fred, FRED_SERIES)
    if failed:  # one retry; FRED occasionally drops a request
        more, failed = _parallel(_fred, failed, workers=2)
        good.update(more)
    if failed:
        # Carries the partial result so the page can still show the rest.
        raise PartialData(good, failed)
    return good


class PartialData(Exception):
    def __init__(self, good, failed):
        super().__init__("Could not load: " + ", ".join(failed))
        self.good, self.failed = good, failed


def get_prices():
    """Two years of daily closes for everything on the Markets tab."""
    tickers = list(INDEXES) + list(ASSETS) + list(SECTORS)
    df = yf.download(tickers, period="2y", auto_adjust=True, progress=False)["Close"]
    df = df.dropna(axis=1, how="all")
    if df.empty or "SPY" not in df:
        raise RuntimeError("Yahoo Finance returned no prices")
    return df


def get_monthly_history():
    """Month-end prices including dividends, complete months only."""
    tickers = list(ASSETS) + [t for t in SECTORS if t not in ("XLRE", "XLC")]
    df = yf.download(tickers, period="max", interval="1mo", auto_adjust=True,
                     progress=False)["Close"].dropna(how="all")
    if df.empty or "SPY" not in df:
        raise RuntimeError("Yahoo Finance returned no price history")
    df.index = pd.to_datetime(df.index).tz_localize(None).to_period("M").to_timestamp()
    df = df.groupby(level=0).last()
    this_month = pd.Timestamp(today().replace(day=1))
    return df[df.index < this_month]


def today():
    return datetime.now(EASTERN).date()


def week_start(offset=0):
    """Monday of the current trading week. On weekends, the week ahead."""
    d = today()
    monday = d - timedelta(days=d.weekday())
    if d.weekday() >= 5:
        monday += timedelta(days=7)
    return monday + timedelta(weeks=offset)


def _calendar_rows(day):
    r = requests.get("https://api.nasdaq.com/api/calendar/earnings",
                     params={"date": day.isoformat()}, headers=BROWSER, timeout=25)
    r.raise_for_status()
    return (r.json().get("data") or {}).get("rows") or []


def get_reporters(start, end):
    """{ticker: {date, name, cap, quarter}} for everyone reporting from start to end."""
    days = [d.date() for d in pd.bdate_range(start, end)]
    good, failed = _parallel(_calendar_rows, days, workers=4)
    out = {}
    for day in days:
        for x in good.get(day, []):
            quarter = pd.to_datetime(x.get("fiscalQuarterEnding"), format="%b/%Y", errors="coerce")
            out[x["symbol"]] = {"date": day, "name": html.unescape(x.get("name") or ""),
                                "cap": _money(x.get("marketCap")) or 0, "quarter": quarter}
    return out, failed


def _earnings_day(day):
    rows = _calendar_rows(day)
    when = {"time-pre-market": "Before open", "time-after-hours": "After close"}
    return [{
        "Date": day,
        "When": when.get(x.get("time"), "Not given"),
        "Ticker": x.get("symbol"),
        "Company": html.unescape(x.get("name") or ""),
        "Market cap ($B)": (_money(x.get("marketCap")) or 0) / 1e9,
        "EPS forecast": _money(x.get("epsForecast")),
        "EPS a year ago": _money(x.get("lastYearEPS")),
        "Analysts": _money(x.get("noOfEsts")),
    } for x in rows]


def _money(text):
    """'$1,234' -> 1234.0, '($0.14)' -> -0.14, blank or N/A -> None."""
    text = (text or "").strip()
    number = re.sub(r"[^0-9.]", "", text)
    if not re.search(r"\d", number):
        return None
    return -float(number) if text.startswith("(") or "-" in text else float(number)


def get_earnings(monday):
    days = [monday + timedelta(days=i) for i in range(5)]
    good, failed = _parallel(_earnings_day, days, workers=3)
    cols = ["Date", "When", "Ticker", "Company", "Market cap ($B)",
            "EPS forecast", "EPS a year ago", "Analysts"]
    df = pd.DataFrame([row for d in days for row in good.get(d, [])], columns=cols)
    df = df.sort_values("Market cap ($B)", ascending=False).reset_index(drop=True)
    if failed:
        raise PartialData(df, [d.strftime("%A") for d in failed])
    return df


def _feed(name):
    r = requests.get(FEEDS[name], headers=BROWSER, timeout=20)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries:
        link, title = e.get("link", ""), html.unescape(e.get("title", "")).strip()
        stamp = e.get("published_parsed")
        if not title or not stamp or not link.startswith(("http://", "https://")):
            continue
        summary = re.sub(r"<[^>]+>", "", html.unescape(e.get("summary", ""))).strip()
        out.append({
            "title": title, "link": link, "summary": summary,
            "source": name.split()[0],
            "time": datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc),
            "topics": [t for t, pat in TOPICS.items() if re.search(pat, title, re.I)],
        })
    return out


def get_news(max_age_days=4):
    """Recent headlines that mention a market topic, newest first."""
    good, failed = _parallel(_feed, list(FEEDS))
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    seen, items = set(), []
    for item in sorted((i for f in good.values() for i in f),
                       key=lambda i: i["time"], reverse=True):
        key = re.sub(r"\W+", "", item["title"].lower())
        if key in seen or not item["topics"] or item["time"] < cutoff:
            continue
        seen.add(key)
        items.append(item)
    if failed:
        raise PartialData(items, failed)
    return items
