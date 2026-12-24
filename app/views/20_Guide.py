"""
Guide - plain-English explanations of the game's rules, backed by the same
formulas the planner uses. The text lives in the guide/ folder as Markdown
files (planner/guide.py reads them), so it can be edited without code.

Every topic has its own link: /guide?topic=slayer (handy for Reddit replies).
"""
import streamlit as st

from common import setup_page, sidebar_status, open_skill
from planner import guide as gd_

setup_page("Guide", "📖")
st.title("📖 Guide")
st.caption(f"How the game works, in plain English. Checked against game version {gd_.GAME_VERSION}.")

topics = gd_.topics()
if not topics:
    st.error("No guide topics found (the guide/ folder is missing).")
    st.stop()
by_slug = {t["slug"]: t for t in topics}

# Which topic: from the link (?topic=slayer), else the last one picked, else the first
want = st.query_params.get("topic")
if want in by_slug:
    st.session_state["guide_pick"] = want
pick = st.session_state.get("guide_pick", topics[0]["slug"])
if pick not in by_slug:
    pick = topics[0]["slug"]

st.markdown("""
<style>
  .st-key-guide_list button { justify-content:flex-start !important; }
  .st-key-guide_list button > div, .st-key-guide_list button span,
  .st-key-guide_list button [data-testid="stMarkdownContainer"] {
      justify-content:flex-start !important; text-align:left !important; width:100%; display:block; }
  .st-key-guide_list [data-testid="stElementContainer"] { margin: 0 !important; }
</style>""", unsafe_allow_html=True)

left, right = st.columns([1, 3], gap="medium")
with left:
    q = st.text_input("Search", placeholder="e.g. reroll, offline, arrows", key="guide_q")
    shown = gd_.search(topics, q)
    if q and not shown:
        st.caption("Nothing matches. Try another word.")
    with st.container(key="guide_list"):
        for t in shown:
            if st.button(f"{t['icon']} {t['title']}", key=f"g_{t['slug']}", width="stretch",
                         type="primary" if t["slug"] == pick else "secondary"):
                st.session_state["guide_pick"] = t["slug"]
                st.query_params["topic"] = t["slug"]
                st.rerun()

with right:
    t = by_slug[pick]
    st.header(f"{t['icon']} {t['title']}")
    st.markdown(t["body"])
    if t.get("special") == "visualisers":           # the "How it works" pictures (app/visualisers.py)
        import visualisers as viz
        viz.show(list(viz.VISUALISERS), key="hiw_guide")
    if t["pages"]:
        st.markdown("#### Use it in the planner")
        cols = st.columns(len(t["pages"]))
        for col, (label, target) in zip(cols, t["pages"]):
            if col.button(f"Open {label} →", key=f"go_{t['slug']}_{target}"):
                if target.startswith("skill:"):          # skill pages are made in code (Home.py)
                    open_skill(target.split(":", 1)[1])
                else:
                    st.switch_page(target)
    st.caption(f"Link to this topic: add `?topic={t['slug']}` to the Guide page address "
               f"(e.g. /guide?topic={t['slug']}). Spotted something wrong or out of date? "
               "Let me know on the Feedback page.")

sidebar_status()
