r"""
Home.py - the website's entry point (Streamlit Community Cloud runs this file).

It doesn't draw a page itself. It lists every page for the top bar (like
Melvor's Bank / Shop / Quests bar), keeps a spot at the top of the sidebar
for the skill list, then runs whichever page the visitor is on.

Run locally (PowerShell, project folder, venv active):
    streamlit run app\Home.py
"""
import streamlit as st

import common

# Top bar: the main pages, then dropdowns. Action detail is hidden from the bar
# (you get there by clicking a row) but still works as a page.
P = lambda path, title, emoji, **kw: st.Page(path, title=title, icon=emoji, **kw)   # noqa: E731
PAGES = {
    "": [P("views/0_Home.py", "Home", "🏠", default=True),
         P("views/1_Skill_rates.py", "Skill rates", "📈"),
         P("views/4_Money_making.py", "Money making", "💰"),
         P("views/3_Item_finder.py", "Item finder", "🔎"),
         P("views/7_Combat.py", "Combat", "⚔️"),
         P("views/9_Quests.py", "Quests", "📜")],
    "Planners": [P("views/5_Astrology.py", "Astrology", "⭐"),
                 P("views/6_Ranch_planner.py", "Ranch planner", "🐄"),
                 P("views/8_Cooking_planner.py", "Cooking planner", "🍳")],
    "More": [P("views/10_Patch_notes.py", "Patch notes", "📝"),
             P("views/11_About.py", "About", "ℹ️"),
             P("views/12_Feedback.py", "Feedback", "💬"),
             P("views/2_Action_detail.py", "Action detail", "🔍", visibility="hidden")],
}

page = st.navigation(PAGES, position="top")
# The skill list goes here; each page fills it in last (common.sidebar_status)
common._SIDEBAR["slot"] = st.sidebar.empty()
page.run()
