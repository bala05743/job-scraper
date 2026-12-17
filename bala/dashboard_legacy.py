"""
Streamlit jobs dashboard  ->  reads jobs.db (table "jobs") made by main.py

Setup (once):      pip install streamlit pandas
Run (from bala):   py -m streamlit run dashboard_st.py

Chat tab:
  * works with no setup (built-in search: "genpact jobs in pune last 3 days", "data engineer under 5 years")
  * smarter answers with Claude: set your key before running
        PowerShell:   $env:ANTHROPIC_API_KEY = "sk-ant-..."
"""
import json
import os
import re
import sqlite3
import urllib.request

import pandas as pd
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "jobs.db")
MODEL = os.environ.get("DASH_MODEL", "claude-sonnet-5-5")
API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CHAT_MAX_JOBS = 400

st.set_page_config(page_title="Jobs dashboard", page_icon="💼", layout="wide")
st.markdown("""
<style>
.block-container{padding-top:1.6rem;max-width:1400px}
[data-testid="stMetric"]{background:rgba(120,130,160,.10);border:1px solid rgba(120,130,160,.25);
  border-radius:14px;padding:14px 18px}
[data-testid="stMetricValue"]{font-size:1.9rem}
.pill{display:inline-block;padding:2px 10px;margin:0 6px 6px 0;border-radius:999px;font-size:.8rem;
  background:rgba(120,130,160,.16)}
.pill.exp{background:rgba(59,91,219,.18);color:#5c7cff;font-weight:600}
.pill.new{background:rgba(18,128,92,.2);color:#27b27f;font-weight:600}
.jobtitle{font-size:1.35rem;font-weight:700;line-height:1.3;margin-bottom:.2rem}
</style>
""", unsafe_allow_html=True)


# ------------------------------- data ---------------------------------
def city_of(loc):
    """'1401-G-India: Floor 1 to 12, Hafeezpet, Hyderabad' -> 'Hyderabad'; 'Bengaluru' -> 'Bengaluru'"""
    parts = [p.strip() for p in str(loc or "").split(",") if p.strip()]
    if not parts:
        return "(not stated)"
    city = parts[-1] if re.match(r"^\d{3,4}-[A-Za-z]-India", parts[0]) and len(parts) > 1 else parts[0]
    city = re.sub(r"\s+(IN|India)$", "", city, flags=re.I).strip()
    return city.title() or "(not stated)"


@st.cache_data(ttl=10)
def load_jobs():
    if not os.path.exists(DB_PATH):
        return None
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query("SELECT * FROM jobs", conn)
    except Exception:
        return None
    finally:
        conn.close()
    df = df.fillna({"skills": "", "description": "", "qualification": "", "location": "",
                    "keyword": "", "job_link": "", "title": ""})
    df["min_experience"] = pd.to_numeric(df["min_experience"], errors="coerce")
    df["max_experience"] = pd.to_numeric(df["max_experience"], errors="coerce")
    posted = pd.to_datetime(df["posted_date"], errors="coerce")
    df["days_old"] = (pd.Timestamp.today().normalize() - posted).dt.days.fillna(9999).astype(int)
    df["exp"] = [
        "" if pd.isna(a) else (f"{int(a)}-{int(b)} yrs" if pd.notna(b) else f"{int(a)}+ yrs")
        for a, b in zip(df["min_experience"], df["max_experience"])]
    df["city"] = df["location"].map(city_of)
    return df


def ago(n):
    return "date unknown" if n >= 9999 else "Today" if n <= 0 else "Yesterday" if n == 1 else f"{n} days ago"


df = load_jobs()
st.title("💼 Jobs dashboard")
if df is None or df.empty:
    st.warning("No jobs found in jobs.db. Run `py main.py` first, then refresh this page.")
    st.stop()


# ------------------------------ sidebar -------------------------------
with st.sidebar:
    st.header("Filters")
    if st.button("🔄 Reload data", use_container_width=True):
        load_jobs.clear()
        st.rerun()
    q = st.text_input("Search", placeholder="title, skills, description")
    companies = st.multiselect("Company", sorted(df["source"].unique()))
    locations = st.multiselect("Location", sorted(l for l in df["location"].unique() if l))
    exp_cap = int(df["min_experience"].max()) if df["min_experience"].notna().any() else 15
    max_exp = st.slider("Max experience (years)", 0, max(exp_cap, 1), max(exp_cap, 1))
    days = st.selectbox("Posted", ["Any time", "Today", "Last 3 days", "Last 7 days", "Last 30 days"])
    sort = st.selectbox("Sort by", ["Newest first", "Oldest first", "Lowest experience", "Title A-Z"])
    group = st.selectbox("Group by", ["No grouping", "Company", "Location", "Keyword", "Posted date"])

f = df.copy()
if companies:
    f = f[f["source"].isin(companies)]
if locations:
    f = f[f["location"].isin(locations)]
if max_exp < max(exp_cap, 1):
    f = f[f["min_experience"].isna() | (f["min_experience"] <= max_exp)]
limit = {"Today": 0, "Last 3 days": 3, "Last 7 days": 7, "Last 30 days": 30}.get(days)
if limit is not None:
    f = f[f["days_old"] <= limit]
if q.strip():
    hay = (f["title"] + " " + f["skills"] + " " + f["description"] + " " + f["location"]).str.lower()
    f = f[hay.str.contains(re.escape(q.lower().strip()), na=False)]
f = {"Newest first": f.sort_values("days_old"),
     "Oldest first": f.sort_values("days_old", ascending=False),
     "Lowest experience": f.sort_values("min_experience", na_position="last"),
     "Title A-Z": f.sort_values("title")}[sort]


# ------------------------------- chat ---------------------------------
def job_md(i):
    j = df.loc[i]
    where = j["location"].split(",")[0][:40] if j["location"] else "-"
    title = f"[{j['title']}]({j['job_link']})" if j["job_link"] else j["title"]
    return f"- {title} — {j['source'].title()}, {where} ({ago(j['days_old'])})"


def local_answer(text):
    t = text.lower()
    words = re.findall(r"[a-z0-9+#.]+", t)
    if re.search(r"per company|by company|each company|how many", t) and not re.search(r"in |last|today|under|years", t):
        c = df["source"].value_counts().sort_index()
        return "**Jobs per company**\n" + "\n".join(f"- {k.title()}: {v}" for k, v in c.items()) + f"\n\nTotal: {len(df)}"
    r, used, notes = df, set(), []
    srcs = [s for s in df["source"].unique() if s in t]
    if srcs:
        r = r[r["source"].isin(srcs)]
        used |= set(srcs)
        notes.append(" / ".join(s.title() for s in srcs))
    m = re.search(r"(?:last|past)\s+(\d+)\s+day", t)
    if m:
        r = r[r["days_old"] <= int(m.group(1))]
        notes.append(f"last {m.group(1)} days")
        used |= {"last", "past", m.group(1), "days", "day"}
    elif "today" in t:
        r = r[r["days_old"] < 1]
        notes.append("today")
        used.add("today")
    elif "this week" in t:
        r = r[r["days_old"] <= 7]
        notes.append("this week")
        used |= {"this", "week"}
    m = re.search(r"(?:under|below|up to|within|max|less than)\s+(\d+)", t)
    if m:
        n = int(m.group(1))
        r = r[r["min_experience"].isna() | (r["min_experience"] <= n)]
        notes.append(f"up to {n} years")
        used |= {"under", "below", "up", "to", "within", "max", "less", "than", "years", "yrs", "year", m.group(1)}
    if re.search(r"fresher|entry", t):
        r = r[r["min_experience"].isna() | (r["min_experience"] <= 1)]
        notes.append("freshers")
        used |= {"fresher", "freshers", "entry"}
    hits = [l for l in df["location"].unique()
            if len(l) > 2 and re.split(r"[,:(]", l.lower())[0].strip() and re.split(r"[,:(]", l.lower())[0].strip() in t]
    if hits:
        r = r[r["location"].isin(hits)]
        names = sorted({re.split(r"[,:(]", l)[0].strip() for l in hits})[:3]
        notes.append("in " + ", ".join(names))
        for l in hits:
            used |= set(re.split(r"[^a-z]+", l.lower()))
    stop = set("jobs job show me find list all the a an in at for of with posted and or please any are there "
               "is what which have has i want need get give from by".split())
    kw = [w for w in words if w not in used and w not in stop and len(w) > 1]
    if kw:
        text_all = (r["title"] + " " + r["skills"] + " " + r["description"]).str.lower()
        for w in kw:
            r = r[text_all.loc[r.index].str.contains(re.escape(w), na=False)]
        notes.append('matching "' + " ".join(kw) + '"')
    if not notes:
        return ("I can filter by company, location, days, experience and keywords. "
                "Try: *genpact jobs in pune last 3 days*.")
    if r.empty:
        return f"No jobs found for {', '.join(notes)}. Try fewer filters."
    r = r.sort_values("days_old")
    out = [f"Found **{len(r)}** job(s) ({', '.join(notes)}):"]
    hidden = 0
    for src, part in r.groupby("source", sort=False):
        out.append(f"\n**{src.title()}** ({len(part)})")
        out += [job_md(i) for i in part.index[:5]]
        hidden += max(len(part) - 5, 0)
    if hidden:
        out.append(f"\n…and {hidden} more (use the Jobs tab filters).")
    return "\n".join(out)


def claude_answer(messages):
    order = df.sort_values("days_old").index[:CHAT_MAX_JOBS]
    lines = []
    for i in order:
        j = df.loc[i]
        lines.append(f"[#{i}] {j['source']} | {j['title']} | {j['location']} | exp {j['exp'] or '-'} | "
                     f"posted {j['posted_date']} | skills: {j['skills'][:90]}")
    system = ("You answer questions about a list of scraped job postings. Use only the list below. "
              "When you mention a job, write its reference exactly like [#12]. Be short and practical. "
              "If nothing matches, say so.\n\nJOBS:\n" + "\n".join(lines))
    body = json.dumps({"model": MODEL, "max_tokens": 800, "system": system,
                       "messages": messages}).encode("utf-8")
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "content-type": "application/json", "x-api-key": API_KEY, "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read().decode("utf-8"))
    reply = "".join(b.get("text", "") for b in out.get("content", []))

    def link(m):
        i = int(m.group(1))
        if i in df.index:
            j = df.loc[i]
            return f"[{j['title']}]({j['job_link']})" if j["job_link"] else j["title"]
        return m.group(0)
    return re.sub(r"\[#(\d+)\]", link, reply)


# ------------------------------- layout -------------------------------
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("🗂 Jobs shown", len(f), f"of {len(df)}", delta_color="off")
c2.metric("🏢 Companies", f["source"].nunique())
c3.metric("🆕 Last 3 days", int((f["days_old"] <= 3).sum()))
avg = f["min_experience"].mean()
c4.metric("🎓 Avg min experience", "-" if pd.isna(avg) else f"{avg:.1f} yrs")
top_city = f["city"][f["city"] != "(not stated)"].mode()
c5.metric("📍 Top city", top_city.iloc[0] if len(top_city) else "-")

tab_dash, tab_jobs, tab_chat = st.tabs(["📊 Analytics", "📋 Jobs", "💬 Ask about jobs"])

with tab_dash:
    if f.empty:
        st.info("No jobs match these filters.")
    else:
        a, b = st.columns(2)
        with a.container(border=True):
            st.subheader("Jobs by company")
            st.bar_chart(f["source"].value_counts(), color="#3b5bdb")
        with b.container(border=True):
            st.subheader("Jobs posted per day")
            daily = f[f["days_old"] < 9999].groupby("posted_date").size()
            if daily.empty:
                st.caption("No posted dates available.")
            else:
                st.line_chart(daily, color="#27b27f")
        c, d = st.columns(2)
        with c.container(border=True):
            st.subheader("Top 10 cities")
            cities = f["city"][f["city"] != "(not stated)"].value_counts().head(10)
            if cities.empty:
                st.caption("No locations available.")
            else:
                st.bar_chart(cities, horizontal=True, color="#7c5cff")
        with d.container(border=True):
            st.subheader("Experience required (minimum years)")
            bucket = pd.cut(f["min_experience"], [-1, 2, 5, 8, 100],
                            labels=["0-2 yrs", "3-5 yrs", "6-8 yrs", "9+ yrs"]).astype(object)
            bucket = bucket.where(f["min_experience"].notna(), "Not stated")
            st.bar_chart(bucket.value_counts(), color="#f59f00")
        e, g = st.columns(2)
        with e.container(border=True):
            st.subheader("Top 10 skills")
            skill_counts = {}
            for s in f["skills"]:
                for part in re.split(r"[;,\n|]", s):
                    part = part.strip()
                    if 2 <= len(part) <= 30:
                        skill_counts[part.lower()] = skill_counts.get(part.lower(), 0) + 1
            if skill_counts:
                top = pd.Series(skill_counts).sort_values(ascending=False).head(10)
                st.bar_chart(top, horizontal=True, color="#e8590c")
            else:
                st.caption("No skills data available.")
        with g.container(border=True):
            st.subheader("Companies by city")
            top_c = f["city"][f["city"] != "(not stated)"].value_counts().head(6).index
            pivot = (f[f["city"].isin(top_c)].groupby(["city", "source"]).size().unstack(fill_value=0))
            if pivot.empty:
                st.caption("No locations available.")
            else:
                st.bar_chart(pivot)

with tab_jobs:
    left, right = st.columns([3, 2], gap="large")
    with left:
        counts = f["source"].value_counts()
        st.caption("  ·  ".join(f"**{k.title()}** {v}" for k, v in counts.items()) or "No jobs match these filters.")
        COLS = ["source", "title", "location", "exp", "posted_date", "keyword", "job_link"]
        CFG = {
            "source": st.column_config.TextColumn("Company", width="small"),
            "title": st.column_config.TextColumn("Title", width="large"),
            "location": "Location", "exp": "Experience", "posted_date": "Posted", "keyword": "Keyword",
            "job_link": st.column_config.LinkColumn("Link", display_text="Open"),
        }

        def pick(key, idxs):
            """Remember which job was clicked (works for the plain table and every group)."""
            rows_ = st.session_state[key]["selection"]["rows"]
            if rows_:
                st.session_state.sel = idxs[rows_[0]]

        def table(part, key, height):
            idxs = list(part.index)
            st.dataframe(part[COLS].reset_index(drop=True), hide_index=True, use_container_width=True,
                         height=height, key=key, on_select=lambda k=key, i=idxs: pick(k, i),
                         selection_mode="single-row", column_config=CFG)

        gcol = {"Company": "source", "Location": "location", "Keyword": "keyword", "Posted date": "posted_date"}.get(group)
        if gcol is None:
            table(f, "tbl_all", 520)
        else:
            groups = f.assign(_g=f[gcol].replace("", "(not stated)")).groupby("_g", sort=False)
            names = sorted(groups.groups, key=lambda g: -len(groups.get_group(g)))
            if gcol == "posted_date":
                names = sorted(names, reverse=True)
            for n, g in enumerate(names[:40]):
                part = groups.get_group(g)
                label = g.title() if gcol == "source" else g
                with st.expander(f"{label}  ({len(part)})", expanded=n < 2):
                    table(part, f"tbl_{gcol}_{g}", min(60 + 36 * len(part), 360))
            if len(names) > 40:
                st.caption(f"Showing the 40 biggest of {len(names)} groups. Use the filters to narrow down.")
    with right:
        sel = st.session_state.get("sel")
        if sel is not None and sel in f.index:
            j = f.loc[sel]
            pills = f"<span class='pill'>{j['source'].title()}</span><span class='pill'>{ago(j['days_old'])}</span>"
            if j["days_old"] <= 3:
                pills = "<span class='pill new'>New</span>" + pills
            if j["exp"]:
                pills += f"<span class='pill exp'>{j['exp']}</span>"
            st.markdown(f"<div class='jobtitle'>{j['title']}</div>", unsafe_allow_html=True)
            st.caption(f"{j['location']}  ·  Job ID {j['job_id']}")
            st.markdown(pills, unsafe_allow_html=True)
            if j["skills"]:
                st.markdown("**Skills**")
                st.write(j["skills"])
            if j["qualification"]:
                st.markdown("**Qualification**")
                st.write(j["qualification"])
            if j["description"]:
                with st.expander("Description", expanded=True):
                    st.write(j["description"])
            if j["job_link"]:
                st.link_button("Open job page", j["job_link"], type="primary")
        else:
            st.info("Click a row on the left to see the job details here.")

with tab_chat:
    st.caption("Mode: " + ("**Claude**" if API_KEY else "**Built-in search** (set ANTHROPIC_API_KEY for Claude)"))
    if "chat" not in st.session_state:
        st.session_state.chat = [{"role": "assistant",
                                  "content": "Hi! Ask me about these jobs, e.g. *genpact jobs in pune last 3 days*."}]
    sugg = ["Jobs posted today", "Data engineer under 5 years", "How many jobs per company?", "Jobs in Bengaluru"]
    cols = st.columns(len(sugg))
    clicked = next((s for s, c in zip(sugg, cols) if c.button(s, use_container_width=True)), None)
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    prompt = st.chat_input("Ask about the jobs") or clicked
    if prompt:
        st.session_state.chat.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    if API_KEY:
                        history = [{"role": m["role"], "content": m["content"]}
                                   for m in st.session_state.chat[-8:] if m is not st.session_state.chat[0]]
                        reply = claude_answer(history)
                    else:
                        reply = local_answer(prompt)
                except Exception as e:
                    reply = f"Claude could not answer ({e}). Built-in search instead:\n\n" + local_answer(prompt)
            st.markdown(reply)
        st.session_state.chat.append({"role": "assistant", "content": reply})
