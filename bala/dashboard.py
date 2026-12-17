"""Reference-style Streamlit dashboard backed by jobs.db."""
import json
import os
import re
import sqlite3

import streamlit as st
from streamlit.components.v1 import html

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "jobs.db")
TEMPLATE_PATH = os.path.join(HERE, "dashboard.html")

st.set_page_config(page_title="STRIKECORE // Job Intelligence", page_icon="💼", layout="wide")
st.markdown(
    """
    <style>
      #MainMenu, header[data-testid="stHeader"], footer { visibility: hidden; }
      .block-container { padding: 0; max-width: none; }
      iframe { border: 0; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=10)
def load_jobs():
    if not os.path.exists(DB_PATH):
        return None
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute("SELECT * FROM jobs")]
    finally:
        conn.close()

    for row in rows:
        row["min_experience"] = (
            int(row["min_experience"])
            if row["min_experience"] is not None
            else None
        )
        row["max_experience"] = (
            int(row["max_experience"])
            if row["max_experience"] is not None
            else None
        )
    return rows


def render_dashboard(rows):
    template = open(TEMPLATE_PATH, encoding="utf-8").read()
    data = json.dumps(rows, ensure_ascii=False)
    template = re.sub(
        r"const JOBS_DATA = \[.*?\];",
        lambda _: f"const JOBS_DATA = {data};",
        template,
        count=1,
        flags=re.DOTALL,
    )
    html(template, height=1900, scrolling=True)


jobs = load_jobs()
if jobs is None:
    st.error("jobs.db was not found. Run `py bala/main.py` to create it.")
elif not jobs:
    st.warning("jobs.db is empty. Run `py bala/main.py` to collect jobs.")
else:
    render_dashboard(jobs)
