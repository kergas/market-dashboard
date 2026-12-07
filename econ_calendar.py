"""US economic reports for the week: when they come out, forecasts and results.

Nasdaq's calendar has results but needs three corrections:
- Reports are filed under the day AFTER they come out.
- Times are in standard time all year, so they are an hour early in summer.
- A day sometimes comes back blank. It is retried, then taken from the last good copy
  saved in .cache, then filled from Forex Factory,
  which has no results.
"""
import html
import json
import re
import time as clock
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

import data

EST = timezone(timedelta(hours=-5))
SAVED = Path(__file__).parent / ".cache"

# Name in either source (lower case): (name to show, 2 = major / 1 = worth knowing, why it matters)
# Anything not listed here counts as minor and is hidden unless asked for.
JOBS = "Hiring drives spending and Fed decisions"
PRICES = "Inflation decides how far the Fed can go"
WHOLESALE = "Business costs often reach shoppers later"
SPENDING = "Consumers are most of the economy"
FACTORY = "Early read on business activity; above 50 means growth"
HOUSING = "Shows how mortgage rates are biting"
FED = "Sets the cost of borrowing"
REPORTS = {
    "fed interest rate decision": ("Fed interest rate decision", 2, FED),
    "federal funds rate": ("Fed interest rate decision", 2, FED),
    "fomc statement": ("Fed statement", 2, "Explains the decision and hints at the next one"),
    "fomc economic projections": ("Fed projections", 2, "Where Fed officials see rates going"),
    "fomc press conference": ("Fed press conference", 2, "Often moves markets more than the decision"),
    "fomc meeting minutes": ("Fed meeting minutes", 2, "Detail on the last Fed debate"),
    "nonfarm payrolls": ("Jobs added", 2, JOBS),
    "non-farm employment change": ("Jobs added", 2, JOBS),
    "unemployment rate": ("Unemployment rate", 2, JOBS),
    "average hourly earnings": ("Average hourly pay", 1, "Pay growth feeds into inflation"),
    "cpi": ("Consumer prices (CPI)", 2, PRICES),
    "core cpi": ("Core CPI (no food or energy)", 2, PRICES),
    "pce price index": ("PCE prices", 2, PRICES),
    "core pce price index": ("Core PCE (the Fed's preferred gauge)", 2, PRICES),
    "ppi": ("Wholesale prices (PPI)", 2, WHOLESALE),
    "core ppi": ("Core PPI", 1, WHOLESALE),
    "gdp": ("GDP growth (annualized)", 2, "The broadest measure of the economy"),
    "retail sales": ("Retail sales", 2, SPENDING),
    "core retail sales": ("Retail sales without autos", 1, SPENDING),
    "ism manufacturing pmi": ("ISM manufacturing index", 2, FACTORY),
    "ism non-manufacturing pmi": ("ISM services index", 2, FACTORY),
    "ism services pmi": ("ISM services index", 2, FACTORY),
    "jolts job openings": ("Job openings (JOLTS)", 2, "Shows demand for workers"),
    "initial jobless claims": ("New jobless claims", 1, "Earliest sign of layoffs"),
    "unemployment claims": ("New jobless claims", 1, "Earliest sign of layoffs"),
    "adp nonfarm employment change": ("ADP private jobs", 1, JOBS),
    "adp non-farm employment change": ("ADP private jobs", 1, JOBS),
    "cb employment trends index": ("Employment trends index", 1, "Hints at where hiring is heading"),
    "michigan consumer sentiment": ("Consumer sentiment (Michigan)", 1, SPENDING),
    "prelim uom consumer sentiment": ("Consumer sentiment (Michigan)", 1, SPENDING),
    "revised uom consumer sentiment": ("Consumer sentiment (Michigan)", 1, SPENDING),
    "michigan 1-year inflation expectations": ("Expected inflation, 1 year (Michigan)", 1, PRICES),
    "ny fed 1-year consumer inflation expectations":
        ("Expected inflation, 1 year (NY Fed)", 1, PRICES),
    "cb consumer confidence": ("Consumer confidence", 1, SPENDING),
    "personal income": ("Personal income", 1, SPENDING),
    "personal spending": ("Personal spending", 1, SPENDING),
    "consumer credit": ("Consumer borrowing", 1, "Shows how much shoppers lean on debt"),
    "durable goods orders": ("Durable goods orders", 1, "Shows business investment"),
    "factory orders": ("Factory orders", 1, "Shows demand for manufactured goods"),
    "industrial production": ("Industrial production", 1, "Factory, mine and utility output"),
    "s&p global manufacturing pmi": ("S&P manufacturing index", 1, FACTORY),
    "s&p global services pmi": ("S&P services index", 1, FACTORY),
    "housing starts": ("Housing starts", 1, HOUSING),
    "building permits": ("Building permits", 1, HOUSING),
    "existing home sales": ("Existing home sales", 1, HOUSING),
    "new home sales": ("New home sales", 1, HOUSING),
    "trade balance": ("Trade balance", 1, "Feeds into GDP; sensitive to tariffs"),
    "nfib small business optimism": ("Small business optimism", 1, "Small firms feel rates first"),
    "nfib small business index": ("Small business optimism", 1, "Small firms feel rates first"),
    "nonfarm productivity": ("Worker productivity", 1, "Higher output per hour eases inflation"),
    "prelim nonfarm productivity": ("Worker productivity", 1, "Higher output per hour eases inflation"),
    "revised nonfarm productivity": ("Worker productivity", 1, "Higher output per hour eases inflation"),
    "unit labor costs": ("Labor cost per unit", 1, "Pay growth feeds into inflation"),
    "prelim unit labor costs": ("Labor cost per unit", 1, "Pay growth feeds into inflation"),
    "revised unit labor costs": ("Labor cost per unit", 1, "Pay growth feeds into inflation"),
    "federal budget balance": ("Federal budget balance", 1, "Larger deficits mean more Treasury borrowing"),
    "atlanta fed gdpnow": ("GDP estimate (Atlanta Fed)", 1, "Running estimate of current growth"),
    "beige book": ("Fed Beige Book", 1, "Business conditions around the country"),
    "crude oil inventories": ("Crude oil inventories", 1, "Moves oil and energy stocks"),
}
# Published as a % change from the month before and, often, from a year before.
CHANGES = {"cpi", "core cpi", "pce price index", "core pce price index", "ppi", "core ppi",
           "retail sales", "core retail sales", "average hourly earnings", "industrial production"}


def number(text):
    """'-119.40B' -> -119400000000.0; text without a number -> None."""
    m = re.fullmatch(r"(-?[\d,]*\.?\d+)\s*([KMBT%]?)", text or "")
    if not m:
        return None
    scale = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}.get(m[2], 1)
    return float(m[1].replace(",", "")) * scale


def _clean(text):
    return html.unescape(text or "").replace("\xa0", " ").strip()


def _event(when, day, raw, period, actual, forecast, previous):
    key = raw.lower()
    name, level, why = REPORTS.get(key, (raw, 0, ""))
    if period:
        name += {"m": ", from a month earlier", "y": ", from a year earlier"}[period]
    return {"day": day, "when": when, "name": name, "level": level, "why": why,
            "actual": actual, "forecast": forecast, "previous": previous}


def _save(name, rows):
    SAVED.mkdir(exist_ok=True)
    for old in SAVED.glob("*.json"):
        if clock.time() - old.stat().st_mtime > 30 * 86400:
            old.unlink(missing_ok=True)
    part = SAVED / (name + ".part")
    part.write_text(json.dumps(rows))
    part.replace(SAVED / (name + ".json"))


def _saved(name, max_hours):
    f = SAVED / (name + ".json")
    if f.exists() and clock.time() - f.stat().st_mtime < max_hours * 3600:
        return json.loads(f.read_text())
    return None


def _nasdaq_rows(day):
    r = requests.get("https://api.nasdaq.com/api/calendar/economicevents",
                     params={"date": (day + timedelta(days=1)).isoformat()},
                     headers=data.BROWSER, timeout=25)
    r.raise_for_status()
    return (r.json().get("data") or {}).get("rows") or []


def _nasdaq_day(day):
    everything = None
    for wait in (0, 1):  # blanks tend to last a while, so more tries only slow the page
        clock.sleep(wait)
        try:
            everything = _nasdaq_rows(day)
        except (requests.RequestException, ValueError):
            continue
        if everything:  # even quiet US days list other countries
            _save(f"nasdaq-{day}", everything)
            break
    everything = everything or _saved(f"nasdaq-{day}", 24 * 30)
    if not everything:
        raise ValueError("blank day")
    rows = [{k: _clean(x.get(k)) for k in ("gmt", "eventName", "actual", "consensus", "previous")}
            for x in everything if x.get("country") == "United States"]
    out = []
    for x in rows:
        when = None
        if re.fullmatch(r"\d\d:\d\d", x["gmt"]):
            when = datetime.combine(day, time.fromisoformat(x["gmt"]), EST).astimezone(data.EASTERN)
        key, period = x["eventName"].lower(), None
        if key in CHANGES:
            twins = [t for t in rows if t["eventName"].lower() == key]
            period = "y" if len(twins) == 2 and x is _yearly(twins) else "m"
        e = _event(when, day, x["eventName"], period, x["actual"], x["consensus"], x["previous"])
        # Housing reports list a level and a % change under one name.
        if not period and e["level"] and "%" in x["previous"] and any(
                t["eventName"] == x["eventName"] and t["previous"] and "%" not in t["previous"]
                for t in rows):
            e["name"] += ", change"
        out.append(e)
    return out


def _yearly(pair):
    """Nasdaq lists monthly and yearly changes under one name. Which one is yearly?

    The yearly one is sometimes the only one with two decimals. Otherwise it is the
    bigger number, since it covers 12 months.
    """
    two = [x for x in pair if re.search(r"\.\d\d%", x["previous"] or x["actual"])]
    if len(two) == 1:
        return two[0]
    return max(pair, key=lambda x: abs(number(x["previous"]) or number(x["actual"]) or 0))


def get_calendar(monday):
    """(events, days Nasdaq had nothing for)"""
    days = [monday + timedelta(days=i) for i in range(5)]
    good, gaps = data._parallel(_nasdaq_day, days, workers=3)
    return [e for d in days for e in good.get(d, [])], gaps


def _same_unit(forecast, previous):
    """Fixes slips like a 3.65B forecast for something that was 3.75M last time."""
    f, p = number(forecast), number(previous)
    if f and p and forecast[-1] in "KMBT" and previous[-1] in "KMBT" \
            and not 0.01 < abs(f / p) < 100:
        return forecast[:-1] + previous[-1]
    return forecast


def get_backup():
    """This week's US events from Forex Factory: forecasts but no results."""
    rows = _saved("forexfactory", 3)  # it refuses frequent requests
    if rows is None:
        try:
            r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                             headers=data.BROWSER, timeout=20)
            r.raise_for_status()
            rows = r.json()
            _save("forexfactory", rows)
        except (requests.RequestException, ValueError):
            rows = _saved("forexfactory", 24 * 7)
            if rows is None:
                raise
    out = []
    for x in rows:
        if x["country"] != "USD":
            continue
        when = datetime.fromisoformat(x["date"]).astimezone(data.EASTERN)
        m = re.fullmatch(r"(.*?)(?: ([myq])/[myq])?", x["title"])
        period = m[2] if m[1].lower() in CHANGES and m[2] in ("m", "y") else None
        out.append(_event(when, when.date(), m[1], period, "",
                          _same_unit(x["forecast"], x["previous"]), x["previous"]))
    return out


def combine(events, gaps, backup):
    filled = events + [e for e in backup if e["day"] in gaps]
    last = datetime.max.replace(tzinfo=timezone.utc) - timedelta(days=2)
    return sorted(filled, key=lambda e: (e["day"], e["when"] or last, -e["level"]))


def outcome(e, now):
    """Plain-language status of one report."""
    if e["actual"]:
        a, f = number(e["actual"]), number(e["forecast"])
        if a is None or f is None:
            return "Out"
        return "Above forecast" if a > f else "Below forecast" if a < f else "Matched forecast"
    if e["when"] is None:
        return "–"
    if e["when"] > now:
        return "Scheduled"
    # Speeches and statements never have a number to wait for.
    return "Due, no number yet" if e["forecast"] or e["previous"] else "Out"


def table(events, now, with_day=True):
    return pd.DataFrame([{
        **({"Day": f"{e['day']:%a, %b %-d}"} if with_day else {}),
        "Time (ET)": f"{e['when']:%-I:%M %p}" if e["when"] else "All day",
        "Report": ("★ " if e["level"] == 2 else "") + e["name"],
        "Status": outcome(e, now),
        "Result": e["actual"] or "–", "Forecast": e["forecast"] or "–",
        "Previous": e["previous"] or "–", "Why it matters": e["why"] or "–",
    } for e in events])
