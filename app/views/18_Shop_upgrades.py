"""
Shop upgrades - every upgrade you haven't bought: what it costs, what it
really does to your rates, which to buy first, and the total shopping list
(how many Iron Bars etc. you need to buy them all). Maths in planner/shop_plan.py.
"""
import pandas as pd
import streamlit as st

from common import (setup_page, sidebar_status, game_data, rates, profile, need_save_note, item_sources, gp,
                    farm_setup, rank_overrides, _save_token, _STAMP, _shop_and_quests, SKILL_EMOJI)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import shop_plan as sp

setup_page("Shop upgrades", "🛒")
gd, limited = game_data()
prof = profile()
st.title("🛒 Shop upgrades")
need_save_note()
if not prof:
    st.info("This page checks what you've bought and what's in your bank, so it needs your save. "
            "Load it on the Home page.")
    sidebar_status()
    st.stop()
st.caption("Every shop upgrade you haven't bought yet. **Worth** is what it does to your best XP/hr in that skill "
           "(worked out by adding it to your save and re-running the rates). **Effort** is the hours to make the "
           "items you're missing from scratch, plus earning the GP at your best GP/hr.")

# ---------------------------------------------------------------------
# Work it out once per save (it re-runs the rates for every upgrade)
# ---------------------------------------------------------------------
key = (_save_token(), str(st.session_state.get("loadout_try")), _STAMP["version"])
if st.session_state.get("_shop_key") != key:
    with st.spinner("Rating every upgrade (about 15 seconds the first time)..."):
        sources, _, _, _ = item_sources()
        provides, costs, _ = _shop_and_quests()
        st.session_state["_shop_ups"] = sp.upgrades(gd, prof, provides, costs, sources, rates(), limited,
                                                    farm_setup(), rank_overrides())
        st.session_state["_shop_key"] = key
ups = st.session_state["_shop_ups"]

STATUS = {"buy": "✅ Can buy now", "almost": "🟡 Almost", "locked": "🔒 Locked"}


def pct(x):
    return f"{x:+.1%}" if x is not None else "not rated"


def hrs(h):
    if h is None:
        return "?"
    if h < 0.05:
        return "-"
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:,.1f} hrs" if h < 48 else f"{h / 24:,.1f} days")


def cost_text(u):
    parts = [f"{q:,} {(gd.items.get(i) or {}).get('name', i)}" for i, q in u["items"]]
    if u["gp"]:
        parts.insert(0, gp(u["gp"]))
    if u["other_currency"]:
        parts.append(u["other_currency"])
    return " + ".join(parts) or "Free"


# ---------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------
cats = sorted({u["category"] for u in ups})
a, b = st.columns([3, 1])
pick = a.multiselect("Skills / shop sections", cats, default=[], placeholder="All of them",
                     format_func=lambda c: f"{SKILL_EMOJI.get(c, '')} {c}".strip())
next_only = b.toggle("Next tier only", value=False,
                     help="Only upgrades that don't need another upgrade bought first (the next step on each ladder).")
shown = [u for u in ups if (not pick or u["category"] in pick) and (not next_only or u["next_tier"])]

c = st.columns(4)
c[0].metric("Upgrades left", f"{len(shown):,}")
c[1].metric("✅ Can buy now", sum(u["status"] == "buy" for u in shown))
c[2].metric("🟡 Almost", sum(u["status"] == "almost" for u in shown))
c[3].metric("GP to buy them all", gp(sum(u["gp"] for u in shown)))

# ---------------------------------------------------------------------
# 1. Shopping list
# ---------------------------------------------------------------------
st.header("1. Shopping list")
st.caption("Everything the upgrades above cost, added up. **Time to make** is from scratch (gathering the raw "
           "materials too), and the skills it levels are listed. Click a row to see every way to get the item.")
sources, _, _, _ = item_sources()
items, gp_need = sp.shopping_list(gd, shown, prof, sources)
wallet = prof.get("wallet", {}).get("GoldPieces", 0)
rows = [{"Item": "🪙 Gold (GP)", "Needed": gp_need, "You have": wallet, "Still to get": max(0, gp_need - wallet),
         "Time to make": "-", "Levels": "-"}]
rows += [{"Item": r["name"], "Needed": r["need"], "You have": r["have"], "Still to get": r["left"],
          "Time to make": hrs(r["hours"]) if r["left"] else "✅ have enough", "Levels": r["skills"] or "-"}
         for r in items]
ev = st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", on_select="rerun",
                  selection_mode="single-row",
                  column_config={c_: st.column_config.NumberColumn(format="localized")
                                 for c_ in ("Needed", "You have", "Still to get")})
sel = ev.selection.rows if ev and ev.selection else []
if sel and sel[0] > 0:
    st.session_state["source_item"] = items[sel[0] - 1]["item"]
    st.switch_page("views/3_Item_finder.py")

# ---------------------------------------------------------------------
# 2. Recommended
# ---------------------------------------------------------------------
st.header("2. Recommended")
buy_now = sorted([u for u in shown if u["status"] == "buy" and u["xp_pct"] and u["xp_pct"] > 0],
                 key=lambda u: -u["xp_pct"])
best_next = sorted([u for u in shown if u["status"] == "almost" and u["value"]], key=lambda u: -u["value"])
skip = [u for u in shown if u["xp_pct"] is not None and u["xp_pct"] < 0.01 and (u["effort_hrs"] or 0) > 10]
t1, t2, t3 = st.tabs([f"✅ Buy now ({len(buy_now)})", f"⭐ Best value next ({len(best_next)})",
                      f"💤 Skip for now ({len(skip)})"])


def mini(us, extra=None):
    if not us:
        st.caption("Nothing here with these filters.")
        return
    st.dataframe(pd.DataFrame([{
        "Upgrade": u["name"], "Skill": u["category"], "Worth": pct(u["xp_pct"]),
        "GP worth": pct(u["gp_pct"]), "Costs": cost_text(u), "Effort": hrs(u["effort_hrs"]),
        "Gives": u["gives"], **(extra(u) if extra else {}),
    } for u in us[:25]]), hide_index=True, width="stretch",
        column_config={"Costs": st.column_config.TextColumn(width="medium"),
                       "Gives": st.column_config.TextColumn(width="large")})


with t1:
    st.caption("Requirements met and you can afford it today, biggest XP gain first.")
    mini(buy_now)
with t2:
    st.caption("Requirements met, only short on items or GP. Sorted by XP gain per hour of effort.")
    mini(best_next, lambda u: {"Short on": ", ".join(f"{q:,} {(gd.items.get(i) or {}).get('name', i)}"
                                                       for i, q in u["short"]) or "GP"})
with t3:
    st.caption("Under 1% better for your current best action, and over 10 hours of effort. Worth it later, "
               "or for a different action.")
    mini(skip)

# ---------------------------------------------------------------------
# 3. Every upgrade
# ---------------------------------------------------------------------
st.header("3. Every upgrade")
order = {"buy": 0, "almost": 1, "locked": 2}
full = sorted(shown, key=lambda u: (order[u["status"]], -(u["xp_pct"] or 0)))
st.dataframe(pd.DataFrame([{
    "Upgrade": u["name"], "Skill": u["category"], "Section": u["sub"], "Status": STATUS[u["status"]],
    "Needs": u["needs"] or "-", "Worth": pct(u["xp_pct"]), "GP worth": pct(u["gp_pct"]),
    "Costs": cost_text(u), "Effort": hrs(u["effort_hrs"]), "Gives": u["gives"],
} for u in full]), hide_index=True, width="stretch", height=520,
    column_config={"Costs": st.column_config.TextColumn(width="medium"),
                   "Gives": st.column_config.TextColumn(width="large")})
st.caption("**Not rated** means it doesn't change your best action's numbers (it may help other actions, "
           "unlock something, or be a bank / combat upgrade). Values use your bonuses today.")

sidebar_status()
