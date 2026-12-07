"""The main Market & Economy page."""
from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analysis
import data
import econ_calendar
from ui import BLUE, GRAY, ORANGE, full_height, safe, show_news


# ---------- loading (cached so the sources aren't hit on every click) ----------
@st.cache_data(ttl=3600, show_spinner="Loading economic data…")
def fred_data():
    return data.get_fred()


@st.cache_data(ttl=300, show_spinner="Loading market prices…")
def price_data():
    return data.get_prices()


@st.cache_data(ttl=86400, show_spinner="Loading market history…")
def history_data():
    return data.get_monthly_history()


@st.cache_data(ttl=600, show_spinner="Loading news…")
def news_data():
    return data.get_news()


@st.cache_data(ttl=3600, show_spinner="Loading earnings calendar…")
def earnings_data(monday):
    return data.get_earnings(monday)


@st.cache_data(ttl=600, show_spinner="Loading economic calendar…")
def calendar_data(monday):
    return econ_calendar.get_calendar(monday)


@st.cache_data(ttl=600, show_spinner=False)
def calendar_backup():
    """None on failure, and cached, so that a refusal isn't followed by more requests."""
    try:
        return econ_calendar.get_backup()
    except Exception:
        return None


problems = []


def load(label, fn, *args, empty=None):
    """One source failing should never take down the page."""
    try:
        return fn(*args)
    except data.PartialData as e:
        problems.append(f"{label}: missing {', '.join(map(str, e.failed))}")
        return e.good
    except Exception as e:
        problems.append(f"{label}: unavailable ({type(e).__name__})")
        return empty


# ---------- small helpers ----------
def line_chart(series, key, unit="", height=260):
    """series: {name: pd.Series}; at most two, sharing one axis."""
    fig = go.Figure()
    for (name, s), color in zip(series.items(), (BLUE, ORANGE)):
        s = s.dropna()
        fig.add_scatter(x=s.index, y=s.values, name=name, mode="lines",
                        line=dict(color=color, width=2),
                        hovertemplate="%{y:,.2f}" + unit + f"<extra>{name}</extra>")
    fig.update_layout(height=height, margin=dict(l=0, r=8, t=8, b=0), hovermode="x unified",
                      showlegend=len(series) > 1,
                      legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0))
    fig.update_yaxes(ticksuffix=unit)
    st.plotly_chart(fig, key=key, config={"displayModeBar": False})


def pct(s, days):
    s = s.dropna()
    return (s.iloc[-1] / s.iloc[-1 - days] - 1) * 100 if len(s) > days else None


def since(s, **offset):
    """% change since a calendar offset ago (Bitcoin trades weekends, stocks don't)."""
    s = s.dropna()
    old = s[s.index <= s.index[-1] - pd.DateOffset(**offset)]
    return (s.iloc[-1] / old.iloc[-1] - 1) * 100 if len(old) else None


def market_tiles(prices, tickers):
    for col, t in zip(st.columns(len(tickers)), tickers):
        if t not in prices:
            col.metric(data.INDEXES[t], "n/a")
            continue
        s = prices[t].dropna()
        col.metric(data.INDEXES[t], f"{s.iloc[-1]:,.2f}" if s.iloc[-1] < 1000
                   else f"{s.iloc[-1]:,.0f}", f"{pct(s, 1):+.2f}%",
                   # A rising VIX means more fear, so its colours are flipped.
                   delta_color="inverse" if t == "^VIX" else "normal")


def show_reports(events, with_day=True, upcoming=False):
    df = econ_calendar.table(events, clock, with_day)
    if upcoming:
        df = df.drop(columns=["Status", "Result"])
    st.dataframe(df, hide_index=True, height=full_height(df))


def show_earnings(df):
    st.dataframe(df, hide_index=True, column_config={
        "Date": st.column_config.DateColumn(format="ddd, MMM D"),
        "Market cap ($B)": st.column_config.NumberColumn(format="%.1f"),
        "EPS forecast": st.column_config.NumberColumn(format="$%.2f"),
        "EPS a year ago": st.column_config.NumberColumn(format="$%.2f"),
        "Analysts": st.column_config.NumberColumn(format="%d"),
    })


# ---------- load everything ----------
head, button = st.columns([5, 1], vertical_alignment="bottom")
head.title("Market & Economy")
if button.button("Refresh now", width="stretch"):
    st.cache_data.clear()

monday = data.week_start()
fred = load("Economic data (FRED)", fred_data, empty={})
prices = load("Market prices (Yahoo)", price_data, empty=pd.DataFrame())
history = load("Market history (Yahoo)", history_data, empty=pd.DataFrame())
news = load("News", news_data, empty=[])
earnings = load("Earnings calendar (Nasdaq)", earnings_data, monday, empty=None)

reports, gaps = load("Economic calendar (Nasdaq)", calendar_data, monday, empty=([], []))
if gaps:
    reports = econ_calendar.combine(reports, gaps, calendar_backup() or [])
    unfilled = [d for d in gaps if not any(e["day"] == d for e in reports)]
    if unfilled:
        problems.append("Economic calendar: missing " + ", ".join(f"{d:%A}" for d in unfilled))
else:
    reports = econ_calendar.combine(reports, [], [])
clock = datetime.now(data.EASTERN)

signals = analysis.read_environment(fred, prices)
by_factor = {s["factor"]: s for s in signals}
regime = analysis.regime(signals)
score = analysis.scorecard(signals)
past = analysis.past_buckets(fred)

if "SPY" in prices:
    st.caption(f"Stock prices as of {prices['SPY'].dropna().index[-1]:%A, %B %-d}. "
               "Quotes can be delayed. Economic data is the latest published.")
if problems:
    st.warning("Some data didn't load. The rest of the page still works. "
               + safe("; ".join(problems)))

tabs = st.tabs(["Overview", "What it usually means", "Economy", "Markets", "News", "Earnings",
                "Economic calendar"])

# ---------- overview ----------
with tabs[0]:
    if not prices.empty:
        market_tiles(prices, ["^GSPC", "^IXIC", "^DJI", "^RUT", "^VIX"])

    st.subheader(f"The environment: {regime[0].lower()}" if regime else "The environment")
    if regime:
        st.write(regime[1])
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("**Where things stand**")
        for s in signals:
            st.markdown(f"- **{s['title']}.** {safe(s['reading'])}")
    with right:
        st.markdown("**Who this usually helps and hurts**")
        st.dataframe(score[["Group", "In this environment"]], hide_index=True,
                     height=full_height(score))
        st.caption("A count of conventional rules of thumb, not a forecast. "
                   "The next tab explains each one and checks it against history.")

    st.subheader(f"Economic reports today, {clock:%A, %B %-d}")
    todays = [e for e in reports if e["day"] == clock.date() and e["level"]]
    if todays:
        show_reports(todays, with_day=False)
    elif clock.weekday() >= 5:
        st.write("No reports come out on weekends.")
    else:
        st.write("No notable reports are listed for today.")
    ahead = [e for e in reports if e["day"] > clock.date() and e["level"]]
    st.subheader("Still to come this week" if clock.weekday() < 5 else "Coming up next week")
    if ahead:
        show_reports(ahead, upcoming=True)
        st.caption("★ marks the reports that move markets most. Times are Eastern. "
                   "See the Economic calendar tab for the whole week.")
    else:
        st.write("No more notable reports are listed.")

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Latest market news")
        show_news(news[:6])
        if not news:
            st.write("No recent market headlines.")
    with right:
        st.subheader(f"Biggest earnings, week of {monday:%B %-d}")
        if earnings is None:
            st.write("The earnings calendar didn't load.")
        elif earnings.empty:
            st.write("No companies are listed.")
        else:
            show_earnings(earnings.head(8)[["Date", "When", "Ticker", "Company"]])

# ---------- analysis ----------
with tabs[1]:
    st.subheader("Scorecard")
    st.write("Each condition below counts as one point for or against a group.")
    st.dataframe(score, hide_index=True, height=full_height(score))

    st.subheader("Why")
    for s in signals:
        with st.expander(f"**{s['title']}** · {safe(s['reading'])}"):
            st.write(s["why"])
            up = [g for g, v in s["effects"].items() if v > 0]
            down = [g for g, v in s["effects"].items() if v < 0]
            if up:
                st.markdown("▲ **Usually helps:** " + ", ".join(up))
            if down:
                st.markdown("▼ **Usually hurts:** " + ", ".join(down))

    testable = [f for f in past if f in by_factor]
    if not history.empty and testable:
        st.subheader("Does history back this up?")
        check = analysis.reality_check(signals, history, past)
        if not check.empty:
            st.write("This tests the rules of thumb that have a long enough record. It compares "
                     "a group's return in the 12 months after similar conditions with its "
                     "return over a typical 12 months.")
            st.dataframe(check, hide_index=True, height=full_height(check), column_config={
                "Versus its normal year": st.column_config.NumberColumn(format="%+.1f pts")})

        st.subheader("What happened next in the past")
        factor = st.selectbox("Condition", testable,
                              format_func=lambda f: by_factor[f]["title"])
        bucket = by_factor[factor]["bucket"]
        names = {**data.ASSETS, **data.SECTORS}
        table = analysis.history_table(history, past[factor], bucket, names)
        if table.empty:
            st.write("There are too few similar months to compare.")
        else:
            sl = analysis.small_vs_large(history, past[factor], bucket)
            if sl:
                st.markdown(
                    f"**Small vs. large caps:** after months like this since {sl['since']}, the "
                    f"median 12-month return was **{sl['small']:.1f}%** for small caps and "
                    f"**{sl['large']:.1f}%** for large caps. Small caps came out ahead "
                    f"{sl['small_won']:.0f}% of the time.")
            t = table.iloc[::-1]
            fig = go.Figure()
            fig.add_bar(y=t["Group"], x=t["All months"], name="After any month",
                        orientation="h", marker_color=GRAY,
                        hovertemplate="%{x:.1f}%<extra>After any month</extra>")
            fig.add_bar(y=t["Group"], x=t["Matching months"], name="After months like this",
                        orientation="h", marker_color=BLUE,
                        hovertemplate="%{x:.1f}%<extra>After months like this</extra>")
            fig.update_layout(height=90 + 36 * len(t), margin=dict(l=0, r=8, t=8, b=0),
                              bargap=0.35, bargroupgap=0.1,
                              legend=dict(orientation="h", y=1.01, yanchor="bottom", x=0,
                                          traceorder="reversed"))
            fig.update_xaxes(ticksuffix="%", title="Median return over the next 12 months")
            st.plotly_chart(fig, key="history", config={"displayModeBar": False})
            with st.expander("See the numbers"):
                one = st.column_config.NumberColumn(format="%.1f%%")
                st.dataframe(table, hide_index=True, height=full_height(table), column_config={
                    "Matching months": one, "All months": one,
                    "Difference": st.column_config.NumberColumn(format="%+.1f pts"),
                    "% of times positive": st.column_config.NumberColumn(format="%.0f%%"),
                    "Since": st.column_config.NumberColumn(format="%d")})
            st.caption(
                f"Matching months fall in {analysis.matching_years(past[factor], bucket)}. "
                "Returns include dividends. Funds start in different years (see the table), so "
                "compare each group with its own gray bar. Many months belong to the same few "
                "periods, and one event such as the dot-com crash can dominate, so treat this "
                "as context and not as odds.")
    st.info("This is general education, not personal financial advice. Markets often move "
            "before the data does, and similar conditions have led to different outcomes.")

# ---------- economy ----------
with tabs[2]:
    years = st.segmented_control("Chart range", [1, 5, 10, 30], default=5,
                                 format_func=lambda y: f"{y} yr") or 5
    start = pd.Timestamp(data.today()) - pd.DateOffset(years=years)

    def fred_yoy(k):
        return lambda: analysis.yoy(fred[k])

    def plain(k, scale=1):
        return lambda: (fred[k].dropna() / scale, False)

    def monthly_change(k):
        return lambda: (fred[k].dropna().diff().dropna(), False)

    sections = {
        "Interest rates": [
            ("Fed funds rate (monthly average)", plain("FEDFUNDS"), "%", 2),
            ("10-year Treasury yield", plain("DGS10"), "%", 2),
            ("2-year Treasury yield", plain("DGS2"), "%", 2),
            ("30-year mortgage rate", plain("MORTGAGE30US"), "%", 2),
            ("Yield curve (10-year minus 3-month)", plain("T10Y3M"), " pts", 2),
            ("High-yield bond spread", plain("BAMLH0A0HYM2"), " pts", 2)],
        "Inflation (change from a year earlier)": [
            ("Consumer prices (CPI)", fred_yoy("CPIAUCSL"), "%", 1),
            ("Core CPI (no food or energy)", fred_yoy("CPILFESL"), "%", 1),
            ("Core PCE (the Fed's preferred gauge)", fred_yoy("PCEPILFE"), "%", 1)],
        "Jobs": [
            ("Unemployment rate", plain("UNRATE"), "%", 1),
            ("Jobs added per month", monthly_change("PAYEMS"), "K", 0),
            ("Weekly jobless claims", plain("ICSA", 1000), "K", 0)],
        "Growth and consumers": [
            ("Real GDP growth (annualized)", plain("A191RL1Q225SBEA"), "%", 1),
            ("Retail sales (vs. a year earlier)", fred_yoy("RSAFS"), "%", 1),
            ("Industrial production (vs. a year earlier)", fred_yoy("INDPRO"), "%", 1),
            ("Housing starts (annual rate)", plain("HOUST"), "K", 0),
            ("Consumer sentiment", plain("UMCSENT"), "", 1)],
    }
    if {"DFEDTARL", "DFEDTARU"} <= set(fred):
        st.markdown(f"The Fed's current target range is **{analysis.last(fred['DFEDTARL']):.2f}% "
                    f"to {analysis.last(fred['DFEDTARU']):.2f}%**.")
    any_estimate = False
    for section, items in sections.items():
        st.subheader(section)
        for i in range(0, len(items), 3):
            for col, (name, get, unit, dp) in zip(st.columns(3, gap="medium"), items[i:i + 3]):
                with col.container(border=True):
                    try:
                        s, estimated = get()
                        now, before = s.iloc[-1], s.iloc[-2]
                    except (KeyError, IndexError):
                        st.metric(name, "n/a")
                        continue
                    any_estimate |= estimated
                    st.metric(name, f"{now:,.{dp}f}{unit}" + (" (est.)" if estimated else ""),
                              f"{now - before:+,.{dp}f} from previous", delta_color="off")
                    # Daily and weekly series show the day; monthly ones the month.
                    gap = (s.index[-1] - s.index[-2]).days
                    label = (f"{s.index[-1]:%b %-d, %Y}" if gap < 20 else
                             f"{s.index[-1]:%B %Y}" if gap < 80 else
                             f"Q{s.index[-1].quarter} {s.index[-1].year}")
                    st.caption(label)
                    line_chart({name: s[s.index >= start]}, key="econ-" + name,
                               unit=unit if unit == "%" else "", height=170)
    if any_estimate:
        st.caption("(est.) The government didn't publish the year-ago month, so that month is "
                   "filled in from the months on either side of it.")

# ---------- markets ----------
with tabs[3]:
    if prices.empty:
        st.write("Market prices didn't load. Try Refresh now.")
    else:
        market_tiles(prices, ["^GSPC", "^IXIC", "^DJI", "^RUT"])
        market_tiles(prices, ["^VIX", "CL=F", "DX-Y.NYB", "BTC-USD"])
        if {"SPY", "IWM"} <= set(prices):
            st.subheader("Small caps vs. large caps, past year")
            pair = prices[["SPY", "IWM"]].dropna()
            pair = pair[pair.index >= pair.index[-1] - pd.DateOffset(years=1)]
            pair = (pair / pair.iloc[0] - 1) * 100
            line_chart({"Large caps (SPY)": pair["SPY"], "Small caps (IWM)": pair["IWM"]},
                       key="small-large", unit="%", height=300)

        st.subheader("Performance")
        rows = []
        for t, name in {**data.ASSETS, **data.SECTORS}.items():
            if t in prices:
                s = prices[t]
                rows.append({"Group": name, "Fund": t, "1 day": pct(s, 1),
                             "1 week": since(s, weeks=1), "1 month": since(s, months=1),
                             "3 months": since(s, months=3), "1 year": since(s, years=1)})
        perf = pd.DataFrame(rows)
        st.dataframe(perf, hide_index=True, height=full_height(perf), column_config={
            c: st.column_config.NumberColumn(format="%+.1f%%") for c in perf.columns[2:]})
        st.caption("Each group is represented by a fund. Returns include dividends. "
                   "Click a column heading to sort.")

# ---------- news ----------
with tabs[4]:
    topic = st.pills("Topic", list(data.TOPICS))
    shown = [n for n in news if not topic or topic in n["topics"]]
    show_news(shown)
    if not shown:
        st.write("No recent headlines on this topic.")
    st.caption("Market-related headlines from CNBC and MarketWatch over the past 4 days. "
               "Some articles need a subscription.")

# ---------- earnings ----------
with tabs[5]:
    a, b, c = st.columns(3)
    labels = {0: f"Week of {monday:%b %-d}",
              1: f"Week of {monday + timedelta(days=7):%b %-d}"}
    offset = a.selectbox("Week", [0, 1], format_func=labels.get)
    size = b.selectbox("Company size", [10, 2, 0], index=1,
                       format_func=lambda x: f"Over ${x} billion" if x else "All companies")
    find = c.text_input("Find a company or ticker")
    before = len(problems)
    df = earnings if offset == 0 else load("Next week's earnings", earnings_data,
                                           data.week_start(1), empty=None)
    if len(problems) > before:
        st.warning(safe(problems[-1]))
    if df is None:
        st.write("The earnings calendar didn't load. Try Refresh now.")
    else:
        view = df[df["Market cap ($B)"] >= size]
        if find:
            # A search looks at every company, whatever its size.
            view = df[df["Ticker"].str.contains(find, case=False, regex=False)
                      | df["Company"].str.contains(find, case=False, regex=False)]
        st.write(f"{len(view)} of {len(df)} companies reporting, largest first")
        show_earnings(view)
        st.caption("From Nasdaq's calendar. Dates can change, and some are estimates until the "
                   "company confirms. EPS is earnings per share.")

# ---------- economic calendar ----------
with tabs[6]:
    st.subheader(f"Week of {monday:%B %-d}")
    minor = st.toggle("Include minor reports, speeches and auctions")
    shown = [e for e in reports if e["level"] or minor]
    if shown:
        show_reports(shown)
    else:
        st.write("No reports are listed.")
    if gaps:
        st.caption(f"{', '.join(f'{d:%A}' for d in sorted(gaps))}: from a backup source that "
                   "doesn't include results.")
    st.caption("★ marks the reports that move markets most. Times are Eastern. Results can take "
               "a while to appear. \"Above forecast\" isn't always good: for inflation or "
               "jobless claims, higher is usually worse.")
