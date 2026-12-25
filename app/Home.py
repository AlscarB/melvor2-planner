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
import skill_page

# Top bar: the main pages, then dropdowns. Action detail is hidden from the bar
# (you get there by clicking a row) but still works as a page.
P = lambda path, title, emoji, **kw: st.Page(path, title=title, icon=emoji, **kw)   # noqa: E731
PAGES = {
    "": [P("views/0_Home.py", "Home", "🏠", default=True),
         P("views/1_Skill_rates.py", "All skills", "📈", url_path="all-skills"),
         P("views/4_Money_making.py", "Money making", "💰"),
         P("views/14_Levelling.py", "Levelling path", "🧭", url_path="levelling"),
         P("views/3_Item_finder.py", "Item finder", "🔎"),
         P("views/7_Combat.py", "Combat", "⚔️"),
         P("views/9_Quests.py", "Quests", "📜")],
    "Planners": [P("views/19_Progress.py", "Progress", "🏆", url_path="progress"),
                 P("views/22_Unlocks.py", "Level unlocks", "🔓", url_path="unlocks"),
                 P("views/13_Prayer.py", "Prayer", "✨", url_path="prayer"),
                 P("views/16_Pets.py", "Pets", "🐾", url_path="pets"),
                 P("views/17_Loadouts.py", "Loadouts", "🧰", url_path="loadouts"),
                 P("views/18_Shop_upgrades.py", "Shop upgrades", "🛒", url_path="shop-upgrades"),
                 P("views/5_Astrology.py", "Astrology", "⭐"),
                 P("views/6_Ranch_planner.py", "Ranch planner", "🐄"),
                 P("views/8_Cooking_planner.py", "Cooking", "🍳", url_path="cooking")],
    "More": [P("views/21_Database.py", "Database", "📚", url_path="database"),
             P("views/20_Guide.py", "Guide", "📖", url_path="guide"),
             P("views/15_Changelog.py", "Changelog", "📜", url_path="changelog"),
             P("views/10_Patch_notes.py", "Patch notes", "📝"),
             P("views/11_About.py", "About", "ℹ️"),
             P("views/12_Feedback.py", "Feedback", "💬"),
             P("views/2_Action_detail.py", "Action detail", "🔍", visibility="hidden")],
}



# One page per skill, all drawn by skill_page.render(). They're hidden from the
# top bar (the skill list on the left opens them) but each has its own address,
# e.g. /fishing. Skills come from the game data, so a new skill gets a page.
# Cooking, Ranching and Astrology already have their own pages; combat skills
# open the Combat page.
def _make(skill):
    def page():
        skill_page.render(skill)
    page.__name__ = f"skill_{skill.lower()}"       # Streamlit needs a unique name per page
    return page


OWN_PAGE = {"Cooking", "Ranching", "Astrology"}
skills = sorted({a["skill_id"] for a in common.game_data()[0].actions} - OWN_PAGE)
for s_ in skills:
    common.SKILL_PAGES[s_] = st.Page(_make(s_), title=s_, icon=common.SKILL_EMOJI.get(s_, "📈"),
                                     url_path=s_.lower(), visibility="hidden")
PAGES["Skills"] = list(common.SKILL_PAGES.values())

page = st.navigation(PAGES, position="top")
# The skill list goes here; each page fills it in last (common.sidebar_status)
common.notice()                                     # 📢 notice button (app/notice.md)
common._SIDEBAR["slot"] = st.sidebar.empty()
# Your save, remembered in your own browser between visits (app/browser_save.py)
import browser_save                                 # noqa: E402
browser_save.sync()
page.run()
