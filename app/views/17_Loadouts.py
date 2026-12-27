"""
Loadouts - every skill's suggested toolbelt swaps in one place, so you can
do them all in one sitting. Uses the same optimiser as the floating panel
on each skill page (planner/loadout.py, cached in app/loadout_ui.py).
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, game_data, profile, need_save_note, open_skill, SKILL_EMOJI, \
    SKILL_GROUPS
from loadout_ui import cached_optimise, item_pic
from common import icon

setup_page("Loadouts", "🧰")
gd, _ = game_data()
st.title("🧰 Loadouts")
need_save_note()
if not profile():
    st.info("This page compares your toolbelts with what you own, so it needs your save. Load it on the Home page.")
    sidebar_status()
    st.stop()

st.caption("For each skill: the swaps from items you already own, and the best upgrade you could get. "
           "It optimises for your best action in that skill. Each skill page has the full slot-by-slot panel "
           "on the right.")
goal = st.segmented_control("Optimise for", ["XP", "GP"], default="XP", key="lo_all_goal") or "XP"
metric = "xp_hr" if goal == "XP" else "gp_hr"

# Skills that have toolbelt slots (combat skills use the Combat page's gear optimiser)
skills = [s for s in SKILL_GROUPS["Non-Combat"] + SKILL_GROUPS["Passive"]
          if any(sid.startswith(s) for sid in (gd.combat.get("ToolbeltSlot") or {}))]
bar = st.progress(0.0, text="Trying every item in every skill...")
rows, results = [], []
for n, sk in enumerate(skills, 1):
    res = cached_optimise(sk, metric)
    bar.progress(n / len(skills), text=f"Trying every item... ({sk})")
    if not res:
        continue
    results.append((sk, res))
    gain = (res["combo"] - res["base"]) / res["base"] if res["base"] else 0
    owned = [s for s in res["slots"] if s["owned"]]
    gets = sorted([s for s in res["slots"] if s["get"] and not s["get"]["own"]], key=lambda s: -s["get"]["pct"])
    rows.append({
        "Icon": icon(sk, sk),
        "Skill": sk, "For": res["action"],
        "Swap in what you own": ", ".join(f"{s['pretty']}: {s['owned']['name']}" for s in owned) or "-",
        "Gain": f"{gain:+.1%}" if owned else "-",
        "Get": item_pic(gets[0]["get"]["item"]) if gets else None,
        "Best upgrade to get": f"{gets[0]['get']['name']} ({gets[0]['pretty']}, {gets[0]['get']['pct']:+.1%})"
        if gets else "-",
        "_gain": gain,
    })
bar.empty()

with_swaps = sum(1 for r in rows if r["Gain"] != "-")
st.metric("Skills you can improve with items you own", f"{with_swaps} / {len(rows)}")
df = pd.DataFrame(sorted(rows, key=lambda r: -r["_gain"])).drop(columns=["_gain"])
event = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                     column_config={"Icon": st.column_config.ImageColumn("", width="small"),
                                    "Get": st.column_config.ImageColumn("", width="small"),
                                    "Swap in what you own": st.column_config.TextColumn(width="large"),
                                    "Best upgrade to get": st.column_config.TextColumn(width="large")})
picked = event.selection.rows if event and event.selection else []
if picked:
    name = df.iloc[picked[0]]["Skill"]
    open_skill(name)

c1, c2 = st.columns([1, 3])
if c1.button("Try all the swaps", type="primary", disabled=not with_swaps,
             help="Every page uses these loadouts until you switch back (sidebar)."):
    tries = st.session_state.setdefault("loadout_try", {})
    for sk, res in results:
        if res["swaps"]:
            tries[sk] = {**tries.get(sk, {}), **res["swaps"]}
    st.rerun()
c2.caption("An item can only be in one place in the game, so if a swap takes something from another skill's "
           "toolbelt, that skill loses it. The 'in' note on each skill page says where an item is now.")

sidebar_status()
