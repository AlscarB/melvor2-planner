"""
Prayer - where to get Prayer points, what's in your bank, how long your
points last, and Prayer XP.

  1. Best ways to get points: enemies and skill actions ranked by points
     per hour (bones, ashes and dust buried, blessed logs burned)
  2. Your bank: everything that turns into points, cheapest first
  3. How long your points last: pick prayers and an enemy
  4. Prayer XP: every prayer you have, XP per hour and XP per point

The maths is in planner/prayer.py (formulas from the game's code).
"""
import pandas as pd
import streamlit as st

from common import page_title, guide_link
from common import (setup_page, sidebar_status, game_data, rates, profile, gp, need_save_note,
                    item_sources, combat_data, combat_setup, rank_overrides, SKILL_EMOJI)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import prayer as pr
from planner import combat as cb

setup_page("Prayer", "✨")
gd, _ = game_data()
cd = combat_data()
prof = profile()
page_title("Prayer", SKILL_EMOJI["Prayer"], art="Icons/Prayer")
guide_link("prayer", "How this works")
need_save_note()

# ---------------------------------------------------------------------
# Header: level, points banked, bury bonus, prayers unlocked
# ---------------------------------------------------------------------
pct, flat, bonus_from = pr.bury_bonus(gd, prof, rank_overrides())
unlocked, slots = cb.prayer_options(cd, prof)
points_now = (prof or {}).get("wallet", {}).get("PrayerPoints", 0)
if prof:
    c = st.columns(4)
    c[0].metric("Prayer level", f"{prof['skills'].get('Prayer', {}).get('level', 1)} / 99")
    c[1].metric("Prayer points", f"{points_now:,}")
    c[2].metric("Bury bonus", f"+{pct:.0%}" if pct or flat else "None",
                help="; ".join(bonus_from) or "Prayer Mastery Guild rank 4 (Skilled) gives +25% points from burying.")
    c[3].metric("Prayers unlocked", f"{len(unlocked)} / {len(cd.prayers)}")
st.caption("Points come from **burying** bones, ashes and Magic Dust (instant, from the bank) or **burning** "
           "blessed logs in Firemaking. Each prayer then costs points every attack turn: defensive ones on "
           "the enemy's turn, offensive ones on yours.")

sources, combat_note, enemies, dungeons = item_sources()
all_rates = rates()

# ---------------------------------------------------------------------
# 1. Best ways to get points
# ---------------------------------------------------------------------
st.header("1. Best ways to get Prayer points")
a, b = st.columns(2)
can_do_only = a.toggle("Only what I can do now", value=prof is not None, disabled=prof is None)
risk_pick = b.selectbox("Combat risk", ["Safe only", "Safe + Needs food", "Everything"], index=1)
risk = {"Safe only": ("Safe",), "Safe + Needs food": ("Safe", "Needs food"),
        "Everything": ("Safe", "Needs food", "Too risky")}[risk_pick]
rows = pr.methods(gd, all_rates, enemies, prof, rank_overrides(), can_do_only, risk)
st.caption("Points per hour of active time: buried items count straight away, blessed logs add the "
           "time to burn them. **GP given up per point** is what you'd get selling those items instead, "
           "so lower is a better deal. " + (combat_note or ""))
if not rows:
    st.info("Nothing gives Prayer points with these settings." +
            ("" if enemies else " Load a save with a weapon equipped to include enemies."))
    event = None
else:
    event = st.dataframe(pd.DataFrame([{
        "Method": r["method"], "Type": "⚔️ Combat" if r["type"] == "Combat" else f"🛠️ {r['detail']}",
        "Where": r["detail"] if r["type"] == "Combat" else "",
        "Points/hr": round(r["pp_hr"]), "GP given up per point": round(r["gp_per_pp"], 2),
        "GP/hr (rest of loot)": round(r["gp_hr"]), "XP/hr": round(r["xp_hr"]), "XP in": r["xp_skill"],
        "Danger": r["danger"], "Drops": r["drops"], "Needs": r["needs"] or "-",
    } for r in rows]), hide_index=True, width="stretch", height=420, on_select="rerun",
        selection_mode="single-row",
        column_config={"Points/hr": st.column_config.NumberColumn(format="localized"),
                       "GP/hr (rest of loot)": st.column_config.NumberColumn(format="localized"),
                       "XP/hr": st.column_config.NumberColumn(format="localized"),
                       "Drops": st.column_config.TextColumn(width="large")})
picked = event.selection.rows if event and event.selection else []
if picked:
    kind, target = rows[picked[0]]["link"]
    if kind == "action":
        st.session_state["detail_action"] = target
        st.switch_page("views/2_Action_detail.py")
    else:
        st.switch_page("views/7_Combat.py")

# ---------------------------------------------------------------------
# 2. Your bank
# ---------------------------------------------------------------------
st.header("2. Your bank")
bank = pr.bank_plan(gd, all_rates, prof, rank_overrides())
if not prof:
    st.info("Load your save to see what's in your bank.")
elif not bank:
    st.info("Nothing in your bank turns into Prayer points right now.")
else:
    total_pp, total_gp = bank[-1]["total_pp"], bank[-1]["total_gp"]
    c = st.columns(3)
    c[0].metric("Points from everything", f"{total_pp:,.0f}")
    c[1].metric("Sell value you'd give up", gp(total_gp))
    c[2].metric("Points you'd have", f"{points_now + total_pp:,.0f}")
    st.caption("Sorted cheapest first: bury or burn from the top down and stop when you have enough, "
               "so the items worth the most GP per point are the ones you keep.")
    st.dataframe(pd.DataFrame([{
        "Item": r["name"], "How": r["how"], "You have": r["qty"], "Points each": round(r["pp_each"], 1),
        "Points": round(r["pp"]), "GP each": r["sell_each"], "GP per point": round(r["gp_per_pp"], 2),
        "Running points": round(r["total_pp"]), "Burn time": ("under 1 min" if r["mins"] < 1 else f"{r['mins']:.0f} min") if r["mins"] else "-",
    } for r in bank]), hide_index=True, width="stretch",
        column_config={"Points": st.column_config.NumberColumn(format="localized"),
                       "Running points": st.column_config.NumberColumn(format="localized")})

# ---------------------------------------------------------------------
# 3 + 4 need a fight: your gear against one enemy
# ---------------------------------------------------------------------
setup, why = combat_setup(cd)
st.header("3. How long your points last")
if not setup:
    st.info(why)
    sidebar_status()
    st.stop()

open_enemies = sorted((e for e in enemies or [] if e["unlocked"]), key=lambda e: -e["combat_xp_hr"])
if not open_enemies:
    st.info("No enemies unlocked yet.")
    sidebar_status()
    st.stop()
names = {e["enemy"]: f"{e['name']} ({e['area']})" for e in open_enemies}
a, b = st.columns([1, 2])
eid = a.selectbox("Enemy", list(names), format_func=names.get,
                  help="Defaults to the enemy giving you the most combat XP right now.")
pnames = {p: cb.display(cd.prayers[p]) for p in unlocked}
chosen = b.multiselect("Prayers", sorted(unlocked, key=lambda p: pr.prayer_cost(cd, p)[0]),
                       format_func=lambda p: f"{pnames[p]} ({pr.prayer_cost(cd, p)[0]} pt"
                                             f"{'s' if pr.prayer_cost(cd, p)[0] > 1 else ''})",
                       max_selections=sum(slots.values()) or None,
                       help="You can run as many prayers as you have slots: "
                            + (", ".join(f"{n} {t}" for t, n in slots.items()) or "none yet"))

levels = cb.player_levels(prof)
args = (setup["loadout"], setup["stance"], setup["spell"])
enemy, _ = cb.build_enemy(cd, eid)
prayer_xp_bonus = setup["xp_mods"].get("Prayer", 0)


def fight_with(prayers):
    """One fight against the picked enemy with these prayers on."""
    _, _, out = cb.evaluate(cd, levels, *args, tuple(prayers), setup["mods"], setup["xp_mods"], [eid], gd)
    return out[0]


if chosen:
    res = fight_with(chosen)
    use = pr.drain_hr(cd, chosen, res, enemy.interval)
    xp = pr.prayer_xp_hr(cd, chosen, res, prayer_xp_bonus)
    bank_pp = bank[-1]["total_pp"] if bank else 0
    # Points coming in from this enemy's own drops (any risk level, can-do or not)
    gain = next((m["pp_hr"] for m in pr.methods(gd, all_rates, [e for e in enemies if e["enemy"] == eid], prof,
                                               rank_overrides(), False, ("Safe", "Needs food", "Too risky"))), 0)
    net = gain - use
    c = st.columns(5)
    c[0].metric("Points used per hour", f"{use:,.0f}")
    c[4].metric("Net with its drops", f"{net:+,.0f}/hr",
                help=f"It drops about {gain:,.0f} points/hr of bones etc. (if you bury them). "
                     "Positive means this fight pays for its own prayers.")
    c[1].metric("Your points last", f"{points_now / use:.1f} hrs" if use else "-")
    c[2].metric("Plus your bank", f"{(points_now + bank_pp) / use:.1f} hrs" if use else "-",
                help="If you also bury / burn everything in section 2.")
    c[3].metric("Prayer XP per hour", f"{xp:,.0f}")
    mine, theirs = pr.turns_hr(res, enemy.interval)
    st.caption(f"You attack ~{mine:,.0f} times an hour and {cb.display(cd.enemies[eid])} ~{theirs:,.0f} "
               f"times (only while it's alive). Kill time with these prayers: {res['kill_s']:.1f}s.")
else:
    st.caption("Pick one or more prayers to see how fast they use your points.")

# ---------------------------------------------------------------------
# 4. Prayer XP
# ---------------------------------------------------------------------
st.header("4. Prayer XP")
st.caption("Every hit that does damage while a prayer is on gives √(3 + 0.2 × damage × total prayer cost) "
           "XP. Because of the square root, cheap prayers give the most **XP per point** and dear ones the "
           f"most **XP per hour**. Against {cb.display(cd.enemies[eid])}, one prayer at a time:")
xp_rows = []
for p in unlocked:
    res = fight_with([p])
    use = pr.drain_hr(cd, [p], res, enemy.interval)
    xp = pr.prayer_xp_hr(cd, [p], res, prayer_xp_bonus)
    cost, who = pr.prayer_cost(cd, p)
    xp_rows.append({"Prayer": pnames[p], "Cost": cost, "Charges on": "Your turn" if who == "Player" else "Enemy's turn",
                    "Prayer XP/hr": round(xp), "Points/hr": round(use),
                    "XP per point": round(xp / use, 2) if use else None,
                    "Combat XP/hr": round(res["combat_xp_hr"])})
xp_df = pd.DataFrame(xp_rows).sort_values("Prayer XP/hr", ascending=False)
best_rate = xp_df.iloc[0]
best_value = xp_df.sort_values("XP per point", ascending=False).iloc[0]
c = st.columns(2)
c[0].metric("Fastest Prayer XP", f"{best_rate['Prayer']}", f"{best_rate['Prayer XP/hr']:,} XP/hr",
            delta_color="off")
c[1].metric("Points go furthest", f"{best_value['Prayer']}", f"{best_value['XP per point']} XP per point",
            delta_color="off")
st.dataframe(xp_df, hide_index=True, width="stretch",
             column_config={"Prayer XP/hr": st.column_config.NumberColumn(format="localized"),
                            "Points/hr": st.column_config.NumberColumn(format="localized"),
                            "Combat XP/hr": st.column_config.NumberColumn(format="localized")})
st.caption("Combat XP/hr shows what the prayer does to your kill speed. Prayers that only help "
           "defence don't change it. Running two prayers adds their costs together.")

sidebar_status()
