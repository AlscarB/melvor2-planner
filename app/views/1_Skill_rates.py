"""
All skills - one row per skill: your level, the fastest XP and best GP you
can do right now, and how long your next level takes. Click a row to open
that skill's own page (which has the full ranked list).

(The file is still called 1_Skill_rates.py so old links and git history keep
working. Each skill's own page is drawn by app/skill_page.py.)
"""
import pandas as pd
import streamlit as st

from common import page_title, setup_page, sidebar_status, rates, profile, need_save_note, open_skill, SKILL_EMOJI, game_data
from skill_page import xp_for, _hrs, mark_used_up, limited

setup_page("All skills", "📈")
page_title("All skills", art="Icons/SkillIcon")
need_save_note()
st.caption("The fastest XP and best GP you can do right now in each skill. "
           "Click a row to open that skill's page with every action ranked.")

prof = profile()
skills_me = (prof or {}).get("skills", {})
by_skill = {}
for r in mark_used_up(game_data()[0], rates()):
    by_skill.setdefault(r["skill"], []).append(r)


def best(rows, key):
    """Best repeatable action you can do now (no boss drops, one-off items or used-up tools)."""
    ok = [r for r in rows if r["unlock"] in ("ok", "equip") and not limited(r) and r[key] > 0]
    return max(ok, key=lambda r: r[key], default=None)


table, order = [], []
for skill in sorted(by_skill):
    rows = by_skill[skill]
    fx, fg = best(rows, "xp_hr"), best(rows, "gp_hr")
    me = skills_me.get(skill)
    nxt = None
    if me and me["level"] < 99 and fx and skill not in ("Farming", "Ranching"):
        nxt = (xp_for(me["level"] + 1) - me["xp"]) / fx["xp_hr"]
    table.append({
        "Skill": f"{SKILL_EMOJI.get(skill, '')} {skill}",
        "Level": me["level"] if me else None,
        "Fastest XP": fx["name"] if fx else "-",
        "XP/hr": round(fx["xp_hr"]) if fx else None,
        "Best GP": fg["name"] if fg else "-",
        "GP/hr": round(fg["gp_hr"]) if fg else None,
        "Next level in": "99!" if me and me["level"] >= 99 else _hrs(nxt),
    })
    order.append(skill)

# Rates per plot / per animal aren't comparable with active skills
st.caption("Farming is per plot and Ranching per animal, since both run on their own in the background "
           "(so no time to next level). Actions that use up limited items, like Golden Fallen Star, "
           "are left out: see Money making for those.")
event = st.dataframe(
    pd.DataFrame(table), hide_index=True, width="stretch", height=640,
    on_select="rerun", selection_mode="single-row",
    column_config={"XP/hr": st.column_config.NumberColumn(format="localized"),
                   "GP/hr": st.column_config.NumberColumn(format="localized")})
picked = event.selection.rows if event and event.selection else []
if picked:
    open_skill(order[picked[0]])

sidebar_status()
