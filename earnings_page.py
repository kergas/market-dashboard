"""Second page: what's expected of each company reporting this week."""
from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import earnings
from ui import BLUE, ago, full_height, safe, show_news

ICONS = {"High": "▲ High", "Moderate": "● Moderate", "Low": "▼ Low",
         "Positive": "▲ Positive", "Mixed": "● Mixed", "Negative": "▼ Negative",
         "Strong": "▲ Strong", "Average": "● Average", "Weak": "▼ Weak"}


@st.cache_data(ttl=3600, show_spinner="Loading earnings calendar…")
def calendar_data(monday):
    return data.get_earnings(monday)


@st.cache_data(ttl=3 * 3600, show_spinner="Reading up on each company. The first load can take "
                                          "a minute or two…")
def preview_data(monday, rows):
    return earnings.get_previews(monday, rows)


def icon(rating):
    return ICONS.get(rating, rating)


def checks_list(checks):
    for value, text in checks:
        st.markdown(f"{'▲' if value > 0 else '▼' if value < 0 else '●'} {safe(text)}")
    if not checks:
        st.write("No data.")


st.title("Earnings preview")
a, b, button = st.columns([2, 2, 1], vertical_alignment="bottom")
this_monday = data.week_start()
monday = a.selectbox("Week", [this_monday, this_monday + timedelta(days=7)],
                     format_func=lambda d: f"Week of {d:%b %-d}")
size = b.selectbox("Company size", [10, 2, 0.3], index=1,
                   format_func=lambda x: f"Over ${x:g} billion" if x >= 1 else "Over $300 million")
if button.button("Refresh now", width="stretch"):
    calendar_data.clear()
    preview_data.clear()

try:
    week = calendar_data(monday)
except data.PartialData as e:
    week = e.good
    st.warning(f"The calendar is missing {', '.join(e.failed)}.")
except Exception:
    st.error("The earnings calendar didn't load. Try Refresh now.")
    st.stop()

week = week[week["Market cap ($B)"] >= size].drop_duplicates("Company")
if week.empty:
    st.write("No companies of this size are listed for this week.")
    st.stop()
try:
    result = preview_data(monday, week[["Date", "When", "Ticker", "Company"]].to_dict("records"))
except Exception:
    st.error("Company data didn't load. Yahoo Finance may be limiting requests. "
             "Wait a few minutes, then try Refresh now.")
    st.stop()

companies = result["companies"]
st.caption(f"{len(companies)} companies, largest first. Loaded {ago(result['loaded'])}.")
if result["notes"]:
    st.warning(safe("Incomplete: " + "; ".join(result["notes"]) + "."))

# ---------- where the bar is high ----------
high = [c for c in companies if c["expectations"] == "High"]
waiting = [c for c in companies if c["expectations"] in ("High", "Moderate", "Low")]
st.subheader(f"Expectations are high for {len(high)} of {len(waiting)} rated companies still to report")
for c in high:
    top = [t for v, t in c["expectation_checks"] if v > 0][:3]
    st.markdown(f"- **{safe(c['company'])} ({c['ticker']}), {c['date']:%a}:** {safe('; '.join(top))}")

# ---------- everyone ----------
st.subheader("All companies")
table = pd.DataFrame([{
    "Date": c["date"], "When": c["when"], "Ticker": c["ticker"], "Company": c["company"],
    "Expectations": icon(c["expectations"]), "Sentiment": icon(c["sentiment"]),
    "Financials": icon(c["financials"]),
    "Past beats": f"{int(c['past']['Beat'].sum())} of {len(c['past'])}" if len(c["past"]) else "–",
    "Expected move": f"±{c['implied']['pct']:.0f}%" if c["implied"] else "–",
    "Competitors that beat": f"{c['peer_summary']['beats']} of {c['peer_summary']['n']}"
    if c["peer_summary"] else "–",
} for c in companies])
st.dataframe(table, hide_index=True, height=min(full_height(table), 700), column_config={
    "Date": st.column_config.DateColumn(format="ddd, MMM D"),
    "Expected move": st.column_config.TextColumn(
        help="How far options prices suggest the stock could move, up or down"),
    "Competitors that beat": st.column_config.TextColumn(
        help="Competitors that reported the same quarter in the two weeks before")})

# ---------- one company ----------
st.subheader("Company details")
names = {c["ticker"]: c for c in companies}
pick = st.selectbox("Company", list(names),
                    format_func=lambda t: f"{names[t]['company']} ({t})")
c = names[pick]
st.markdown(f"**{safe(earnings.takeaway(c))}**")
st.caption(f"{safe(c['industry'])} · {c['date']:%A, %B %-d} · "
           + {"Not given": "time not given"}.get(c["when"], c["when"].lower()))
if c["date_note"] and c["expectations"] != "Date unclear":
    st.info(c["date_note"])

for col, (title, rating, checks) in zip(st.columns(3, gap="medium"), [
        ("Expectations", c["expectations"], c["expectation_checks"]),
        ("Sentiment", c["sentiment"], c["sentiment_checks"]),
        ("Financials", c["financials"], c["financial_checks"])]):
    with col.container(border=True):
        st.metric(title, icon(rating))
        if title == "Expectations" and not checks and rating != "Not enough data":
            st.write("Not rated. See the note above.")
        else:
            checks_list(checks)

signed = st.column_config.NumberColumn(format="%+.1f%%")
eps = st.column_config.NumberColumn(format="%.2f")

st.markdown("#### How competitors' reports went")
p = c["peer_summary"]
if p:
    text = (f"{p['beats']} of {p['n']} beat profit forecasts, and {p['up']} of {p['n']} saw their "
            f"stock rise (average move {p['their_move']:+.1f}%).")
    if pd.notna(p["our_excess"]):
        x = p["our_excess"]
        text += (f" On those days {pick} " + (
            "moved about in line with the S&P 500, so there was little spillover."
            if abs(x) < 0.5 else
            f"did {abs(x):.1f} points {'better' if x > 0 else 'worse'} than the S&P 500 on average."))
    st.write(safe(text))
    st.dataframe(c["peers"], hide_index=True, height=full_height(c["peers"]), column_config={
        "Reported": st.column_config.DateColumn(format="ddd, MMM D"),
        "Expected EPS": eps, "Actual EPS": eps, "Their stock": signed,
        f"{pick} that day": signed, "S&P 500 that day": signed})
    st.caption("Moves are for the first trading day after each competitor's report. "
               f"Other news may also have moved {pick} that day.")
else:
    st.write("No close competitor has reported the same quarter in the two weeks before this report.")
if c["upcoming"]:
    st.write(safe("Competitors still to report around the same time: " + ", ".join(c["upcoming"])))

left, right = st.columns(2, gap="large")
with left:
    st.markdown("#### What the stock did after past reports")
    past = c["past"]
    if past.empty:
        st.write("No past reports to show.")
    else:
        text = f"The average move was {past['Stock move'].abs().mean():.1f}% in either direction."
        if c["implied"]:
            text += (f" Options prices suggest about ±{c['implied']['pct']:.0f}% between now and "
                     f"{pd.Timestamp(c['implied']['expiry']):%B %-d}.")
        st.write(text)
        fig = go.Figure(go.Bar(
            x=[f"{d:%b %Y}" for d in past["Report"]], y=past["Stock move"], marker_color=BLUE,
            customdata=["Beat" if x else "Did not beat" for x in past["Beat"]],
            hovertemplate="%{y:+.1f}% · %{customdata}<extra></extra>"))
        fig.update_layout(height=260, margin=dict(l=0, r=8, t=8, b=0), bargap=0.5)
        fig.update_yaxes(ticksuffix="%")
        fig.update_xaxes(type="category")
        st.plotly_chart(fig, key="past", config={"displayModeBar": False})
        with st.expander("See the numbers"):
            st.dataframe(past, hide_index=True, column_config={
                "Report": st.column_config.DateColumn(format="MMM D, YYYY"),
                "Expected EPS": eps, "Actual EPS": eps,
                "Stock move": signed, "S&P 500 move": signed})
with right:
    st.markdown("#### Recent headlines")
    show_news(c["news"][:6])
    if not c["news"]:
        st.write("No recent headlines about this company.")

with st.expander("How the ratings work"):
    st.markdown(
        "Each ▲ adds a point, each ▼ takes one away, and ● counts as zero. A total of +2 or more "
        "is High, Positive or Strong. A total of –2 or less is Low, Negative or Weak.\n\n"
        "- **Expectations** is how high the bar is, not whether the company will clear it.\n"
        "- **Headline tone** is judged by keywords in the title, so it can misread a story.\n"
        "- **Competitors** are companies in the same or a closely related industry that reported "
        "the same quarter up to 14 days before, and whose stock tends to move with this one. "
        "The most similar come first.\n"
        "- **Analyst upgrades and price targets** come from a Yahoo list that can run weeks behind.\n"
        "- **EPS** is earnings per share. Forecasts can differ slightly between sources.")
st.info("This is general education, not personal financial advice. Good results don't always "
        "lift a stock.")
