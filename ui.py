"""Small display helpers shared by both pages."""
import re
from datetime import datetime, timezone

import streamlit as st

import data

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9c9c9c"


def safe(text):
    """Headlines and company names are outside text: stop them acting as Markdown."""
    return re.sub(r"([\\`*_{}\[\]()#+!|$~<>:])", r"\\\1", text)


def ago(t):
    mins = int((datetime.now(timezone.utc) - t).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 1)} min ago"
    return f"{mins // 60} hr ago" if mins < 1440 else t.astimezone(data.EASTERN).strftime("%a %b %-d")


def full_height(df):
    """Tall enough to show every row without an inner scrollbar."""
    return 35 * (len(df) + 1) + 3


def show_news(items):
    for n in items:
        st.markdown(f"**[{safe(n['title'])}]({n['link'].replace(')', '%29').replace('(', '%28')})**  \n"
                    f":gray[{n['source']} · {ago(n['time'])} · {', '.join(n['topics'])}]")
