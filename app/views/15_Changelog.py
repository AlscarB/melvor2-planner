"""
Changelog - every update to the site, newest first.

The entries come from CHANGELOG.md in the project folder (planner/changelog.py
reads it). To add one, edit that file and push: the page updates by itself.
"""
import streamlit as st

from common import setup_page, sidebar_status
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import changelog as cl

setup_page("Changelog", "📜")
st.title("📜 Changelog")
st.caption("Every update to the site, newest first. For changes to the game itself, see "
           "**More → Patch notes**.")

entries = cl.load()
if not entries:
    st.info("No updates written yet.")
    sidebar_status()
    st.stop()

# Filter by type, like the game's own tabs
picked = st.segmented_control("Show", list(cl.CATEGORIES), selection_mode="multi",
                              default=list(cl.CATEGORIES),
                              format_func=lambda c: f"{cl.CATEGORIES[c]} {c}", key="cl_filter") or []
shown = [e for e in entries if e["category"] in picked]

date = None
for e in shown:
    if e["date"] != date:
        date = e["date"]
        st.subheader(cl.nice_date(date))
    with st.container(border=True):
        st.markdown(f"**{e['icon']} {e['category']}: {e['title']}**")
        if e["points"]:
            st.markdown("\n".join(f"- {p}" for p in e["points"]))
        if e["version"]:
            st.page_link("views/10_Patch_notes.py", label=f"See what changed in the game in {e['version']}",
                         icon="📝")
if not shown:
    st.caption("Nothing of that type yet.")

sidebar_status()
