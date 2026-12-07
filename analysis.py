"""Turns the raw numbers into "what does this environment usually mean?"

1. Each reading is sorted into a bucket (e.g. inflation "hot" at 3%+).
2. PLAYBOOK holds the conventional market view for each bucket.
3. history_table() checks what actually happened after past months that fell
   in the same bucket, so the conventional view can be compared with the record.

Edit the thresholds in the bucket functions and the PLAYBOOK text to taste.
"""
import pandas as pd

GROUPS = ["Large caps", "Small caps", "Growth / tech", "Financials", "Energy",
          "Defensives", "Utilities & real estate", "Long-term bonds", "Cash", "Gold"]


# ---------- helpers ----------
def last(s):
    return float(s.dropna().iloc[-1])


def yoy(s):
    """Year-over-year % change for a monthly series -> (series, is_estimate).

    A month that was never published (October 2025 CPI, for example) is filled
    in from its neighbours so it can serve as the year-ago comparison.
    """
    raw = s.dropna().asfreq("MS")
    filled = raw.interpolate(limit_area="inside")
    out = ((filled / filled.shift(12) - 1) * 100)[raw.notna()].dropna()
    estimated = len(raw) > 12 and pd.isna(raw.iloc[-13])
    return out, estimated


# ---------- buckets ----------
def fed_bucket(change_6m):
    return "raising" if change_6m >= 0.15 else "cutting" if change_6m <= -0.15 else "holding"


def long_rate_bucket(x):
    return "high" if x >= 4.5 else "low" if x < 3 else "middle"


def inflation_bucket(x):
    return "hot" if x >= 3 else "low" if x < 1.5 else "near target"


def curve_bucket(x):
    return "inverted" if x < 0 else "flat" if x < 1 else "steep"


def sentiment_bucket(x):
    return "gloomy" if x < 65 else "upbeat" if x >= 90 else "average"


def growth_bucket(gdp):
    return "strong" if gdp >= 2.5 else "weak" if gdp < 1 else "moderate"


def jobs_bucket(sahm, payrolls_3m):
    if sahm >= 0.5:
        return "recession signal"
    if sahm >= 0.3 or payrolls_3m < 0:
        return "weakening"
    return "cool" if payrolls_3m < 75 else "solid"


def credit_bucket(high_yield, change_3m, ccc):
    """Calm needs a low premium that isn't climbing, for the riskiest tier too."""
    if high_yield >= 5:
        return "stressed"
    if ccc >= 10 or change_3m >= 0.5:
        return "strained"
    return "calm" if high_yield < 3.5 else "normal"


def vix_bucket(x):
    return "fearful" if x >= 30 else "nervous" if x >= 20 else "calm"


# ---------- conventional view ----------
# (factor, bucket): (headline, explanation, {group: +1 helped / -1 hurt})
PLAYBOOK = {
    ("Fed", "raising"): (
        "The Fed is raising rates",
        "Higher short-term rates lift borrowing costs. Small companies usually feel it first "
        "because more of their debt is floating-rate or due soon. Large companies often have "
        "long-dated fixed debt and cash that earns more. Stocks can still rise during hikes "
        "when growth is strong; the damage tends to come when hikes go on long enough to slow "
        "the economy.",
        {"Small caps": -1, "Utilities & real estate": -1, "Long-term bonds": -1, "Cash": 1}),
    ("Fed", "cutting"): (
        "The Fed is cutting rates",
        "Why the Fed is cutting matters most. Cuts without a recession have usually been good "
        "for stocks, small caps included. Cuts made because a recession is starting (2001, "
        "2007) came before large losses. Bonds have tended to do well either way.",
        {"Small caps": 1, "Growth / tech": 1, "Utilities & real estate": 1,
         "Long-term bonds": 1, "Cash": -1, "Gold": 1}),
    ("Fed", "holding"): (
        "The Fed is on hold",
        "With policy steady, earnings and economic data tend to drive markets more than the "
        "Fed does. Attention shifts to which way the next move will go.",
        {"Large caps": 1}),
    ("Long-term rates", "high"): (
        "Long-term rates are high",
        "Bonds paying this much compete with stocks and weigh on valuations. Expensive growth "
        "stocks, real estate and indebted small companies are the most exposed. Cash-rich "
        "large companies cope better, and savers finally earn a decent income.",
        {"Small caps": -1, "Growth / tech": -1, "Utilities & real estate": -1, "Cash": 1}),
    ("Long-term rates", "middle"): (
        "Long-term rates are in a middle range",
        "Neither a big drag on valuations nor a big support. Direction matters more than level.",
        {}),
    ("Long-term rates", "low"): (
        "Long-term rates are low",
        "Low yields push investors toward stocks and support high valuations, especially for "
        "growth companies. Banks tend to earn less on lending.",
        {"Large caps": 1, "Growth / tech": 1, "Utilities & real estate": 1,
         "Financials": -1, "Cash": -1}),
    ("Inflation", "hot"): (
        "Inflation is well above the Fed's 2% goal",
        "Hot inflation limits the Fed's room to cut. Companies that can raise prices hold up "
        "best. Energy often does well because it is part of what is getting more expensive. "
        "Long-term bonds usually suffer, and they cushion stock losses less reliably.",
        {"Energy": 1, "Gold": 1, "Long-term bonds": -1, "Small caps": -1}),
    ("Inflation", "near target"): (
        "Inflation is close to normal",
        "Moderate inflation is the friendliest backdrop for stocks: companies can still grow "
        "sales, and the Fed is free to cut if the economy weakens.",
        {"Large caps": 1, "Small caps": 1, "Growth / tech": 1}),
    ("Inflation", "low"): (
        "Inflation is very low",
        "Good for bonds and for growth stocks. If it reflects weak demand, it can also be a "
        "warning about company profits.",
        {"Long-term bonds": 1, "Growth / tech": 1, "Energy": -1}),
    ("Yield curve", "inverted"): (
        "The yield curve is inverted",
        "Short-term rates above long-term rates have come before most US recessions, often by "
        "a year or more, but the timing is unreliable: the 2022-24 inversion was not followed "
        "by a prompt recession. Bank lending margins get squeezed.",
        {"Financials": -1, "Small caps": -1, "Defensives": 1, "Long-term bonds": 1}),
    ("Yield curve", "flat"): (
        "The yield curve is positive but fairly flat",
        "Not a recession signal by itself. It is common later in an expansion, and gives banks "
        "only a modest benefit.",
        {}),
    ("Yield curve", "steep"): (
        "The yield curve is steep",
        "Typical of early recoveries. Banks earn more from lending, and economically sensitive "
        "and smaller companies have often led.",
        {"Financials": 1, "Small caps": 1}),
    ("Growth", "strong"): (
        "Economic growth is strong",
        "Strong growth supports profits and can offset the drag from high rates. Economically "
        "sensitive sectors usually benefit most. GDP is backward-looking and gets revised.",
        {"Large caps": 1, "Small caps": 1, "Financials": 1, "Energy": 1}),
    ("Growth", "moderate"): (
        "Economic growth is moderate",
        "Enough to support profits without adding much inflation pressure.",
        {"Large caps": 1}),
    ("Growth", "weak"): (
        "Economic growth is weak",
        "Profits come under pressure. Investors usually favour steady businesses and quality "
        "bonds over small and economically sensitive companies.",
        {"Small caps": -1, "Financials": -1, "Energy": -1, "Defensives": 1,
         "Long-term bonds": 1}),
    ("Jobs", "solid"): (
        "The job market is solid",
        "Steady hiring supports spending and profits. With high inflation, it also gives the "
        "Fed less reason to cut.",
        {"Large caps": 1, "Small caps": 1}),
    ("Jobs", "cool"): (
        "Hiring is slow, but unemployment is not flashing a warning",
        "Employers are adding few jobs without large layoffs. That can last, but leaves less "
        "cushion if demand drops. Watch weekly jobless claims for the first sign of change.",
        {}),
    ("Jobs", "weakening"): (
        "The job market is weakening",
        "Job losses or rising unemployment tend to feed on themselves. Defensive sectors and "
        "quality bonds have usually held up better.",
        {"Small caps": -1, "Defensives": 1, "Long-term bonds": 1}),
    ("Jobs", "recession signal"): (
        "Unemployment has risen enough to signal a recession",
        "The Sahm rule has triggered. It has gone with nearly every modern US recession, with "
        "a possible false alarm in 2024. Small caps and cyclicals usually fall most, and "
        "stocks often bottom before the economy does.",
        {"Large caps": -1, "Small caps": -1, "Financials": -1, "Energy": -1,
         "Defensives": 1, "Long-term bonds": 1, "Gold": 1}),
    ("Credit", "calm"): (
        "Lenders are relaxed",
        "Risky companies are borrowing at only a small premium, so bond investors see little "
        "default risk. That is supportive, but leaves room for a sharp reaction to bad news.",
        {"Large caps": 1, "Small caps": 1}),
    ("Credit", "normal"): (
        "Credit conditions are normal",
        "Lenders want some extra yield for risk, but there is no sign of stress.",
        {}),
    ("Credit", "strained"): (
        "Credit looks fine overall, but strain is showing",
        "The average risky borrower is still getting funded, but the premium is climbing or the "
        "weakest companies are paying far more. Trouble often starts in that weakest tier. "
        "It matters most for small and heavily indebted companies.",
        {"Small caps": -1, "Defensives": 1}),
    ("Credit", "stressed"): (
        "Credit markets are stressed",
        "Lenders are demanding much more to fund risky companies. That hits indebted and small "
        "companies hardest, and has often come with recessions or market shocks.",
        {"Small caps": -1, "Financials": -1, "Large caps": -1, "Defensives": 1, "Cash": 1}),
    ("Volatility", "calm"): (
        "Stock investors are calm",
        "Low volatility tends to persist and usually goes with rising markets. It says little "
        "about when a shock will come.",
        {"Large caps": 1}),
    ("Volatility", "nervous"): (
        "Stock investors are nervous",
        "Expect bigger daily moves in both directions. Defensive sectors often hold up better "
        "in the short run.",
        {"Defensives": 1}),
    ("Volatility", "fearful"): (
        "Stock investors are fearful",
        "Spikes this high usually happen during sell-offs. Returns over the following year "
        "have often been good, but prices can fall a lot further first.",
        {"Defensives": 1, "Cash": 1}),
    ("Consumer mood", "gloomy"): (
        "Consumers are gloomy",
        "Very low confidence can lead to weaker spending. As a market signal it has often "
        "worked in reverse, with low points coming before better-than-average stock returns.",
        {"Defensives": 1}),
    ("Consumer mood", "average"): (
        "Consumer mood is average", "No strong signal for markets.", {}),
    ("Consumer mood", "upbeat"): (
        "Consumers are upbeat",
        "Good for spending now. Very high confidence tends to appear later in expansions, when "
        "much of the good news is already in prices.",
        {"Large caps": 1}),
}

REGIMES = {
    (True, True): ("Growing economy, hot inflation",
                   "Profits are usually fine in this mix, but interest rates tend to stay high. "
                   "Large, cash-rich companies and energy usually fare better than small caps, "
                   "real estate and long-term bonds. The main risk is the Fed tightening until "
                   "growth cracks."),
    (True, False): ("Growing economy, contained inflation",
                    "Historically the friendliest mix for stocks. Gains tend to be broad, small "
                    "caps included, because profits grow without the Fed having to push back."),
    (False, True): ("Weak economy, hot inflation",
                    "The hardest mix, often called stagflation. Stocks and bonds can fall "
                    "together because the Fed can't easily cut. Energy, gold and cash have "
                    "tended to hold up best, and small caps have struggled."),
    (False, False): ("Weak economy, contained inflation",
                     "The Fed has room to cut, so quality bonds and defensive sectors usually "
                     "lead at first. Small caps and cyclicals tend to lag, then rebound "
                     "sharply once a recovery is in sight."),
}


def read_environment(fred, prices=None):
    """Returns a list of signals, skipping any whose data is unavailable."""
    signals = []

    def add(factor, build):
        try:
            bucket, reading = build()
        except (KeyError, IndexError, ValueError, TypeError):
            return
        title, why, effects = PLAYBOOK[(factor, bucket)]
        signals.append({"factor": factor, "bucket": bucket, "reading": reading,
                        "title": title, "why": why, "effects": effects})

    def fed():
        s = fred["FEDFUNDS"].dropna()
        chg = s.iloc[-1] - s.iloc[-7]
        return fed_bucket(chg), f"Fed funds rate {s.iloc[-1]:.2f}%, {chg:+.2f} points in 6 months"

    def inflation():
        s, est = yoy(fred["CPIAUCSL"])
        return inflation_bucket(last(s)), (
            f"Consumer prices up {'about ' if est else ''}{last(s):.1f}% in a year")

    def jobs():
        pay = fred["PAYEMS"].dropna()
        avg = (pay.iloc[-1] - pay.iloc[-4]) / 3
        return jobs_bucket(last(fred["SAHMREALTIME"]), avg), (
            f"Unemployment {last(fred['UNRATE']):.1f}%, "
            f"{pay.iloc[-1] - pay.iloc[-2]:+,.0f}K jobs last month, "
            f"{avg:+,.0f}K a month over 3 months")

    def credit():
        s, ccc = fred["BAMLH0A0HYM2"].dropna(), last(fred["BAMLH0A3HYC"])
        before = s[s.index <= s.index[-1] - pd.DateOffset(months=3)].iloc[-1]
        return credit_bucket(s.iloc[-1], s.iloc[-1] - before, ccc), (
            f"Extra yield over Treasuries: {s.iloc[-1]:.2f} points for high-yield bonds "
            f"({s.iloc[-1] - before:+.2f} in 3 months), {ccc:.2f} for the riskiest tier")

    def simple(series, fn, text):
        return lambda: (fn(last(fred[series])), text.format(last(fred[series])))

    add("Fed", fed)
    add("Long-term rates", simple("DGS10", long_rate_bucket, "10-year Treasury yields {:.2f}%"))
    add("Inflation", inflation)
    add("Growth", simple("A191RL1Q225SBEA", growth_bucket, "Real GDP {:+.1f}%, annualized"))
    add("Jobs", jobs)
    add("Yield curve", simple("T10Y3M", curve_bucket,
                              "10-year minus 3-month: {:+.2f} points"))
    add("Credit", credit)
    if prices is not None and "^VIX" in prices:
        v = last(prices["^VIX"])
        add("Volatility", lambda: (vix_bucket(v), f"VIX at {v:.1f}"))
    add("Consumer mood", simple("UMCSENT", sentiment_bucket, "Michigan sentiment {:.1f}"))
    return signals


def regime(signals):
    b = {s["factor"]: s["bucket"] for s in signals}
    if not {"Growth", "Jobs", "Inflation"} <= set(b):
        return None
    growing = b["Growth"] != "weak" and b["Jobs"] != "recession signal"
    return REGIMES[(growing, b["Inflation"] == "hot")]


def scorecard(signals):
    rows = []
    for g in GROUPS:
        up = [s["factor"] for s in signals if s["effects"].get(g) == 1]
        down = [s["factor"] for s in signals if s["effects"].get(g) == -1]
        net = len(up) - len(down)
        view = ("▲ Usually helped" if net >= 2 else "▼ Usually hurt" if net <= -2 else
                "△ Slightly helped" if net == 1 else "▽ Slightly hurt" if net == -1 else
                "● Mixed" if up else "○ No clear signal")
        rows.append({"Group": g, "In this environment": view, "Net": net,
                     "Helped by": ", ".join(up) or "–", "Hurt by": ", ".join(down) or "–"})
    return pd.DataFrame(rows).sort_values("Net", ascending=False, kind="stable") \
        .drop(columns="Net").reset_index(drop=True)


# ---------- what actually happened ----------
def past_buckets(fred):
    """For each factor with a long record, the bucket every past month fell in.

    CPI and sentiment are shifted a month because they are published late.
    """
    def monthly(name):
        return fred[name].dropna().resample("MS").last()
    sources = {
        "Fed": lambda: monthly("FEDFUNDS").diff(6).dropna().map(fed_bucket),
        "Long-term rates": lambda: monthly("DGS10").map(long_rate_bucket),
        "Inflation": lambda: yoy(fred["CPIAUCSL"])[0].shift(1, freq="MS").map(inflation_bucket),
        "Yield curve": lambda: monthly("T10Y3M").map(curve_bucket),
        "Consumer mood": lambda: monthly("UMCSENT").shift(1, freq="MS").map(sentiment_bucket),
    }
    out = {}
    for k, f in sources.items():
        try:
            out[k] = f()
        except KeyError:
            pass
    return out


def history_table(history, buckets, bucket, names):
    """Return over the next 12 months: after matching months vs. after any month."""
    forward = (history.shift(-12) / history - 1) * 100
    rows = []
    for ticker, name in names.items():
        if ticker not in forward:
            continue
        f = forward[ticker].dropna()
        b = buckets.reindex(f.index)
        match = f[b == bucket]
        if len(match) < 12:
            continue
        hit = (b == bucket)
        rows.append({
            "Group": name,
            "Matching months": match.median(),
            "All months": f.median(),
            "Difference": match.median() - f.median(),
            "% of times positive": (match > 0).mean() * 100,
            "Months": len(match),
            "Separate periods": int((hit & ~hit.shift(fill_value=False)).sum()),
            "Since": f.index[0].year,
        })
    return pd.DataFrame(rows)


def small_vs_large(history, buckets, bucket):
    """Small minus large caps over the next 12 months, same dates for both."""
    f = ((history.shift(-12) / history - 1) * 100)[["SPY", "IWM"]].dropna()
    m = f[buckets.reindex(f.index) == bucket]
    if len(m) < 12:
        return None
    return {"small": m["IWM"].median(), "large": m["SPY"].median(),
            "small_won": (m["IWM"] > m["SPY"]).mean() * 100, "months": len(m),
            "since": f.index[0].year}


TESTABLE = {"Large caps": "SPY", "Small caps": "IWM", "Growth / tech": "QQQ",
            "Financials": "XLF", "Energy": "XLE", "Defensives": "XLP",
            "Utilities & real estate": "XLU", "Long-term bonds": "TLT", "Gold": "GLD"}


def reality_check(signals, history, past):
    """Does the record back up each conventional claim that can be tested?"""
    rows = []
    for s in signals:
        if s["factor"] not in past:
            continue
        for group, sign in s["effects"].items():
            if group not in TESTABLE:
                continue
            t = history_table(history, past[s["factor"]], s["bucket"], {TESTABLE[group]: group})
            if t.empty:
                continue
            diff = t["Difference"].iloc[0]
            verdict = ("Little difference" if abs(diff) < 1 else
                       "✓ Agrees" if diff * sign > 0 else "✗ Disagrees")
            rows.append({"Condition": s["title"], "Group": group,
                         "Usual view": "Helped" if sign > 0 else "Hurt",
                         "Versus its normal year": diff, "Record": verdict,
                         "Separate periods": t["Separate periods"].iloc[0]})
    return pd.DataFrame(rows)


def matching_years(buckets, bucket, start=1993):
    """Years containing matching months with a known 12-month outcome, as '1999-2001, 2006'."""
    end = pd.Timestamp.now() - pd.DateOffset(months=13)
    idx = buckets.index[(buckets == bucket) & (buckets.index <= end)]
    years = sorted({y for y in idx.year if y >= start})
    runs = []
    for y in years:
        if runs and y == runs[-1][1] + 1:
            runs[-1][1] = y
        else:
            runs.append([y, y])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)
