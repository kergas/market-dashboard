"""Starts the app and its two pages. Run it with:  ./run.command"""
import streamlit as st

st.set_page_config(page_title="Market & Economy", page_icon="📈", layout="wide")
st.navigation([
    st.Page("dashboard.py", title="Market & Economy", default=True),
    st.Page("earnings_page.py", title="Earnings preview", url_path="earnings"),
], position="top").run()
