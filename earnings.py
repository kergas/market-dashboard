"""Company-by-company earnings preview: downloads, ratings and competitor results.

Each rating adds up simple +1 / -1 checks. The cutoffs are in rate_expectations(),
rate_sentiment() and rate_financials(); change them there.
"""
import re
from datetime import datetime, time, timedelta, timezone

import pandas as pd
import yfinance as yf

import data

PEER_WINDOW = 14  # days before a company's report in which competitors count
MAX_PEERS = 6
# How alike two stocks must trade (correlation after removing market moves) to be compared.
# Yahoo's industries alone would call an EV-charger maker a GameStop competitor.
MIN_CORRELATION = 0.25
MIN_UPCOMING_CAP = 1e9

# Yahoo's industries are narrow. These pairs compete closely enough to compare.
RELATED = [
    {"discount-stores", "grocery-stores"},
    {"software-application", "software-infrastructure"},
    {"apparel-retail", "apparel-manufacturing", "footwear-accessories"},
    {"semiconductors", "semiconductor-equipment-materials"},
]
GOOD = (r"\bbeats?\b|\btops?\b|upgrade|raises?\b|raised|surge|soar|jump|rall(?:y|ies)|gains?\b|"
        r"strong|boom|bullish|outperform|record|upside|growth|wins?\b")
BAD = (r"\bmiss(?:es|ed)?\b|downgrade|\bcuts?\b|lowers?\b|plunge|tumble|sink|slump|\bfalls?\b|\bfell\b|\bdips?\b|declines?\b|"
       r"\bdrops?\b|weak|bearish|underperform|lawsuit|probe|investigat|warn|concern|risk|"
       r"slow(?:s|ing|down)|not good|struggl|layoff")


# ---------- downloads ----------
def _try(fn, default=None):
    try:
        out = fn()
        return default if out is None else out
    except Exception:
        return default


def _report_dates(ticker):
    df = yf.Ticker(ticker).get_earnings_dates(limit=12)
    return df[~df.index.duplicated()].sort_index()


def _headlines(ticker, company):
    """Recent stories about this company, not ones that just list its ticker."""
    def plain(text):
        return text.replace("'", "").replace("’", "")
    name = re.sub(r"\b(the|inc|corp|corporation|company|co|holdings?|plc|pbc|limited|ltd)\b|[,.()]",
                  " ", plain(company), flags=re.I).split()
    named = re.compile(rf"\b{re.escape(name[0])}", re.I)
    by_ticker = re.compile(rf"\b{re.escape(ticker)}\b")  # case matters: COST, not "cost"
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    out = []
    for n in yf.Search(" ".join(name[:3]), news_count=20).news:
        title, link = n.get("title", ""), n.get("link", "")
        when = datetime.fromtimestamp(n.get("providerPublishTime", 0), timezone.utc)
        about = ticker in (n.get("relatedTickers") or []) and (
            named.search(plain(title)) or by_ticker.search(title))
        if not about or when < cutoff or not link.startswith("https://"):
            continue
        tone = bool(re.search(GOOD, title, re.I)) - bool(re.search(BAD, title, re.I))
        out.append({"title": title, "link": link, "time": when, "tone": tone,
                    "source": n.get("publisher", ""),
                    "topics": [{1: "Positive", 0: "Neutral", -1: "Negative"}[tone]]})
    return out


def _implied_move(t, price, first_day):
    """% move priced into options: the at-the-money call plus put, over the stock price."""
    expiry = next(e for e in t.options if e >= first_day.isoformat())
    if (pd.Timestamp(expiry).date() - first_day).days > 14:
        return None  # too far out to say much about earnings
    chain = t.option_chain(expiry)
    calls, puts = (x.set_index("strike") for x in (chain.calls, chain.puts))
    strike = min(calls.index.intersection(puts.index), key=lambda k: abs(k - price))
    if abs(strike / price - 1) > 0.05:
        return None
    total = 0
    for o in (calls.loc[strike], puts.loc[strike]):
        mid = (o["bid"] + o["ask"]) / 2
        if o["bid"] <= 0 or (o["ask"] - o["bid"]) > 0.5 * mid:
            return None  # no real market, so the number would be noise
        total += mid
    return {"pct": total / price * 100, "expiry": expiry}


def _company(row):
    t = yf.Ticker(row["Ticker"])
    info = t.info  # if this fails the company is listed as missing
    if not info.get("currentPrice"):
        raise ValueError("no quote")
    reaction_day = row["Date"] + timedelta(days=0 if row["When"] == "Before open" else 1)
    return {
        "row": row, "info": info,
        "eps": _try(lambda: t.earnings_estimate.loc["0q"], {}),
        "revenue": _try(lambda: t.revenue_estimate.loc["0q"], {}),
        "trend": _try(lambda: t.eps_trend.loc["0q"], {}),
        "revisions": _try(lambda: t.eps_revisions.loc["0q"], {}),
        "ratings": _try(lambda: t.recommendations_summary.iloc[0], {}),
        "changes": _try(lambda: t.upgrades_downgrades, pd.DataFrame()),
        "dates": _try(lambda: _report_dates(row["Ticker"]), pd.DataFrame()),
        "news": _try(lambda: _headlines(row["Ticker"], row["Company"]), []),
        "implied": _try(lambda: _implied_move(t, info["currentPrice"], reaction_day)),
    }


def _industries(key):
    group = {key}.union(*(r for r in RELATED if key in r))
    return sorted(group)


def get_previews(monday, rows):
    """Everything for the page. rows: the week's companies as dicts."""
    companies, missing = data._parallel(
        lambda i: _company(rows[i]), range(len(rows)), workers=4)
    if rows and not companies:
        raise RuntimeError("Yahoo Finance returned no company data")

    # Who else reported in the two weeks before, or reports in the week after?
    calendar, cal_failed = _try(lambda: data.get_reporters(
        monday - timedelta(days=PEER_WINDOW), monday + timedelta(days=11)), ({}, ["all days"]))
    keys = {k for c in companies.values() if c["info"].get("industryKey")
            for k in _industries(c["info"]["industryKey"])}
    members, ind_failed = data._parallel(
        lambda k: list(yf.Industry(k).top_companies.index), sorted(keys), workers=4)

    for c in companies.values():
        me, key = c["row"]["Ticker"], c["info"].get("industryKey")
        mine = calendar.get(me, {})
        names = {mine.get("name", c["row"]["Company"])}
        peers = []
        pool = {s for k in (_industries(key) if key else []) for s in members.get(k, [])}
        for s in sorted(pool & set(calendar), key=lambda s: -calendar[s]["cap"]):
            p = calendar[s]
            gap = abs((p["quarter"] - mine.get("quarter", pd.NaT)).days) \
                if pd.notna(p["quarter"]) and pd.notna(mine.get("quarter", pd.NaT)) else None
            same_quarter = gap is not None and gap <= 35
            near = abs((p["date"] - c["row"]["Date"]).days) <= PEER_WINDOW
            if s != me and p["name"] not in names and same_quarter and near:
                names.add(p["name"])  # skips second share classes
                peers.append(s)
        c["peer_tickers"] = peers

    now = pd.Timestamp.now(tz=data.EASTERN)
    wanted = {s for c in companies.values() for s in c["peer_tickers"]
              if calendar[s]["date"] <= now.date()}
    peer_dates, peer_failed = data._parallel(_report_dates, sorted(wanted), workers=4)

    tickers = sorted({c["row"]["Ticker"] for c in companies.values()} | set(peer_dates) | {"SPY"})
    prices = yf.download(tickers, period="3y", auto_adjust=True, progress=False)["Close"]
    if "SPY" not in prices or prices["SPY"].dropna().empty:
        raise RuntimeError("Yahoo Finance returned no prices")

    out = [_assess(c, calendar, peer_dates, prices, now) for c in companies.values()]
    notes = []
    if missing:
        notes.append("no company data for " + ", ".join(rows[i]["Ticker"] for i in missing))
    if cal_failed or ind_failed or peer_failed:
        notes.append("some competitor results are missing")
    return {"companies": out, "notes": notes, "loaded": datetime.now(timezone.utc)}


# ---------- price reactions ----------
def reaction(prices, ticker, when):
    """(first trading day after the report, % move that day, % move of the S&P 500 fund).

    Reports at or after 4 pm move the next day's price; earlier ones move the same day's.
    """
    if ticker not in prices:
        return None
    s = prices[[ticker, "SPY"]].dropna() if ticker != "SPY" else prices[["SPY"]].dropna()
    day = pd.Timestamp(when.date())
    after_close = when.time() >= time(16, 0)
    later = s.index > day if after_close else s.index >= day
    if not later.any() or later.all():
        return None
    i = int(later.argmax())
    if (s.index[i] - day).days > 5:
        return None
    move = (s.iloc[i] / s.iloc[i - 1] - 1) * 100
    return s.index[i], float(move[ticker]), float(move["SPY"])


# ---------- ratings ----------
def _num(source, key):
    v = pd.to_numeric(source.get(key), errors="coerce")  # Yahoo sometimes sends "Infinity"
    return float(v) if v is not None and pd.notna(v) and abs(v) != float("inf") else None


def _check(checks, value, high, low, text):
    """Adds (+1/0/-1, text) when the value is known."""
    if value is not None and pd.notna(value):
        checks.append((1 if value >= high else -1 if value <= low else 0, text.format(value)))


def _rate(checks, names, minimum):
    if len(checks) < minimum:
        return "Not enough data"
    total = sum(c[0] for c in checks)
    return names[0] if total >= 2 else names[2] if total <= -2 else names[1]


def _year_ago_eps(c):
    """The profit actually reported a year earlier, on the same basis as the forecasts.

    Yahoo's own "yearAgoEps" sometimes includes one-off items that forecasts leave out
    (Ciena: 0.13 instead of 0.91), so it is only the fallback.
    """
    if not c["dates"].empty:
        for d, eps in c["dates"]["Reported EPS"].dropna().items():
            if 335 <= (c["row"]["Date"] - d.date()).days <= 395:
                return float(eps)
    return _num(c["eps"], "yearAgoEps")


def rate_expectations(c, vs_market_3m):
    checks = []
    now, year_ago = _num(c["eps"], "avg"), _year_ago_eps(c)
    if now is not None and year_ago is not None:
        if year_ago > 0:
            _check(checks, (now / year_ago - 1) * 100, 15, 0,
                   "Profit per share expected to change {:+.0f}% from a year ago")
        else:  # a % change from a loss is meaningless
            checks.append(((now > 0) - (now < year_ago),
                           f"Earnings per share expected at {now:.2f}, versus {year_ago:.2f} "
                           "a year ago"))
    g = _num(c["revenue"], "growth")
    _check(checks, None if g is None else g * 100, 10, 0,
           "Sales expected to change {:+.0f}% from a year ago")
    old = _num(c["trend"], "90daysAgo")
    if now is not None and old is not None and abs(old) >= 0.05:
        _check(checks, (now - old) / abs(old) * 100, 2, -2,
               "Analysts' profit forecast has moved {:+.1f}% in 90 days")
    _check(checks, vs_market_3m, 10, -10,
           "Stock is {:+.0f} points versus the S&P 500 over 3 months")
    pe = _num(c["info"], "forwardPE")
    if pe is not None and pe > 0:
        _check(checks, pe, 30, 15, "Price is {:.0f} times next year's expected profit")
    r = c["ratings"]
    counts = [_num(r, k) or 0 for k in ("strongBuy", "buy", "hold", "sell", "strongSell")]
    if sum(counts) >= 3:
        _check(checks, sum(counts[:2]) / sum(counts) * 100, 75, 40,
               "{:.0f}% of " + f"{sum(counts):.0f} analysts rate it a buy")
    return _rate(checks, ("High", "Moderate", "Low"), 4), checks


def rate_sentiment(c, vs_market_1m):
    checks = []
    ch = c["changes"]
    if not ch.empty:
        # Yahoo's list can run weeks behind, so nothing listed means unknown, not zero.
        recent = ch[ch.index >= pd.Timestamp.now() - pd.Timedelta(days=60)]
        for column, up, down, text in (
                ("Action", "up", "down", "Analyst upgrades: {}, downgrades: {} (60 days)"),
                ("priceTargetAction", "Raises", "Lowers",
                 "Price targets raised: {}, lowered: {} (60 days)")):
            if column in recent:
                a, b = (int((recent[column] == x).sum()) for x in (up, down))
                if a or b:
                    checks.append(((a > b) - (a < b), text.format(a, b)))
    up, down = _num(c["revisions"], "upLast30days"), _num(c["revisions"], "downLast30days")
    if up is not None and down is not None:
        checks.append(((up > down) - (up < down),
                       f"Profit forecasts raised: {up:.0f}, cut: {down:.0f} (30 days)"))
    if len(c["news"]) >= 3:
        good = sum(n["tone"] > 0 for n in c["news"])
        bad = sum(n["tone"] < 0 for n in c["news"])
        checks.append((1 if good >= bad + 2 else -1 if bad >= good + 2 else 0,
                       f"Headlines: {good} positive and {bad} negative out of {len(c['news'])}"))
    _check(checks, vs_market_1m, 5, -5, "Stock is {:+.0f} points versus the S&P 500 over 1 month")
    short = _num(c["info"], "shortPercentOfFloat")
    if short is not None:
        checks.append((-1 if short >= 0.10 else 0,
                       f"{short * 100:.1f}% of tradable shares are sold short"))
    return _rate(checks, ("Positive", "Mixed", "Negative"), 3), checks


def rate_financials(c):
    checks, i = [], c["info"]
    for key, hi, lo, text in (
            ("revenueGrowth", 10, 0, "Sales changed {:+.0f}% in the latest quarter from a year earlier"),
            ("operatingMargins", 15, 3, "Operating margin is {:.0f}%")):
        v = _num(i, key)
        _check(checks, None if v is None else v * 100, hi, lo, text)
    if i.get("sector") != "Financial Services":  # cash flow and debt mean something else for banks
        fcf, rev = _num(i, "freeCashflow"), _num(i, "totalRevenue")
        if fcf is not None and rev:
            _check(checks, fcf / rev * 100, 10, 0, "Free cash flow is {:.0f}% of sales")
        debt, cash, ebitda = (_num(i, k) for k in ("totalDebt", "totalCash", "ebitda"))
        if debt is not None and cash is not None:
            if cash >= debt:
                checks.append((1, "More cash than debt"))
            elif ebitda and ebitda > 0:
                x = (debt - cash) / ebitda
                checks.append((-1 if x >= 4 else 0,
                               f"Debt after cash is {x:.1f} times yearly operating earnings (EBITDA)"))
            else:
                checks.append((-1, "More debt than cash, without positive operating earnings"))
    return _rate(checks, ("Strong", "Average", "Weak"), 3), checks


def _similarity(prices, a, b):
    """How closely two stocks moved together over a year, ignoring market-wide moves."""
    if a not in prices or b not in prices:
        return 0
    r = prices[[a, b, "SPY"]].tail(252).pct_change(fill_method=None).dropna()
    if len(r) < 60:
        return 0
    return (r[a] - r["SPY"]).corr(r[b] - r["SPY"])


def _versus_market(prices, ticker, months):
    if ticker not in prices:
        return None
    s = prices[[ticker, "SPY"]].dropna()
    old = s[s.index <= prices.index[-1] - pd.DateOffset(months=months)]
    if old.empty:
        return None
    r = (s.iloc[-1] / old.iloc[-1] - 1) * 100
    return float(r[ticker] - r["SPY"])


# ---------- putting one company together ----------
def _assess(c, calendar, peer_dates, prices, now):
    row, ticker = c["row"], c["row"]["Ticker"]
    dates = c["dates"]
    out = {"ticker": ticker, "company": row["Company"], "date": row["Date"], "when": row["When"],
           "industry": c["info"].get("industry") or "Unknown", "news": c["news"],
           "implied": c["implied"], "result": None, "date_note": None}

    # Yahoo's own date for this report, if it has one near Nasdaq's.
    report = None
    if not dates.empty:
        near = [d for d in dates.index if abs((d.date() - row["Date"]).days) <= 5]
        if near:
            report = min(near, key=lambda d: abs((d.date() - row["Date"]).days))
            if report.date() != row["Date"]:
                out["date_note"] = f"Yahoo lists {report:%A, %B %-d} instead."
        else:
            ahead = [d for d in dates.index if d > now]
            if ahead:
                out["date_note"] = (f"Yahoo lists the next report as {min(ahead):%B %-d, %Y}, "
                                    "so this one may not happen this week.")
    doubtful = report is None and out["date_note"] is not None

    fallback = datetime.combine(row["Date"], time(8 if row["When"] == "Before open" else 16),
                                tzinfo=data.EASTERN)
    moment = report if report is not None else pd.Timestamp(fallback)
    got_eps = report is not None and pd.notna(dates.loc[report, "Reported EPS"])
    out["reported"] = not doubtful and (got_eps or moment <= now)

    # Past reports
    past = []
    for d, r in dates.iterrows():
        if pd.isna(r["Reported EPS"]) or pd.isna(r["EPS Estimate"]) or d == report:
            continue
        move = reaction(prices, ticker, d)
        if move:
            past.append({"Report": d.date(), "Expected EPS": r["EPS Estimate"],
                         "Actual EPS": r["Reported EPS"],
                         "Beat": r["Reported EPS"] > r["EPS Estimate"],
                         "Stock move": move[1], "S&P 500 move": move[2]})
    out["past"] = pd.DataFrame(past[-8:])

    if out["reported"] and report is not None:
        r, move = dates.loc[report], reaction(prices, ticker, report)
        out["result"] = {"expected": r["EPS Estimate"], "actual": r["Reported EPS"],
                         "move": move[1] if move else None}

    out["financials"], out["financial_checks"] = rate_financials(c)
    out["sentiment"], out["sentiment_checks"] = rate_sentiment(c, _versus_market(prices, ticker, 1))
    if doubtful:
        out["expectations"], out["expectation_checks"] = "Date unclear", []
    elif out["reported"]:
        # Yahoo's "current quarter" may already mean the next one.
        out["expectations"], out["expectation_checks"] = "Already reported", []
    else:
        out["expectations"], out["expectation_checks"] = \
            rate_expectations(c, _versus_market(prices, ticker, 3))
    if doubtful or out["reported"]:
        out["implied"] = None

    # Competitors
    peers, upcoming = [], []
    for s in c["peer_tickers"]:
        p = calendar[s]
        df = peer_dates.get(s)
        hit = [] if df is None else [
            d for d in df.index if abs((d.date() - p["date"]).days) <= 3 and d <= now
            and pd.notna(df.loc[d, "Reported EPS"])]
        if not hit:
            if p["date"] >= now.date() and p["cap"] >= MIN_UPCOMING_CAP:
                upcoming.append(f"{p['name']} ({p['date']:%b %-d})")
            continue
        d = hit[-1]
        theirs = reaction(prices, s, d)
        # Only reports that came before this company's own can have influenced it beforehand.
        if theirs is None or d >= moment:
            continue
        alike = _similarity(prices, ticker, s)
        if not alike >= MIN_CORRELATION:
            continue
        ours = reaction(prices, ticker, d)
        peers.append({"Ticker": s, "Competitor": p["name"], "Reported": d.date(),
                      "Expected EPS": df.loc[d, "EPS Estimate"],
                      "Actual EPS": df.loc[d, "Reported EPS"],
                      "Their stock": theirs[1],
                      f"{ticker} that day": ours[1] if ours else None,
                      "S&P 500 that day": theirs[2], "_day": theirs[0], "_alike": alike})
    peers = sorted(peers, key=lambda p: -p["_alike"])[:MAX_PEERS]
    out["peers"], out["upcoming"] = pd.DataFrame(peers), upcoming[:MAX_PEERS]
    out["peer_summary"] = None
    if peers:
        df = out["peers"]
        days = df.drop_duplicates("_day")  # two reports on one day are one move for this stock
        out["peer_summary"] = {
            "n": len(df), "beats": int((df["Actual EPS"] > df["Expected EPS"]).sum()),
            "up": int((df["Their stock"] > 0).sum()),
            "their_move": df["Their stock"].mean(),
            "our_excess": (days[f"{ticker} that day"] - days["S&P 500 that day"]).mean()}
        out["peers"] = df.drop(columns=["_day", "_alike"])
    return out


def takeaway(c):
    """Plain-language summary of one company."""
    if c["expectations"] == "Date unclear":
        return c["date_note"]
    if c["reported"]:
        r = c["result"]
        if not r or pd.isna(r["actual"]):
            return "The report time has passed, but the results aren't in the data yet."
        if pd.isna(r["expected"]):
            text = f"Reported {r['actual']:.2f} a share. No forecast is available to compare."
        else:
            verb = ("beat" if r["actual"] > r["expected"] else
                    "missed" if r["actual"] < r["expected"] else "matched")
            text = (f"Reported {r['actual']:.2f} a share, which {verb} the "
                    f"{r['expected']:.2f} expected.")
        return text + (f" The stock moved {r['move']:+.1f}% on the first trading day after."
                       if r["move"] is not None else " The stock hasn't traded on it yet.")
    text = {
        "High": "Expectations are high. A small beat may not be enough, and a miss could hurt.",
        "Moderate": "Expectations are moderate, so the result itself should matter most.",
        "Low": "Expectations are low. Results that are merely decent could be well received.",
    }.get(c["expectations"], "There isn't enough analyst coverage to judge expectations.")
    p = c["past"]
    if len(p) >= 4:
        fell = int((p["Beat"] & (p["Stock move"] < 0)).sum())
        text += f" It beat profit forecasts in {int(p['Beat'].sum())} of its last {len(p)} reports"
        text += f", but the stock fell after {fell} of those beats." if fell else "."
    return text
