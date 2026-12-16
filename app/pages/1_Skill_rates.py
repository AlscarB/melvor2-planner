"""
Skill rates - every action in a skill, ranked by XP/hr, GP/hr or XP per GP.
Click a row to open its full breakdown on the Action detail page.
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, game_data, rates, profile, icon, need_save_note

setup_page("Skill rates", "📈")
gd, _ = game_data()
st.title("Skill rates")
need_save_note()

all_rates = rates()
skills = sorted({r["skill"] for r in all_rates})

# ---- Controls -----------------------------------------------------------
c1, c2 = st.columns([1, 2])
default = st.session_state.get("rates_skill", "Woodcutting")
skill = c1.selectbox("Skill", skills, index=skills.index(default) if default in skills else 0)
st.session_state["rates_skill"] = skill

sort_by = c2.radio(
    "Rank by", ["Fastest XP", "Most GP", "Cheapest XP (XP per GP spent)"], horizontal=True,
    help="Cheapest XP only lists actions that cost money, ranked by how much XP each GP buys.")

f1, f2 = st.columns(2)
only_can_do = f1.toggle("Only what I can do now", value=profile() is not None, disabled=profile() is None,
                        help="Hides actions above your level.")
hide_limited = f2.toggle("Hide recipes needing boss drops / one-off items", value=True,
                         help="Some recipes need ingredients no skill can make (boss drops, quest items). "
                              "They can look amazing on paper but you can't repeat them for an hour.")

# ---- Build the table ---------------------------------------------------
rows = [r for r in all_rates if r["skill"] == skill]
if only_can_do:
    rows = [r for r in rows if r["can_do"]]
if hide_limited:
    rows = [r for r in rows if not r["has_limited_input"]]
if sort_by.startswith("Fastest"):
    rows.sort(key=lambda r: -r["xp_hr"])
elif sort_by.startswith("Most"):
    rows.sort(key=lambda r: -r["gp_hr"])
else:
    rows = [r for r in rows if r["xp_per_gp"]]
    rows.sort(key=lambda r: -r["xp_per_gp"])

if not rows:
    st.warning("Nothing matches those filters.")
    sidebar_status()
    st.stop()

table = pd.DataFrame([{
    "": icon(r["name"], r["skill"]),
    "Action": r["name"],
    "Level": r["level_req"],
    "XP/hr": r["xp_hr"],
    "Base XP/hr": r["base_xp_hr"],
    "GP/hr": r["gp_hr"],
    "XP per GP": r["xp_per_gp"] if r["xp_per_gp"] is not None else float("nan"),
    "Success": r["success_chance"],
    "Notes": r["note"] or "",
} for r in rows])

st.caption(f"{len(rows)} actions. GP values use bank sell prices: items made minus items used, plus coins. "
           "Click a row for the full breakdown.")
event = st.dataframe(
    table, hide_index=True, use_container_width=True, height=560,
    on_select="rerun", selection_mode="single-row",
    column_config={
        "": st.column_config.ImageColumn(width="small"),
        "XP/hr": st.column_config.NumberColumn(format="localized"),
        "Base XP/hr": st.column_config.NumberColumn(format="localized",
                                                    help="No bonuses, 100% success"),
        "GP/hr": st.column_config.NumberColumn(format="localized"),
        "XP per GP": st.column_config.NumberColumn(format="%.3f"),
        "Success": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
    },
)

# Clicking a row opens that action on the detail page
picked = event.selection.rows if event and event.selection else []
if picked:
    st.session_state["detail_action"] = rows[picked[0]]["action_id"]
    st.switch_page("pages/2_Action_detail.py")

sidebar_status()
