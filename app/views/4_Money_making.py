"""
Money making - every way to make GP, ranked at YOUR rates.

  1. Best active money:  skill actions, enemies, dungeons and crafting
                         chains (gather everything, sell the end item)
  2. Limited stock:      actions that use up an item you can't buy
                         (Sightings Logs, Lockpicks): great while it lasts
  3. Passive income:     farming plots, the grain mill, your ranch
  4. Best combo:         top active method + all passive income

The maths is in planner/money.py. Prices are the game's sell prices.
"""
import re

import pandas as pd
import streamlit as st

from common import page_title, combat_data, combat_setup
from common import (setup_page, sidebar_status, game_data, rates, profile, gp, need_save_note,
                    item_sources, farm_setup_box, rank_overrides, farm_plot_counts, _save_token)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import money as mo, money_explain as mx, combat as cb
from planner.bonus_engine import my_ranch

setup_page("Money making", "💰")
gd, _ = game_data()
page_title("Money making", art="GP")
need_save_note()
prof = profile()


def plot_name(cat):
    """'MillFarm' -> 'Mill Farm' when the game's name isn't loaded."""
    return gd.category_names.get(cat) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cat)

# ---------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------
c1, c2, c3 = st.columns(3)
can_do_only = c1.toggle("Only what I can do now", value=True)
use_bank = c2.toggle("Count my bank", value=False,
                     help="Off: only income you can keep up forever (you gather everything yourself). "
                          "On: also crafting from ingredients you already have (one-off money).")
risk_pick = c3.selectbox("Combat risk", ["Safe only", "Safe + Needs food"], index=0)
risk = ("Safe",) if risk_pick == "Safe only" else ("Safe", "Needs food")
types = st.multiselect("Show", ["Skill", "Combat", "Dungeon", "Chain"],
                       default=["Skill", "Combat", "Dungeon", "Chain"])

with st.spinner("Working out every money method..."):
    sources, combat_note, enemies, dungeons = item_sources()
    all_rates = rates()
    skill = mo.skill_rows(gd, all_rates, sources, prof, can_do_only, use_bank)
    active = [r for r in skill if not r["limited"]]
    limited = [r for r in skill if r["limited"]]
    # Combat counts loot minus the food you'd eat (same as the Combat page's Net GP/hr)
    cd = combat_data()
    setup_, _ = combat_setup(cd)
    food = cb.food_plan(cd, prof, 1.0, setup_["mods"]) if setup_ else None
    active += mo.combat_rows(enemies, dungeons, can_do_only, risk, food,
                             sell=lambda i: (gd.items.get(i) or {}).get("sell_gp", 0))
    active += mo.chain_rows(gd, sources, can_do_only)
active = sorted((r for r in active if r["type"] in types), key=lambda r: -r["gp_hr"])

# ---------------------------------------------------------------------
# 1. Best active money
# ---------------------------------------------------------------------
st.header("1. Best active money")
st.caption("GP per hour of you actually doing it. Items count at their bank **sell price** (you get that GP "
           "when you sell them), GP dropped or paid counts as it is. Combat takes off the food you'd eat. Chains "
           "count the time to gather every ingredient yourself, then sell the finished item. "
           "**Click a row to see exactly where its GP comes from.**")
if combat_note:
    st.caption(combat_note)
TYPE_ICON = {"Skill": "🛠️ Skill", "Combat": "⚔️ Combat", "Dungeon": "🏰 Dungeon", "Chain": "🔗 Chain"}
# Breakdowns for the rows shown (where the GP comes from)
for r in active[:300]:
    r["_bd"] = mx.explain(gd, cd, r, food)
table = pd.DataFrame([{
    "Method": r["method"], "Type": TYPE_ICON[r["type"]], "Where / how": r["detail"],
    "GP/hr": round(r["gp_hr"]), "Where the GP comes from": mx.summary(r["_bd"]),
    "XP/hr": round(r["xp_hr"] or 0), "XP in": r["xp_skill"],
    "Needs": r["needs"] or "-", "Notes": r["note"] or "",
} for r in active[:300]])
if table.empty:
    st.info("Nothing matches these settings.")
    event = None
else:
    event = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun",
                         selection_mode="single-row",
                         column_config={"GP/hr": st.column_config.NumberColumn(format="localized"),
                                        "XP/hr": st.column_config.NumberColumn(format="localized"),
                                        "Where the GP comes from": st.column_config.TextColumn(
                                            width="large", help="Selling = items at bank sell price. GP "
                                                                "dropped/paid = coins straight to you. "
                                                                "Click the row for the full breakdown.")},
                         key="money_table")
    if len(active) > 300:
        st.caption(f"Showing the top 300 of {len(active):,}.")

# Clicking a row shows where its GP comes from, with a button to open it
picked = event.selection.rows if event and event.selection else []
if picked:
    row = active[picked[0]]
    bd = row.get("_bd")
    with st.container(border=True):
        st.subheader(f"💡 Where {row['method']}'s {row['gp_hr']:,.0f} GP/hr comes from")
        if not bd:
            st.caption("No breakdown for this one yet.")
        else:
            KIND = {"coins": "💰 GP straight to you", "sell": "📦 Sell", "use": "🧺 Ingredient",
                    "buy": "🛒 Shop", "food": "🍖 Food"}
            def per_hr_text(v):
                return f"{v:,.1f}" if v < 100 else f"{v:,.0f}"
            lines = [{"": KIND.get(x["kind"], ""), "What": x["what"], "Per hour": per_hr_text(x["per_hr"]),
                      "Each (GP)": f"{x['each']:,.0f}", "GP/hr": f"{x['gp_hr']:,.0f}", "Share": f"{x['share']:.0%}"}
                     for x in bd["income"]]
            lines += [{"": KIND.get(x["kind"], ""), "What": x["what"], "Per hour": per_hr_text(x["per_hr"]),
                       "Each (GP)": f"{x['each']:,.0f}", "GP/hr": f"-{x['gp_hr']:,.0f}", "Share": ""}
                      for x in bd["costs"]]
            lines.append({"": "", "What": "Total", "Per hour": "", "Each (GP)": "",
                          "GP/hr": f"{bd['total']:,.0f}", "Share": ""})
            st.dataframe(pd.DataFrame(lines), hide_index=True, width="stretch")
            coins = sum(x["gp_hr"] for x in bd["income"] if x["kind"] == "coins")
            sold = bd["gross"] - coins
            bits = []
            if coins:
                bits.append(f"**{coins:,.0f} GP/hr** lands in your wallet straight away")
            if sold:
                bits.append(f"**{sold:,.0f} GP/hr** is items you'd sell at their bank sell price")
            if bits:
                st.markdown(" and ".join(bits) + ".")
            for n_ in bd["notes"]:
                st.caption(n_)
        kind, target = row["link"]
        label = {"action": "Open in Action detail", "item": "Open in Item finder"}.get(kind, "Open in Combat")
        if st.button(label + " →", key="money_open"):
            if kind == "action":
                st.session_state["detail_action"] = target
                st.switch_page("views/2_Action_detail.py")
            elif kind == "item":
                st.session_state["source_item"] = target
                st.switch_page("views/3_Item_finder.py")
            else:
                if kind == "enemy":
                    st.session_state["combat_tab_default"] = "2. Best enemies"
                    st.session_state["combat_enemy"] = target
                st.switch_page("views/7_Combat.py")

# ---------------------------------------------------------------------
# 2. Limited stock
# ---------------------------------------------------------------------
if limited:
    st.header("2. Limited by an item you use up")
    st.caption("These use up a toolbelt item the shop doesn't sell, like Sightings Logs (random "
               "Astrology and Firemaking events) or Lockpicks (pickpocketing). Big GP/hr, "
               "but only until your stock runs out.")
    st.dataframe(pd.DataFrame([{
        "Method": r["method"], "Skill": r["detail"], "GP/hr": round(r["gp_hr"]),
        "Your stock lasts": f"{r['lasts_hrs']:.1f} hrs" if r["lasts_hrs"] is not None else "-",
        "GP from your stock": round(r["gp_hr"] * (r["lasts_hrs"] or 0)),
        "Notes": r["note"],
    } for r in sorted(limited, key=lambda r: -r["gp_hr"] * (r["lasts_hrs"] or 0))]),
        hide_index=True, width="stretch",
        column_config={"GP/hr": st.column_config.NumberColumn(format="%d"),
                       "GP from your stock": st.column_config.NumberColumn(format="%d")})

# ---------------------------------------------------------------------
# 3. Passive income
# ---------------------------------------------------------------------
st.header("3. Passive income")
st.caption("Runs on its own while you do something else, so it stacks on top of active money. "
           "Rates are per hour of real time.")
farm_setup_box()
ranch = my_ranch(gd, prof, rank_overrides()) if prof else None
passive = mo.passive_rows(rates(), ranch)

total_plots, _ = mo.plot_counts(gd)
st.subheader("Farming")
owned = farm_plot_counts()
if owned is None:
    st.caption("Load your save to fill in how many plots you've bought. Until then each type counts as 1.")
else:
    st.caption("Plot counts come from your save. Change them to plan for plots you'll buy.")
plots = {}
best_farm = {c: f for c, f in passive["best_farm"].items() if f["gp_hr"] > 0}
cols = st.columns(max(1, len(best_farm)))
for col, (cat, f) in zip(cols, sorted(best_farm.items(), key=lambda kv: -kv[1]["gp_hr"])):
    name = plot_name(cat)
    start = owned.get(cat, 0) if owned is not None else 1
    plots[cat] = col.number_input(f"{name} plots", 0, total_plots.get(cat, 10), start,
                                  key=f"plots_{cat}_{_save_token()}")
    col.caption(f"Best: **{f['method']}**, {gp(f['gp_hr'])}/hr per plot ({f['grow_hrs']:.1f} hr grow)")
if not best_farm:
    st.info("No crop makes money for you yet.")
with st.expander("Every crop, GP per plot per hour"):
    st.dataframe(pd.DataFrame([{"Crop": f["method"], "Plot type": plot_name(f["category"]),
                                "GP/hr per plot": round(f["gp_hr"]), "XP/hr per plot": round(f["xp_hr"]),
                                "Grow time (hrs)": round(f["grow_hrs"], 1)} for f in passive["farm"]]),
                 hide_index=True, width="stretch")

c1, c2 = st.columns(2)
with c1:
    st.subheader("Grain mill")
    m = passive["best_mill"]
    if m and m["gp_hr"] > 0:
        st.metric(f"Best: {m['method']}", f"{gp(m['gp_hr'])}/hr")
        st.caption("After taking off what the crops it uses would sell for.")
    else:
        st.info("The mill doesn't make you money yet.")
with c2:
    st.subheader("Ranch")
    if passive["ranch_gp_hr"] is not None:
        st.metric("Your animals right now", f"{gp(passive['ranch_gp_hr'])}/hr")
        st.caption("From the Ranch planner's maths, using the animals in your save.")
    else:
        st.info("Load a save with ranch animals to see this.")

# ---------------------------------------------------------------------
# 4. Best combo
# ---------------------------------------------------------------------
st.header("4. Your best combo")
best = active[0] if active else None
c = mo.combo(best, passive, plots)
cols = st.columns(5)
cols[0].metric("Total", f"{gp(c['total'])}/hr")
cols[1].metric(f"Active: {best['method'] if best else '-'}", f"{gp(c['active'])}/hr")
cols[2].metric("Farming", f"{gp(c['farm'])}/hr")
cols[3].metric("Grain mill", f"{gp(c['mill'])}/hr")
cols[4].metric("Ranch", f"{gp(c['ranch'])}/hr")
st.caption("Sell prices only (there's no player market). Items that are worth more stockpiled, "
           "like quest hand-ins, still count at their sell price.")

# ---------------------------------------------------------------------
# 5. Bank upgrades (instant money from items you already have)
# ---------------------------------------------------------------------
st.header("5. Bank upgrades that make money")
st.caption("Some items upgrade into a better one right in the bank (e.g. 100 Amulet of Ranged → an Elite "
           "Amulet of Ranged, or two key halves → a chest key). These are the ones where what you get sells "
           "for more than what you put in, so upgrading then selling is free GP.")
from planner import upgrades as up                                   # noqa: E402
ups = up.upgrade_rows(gd, prof, rank_overrides())
if not ups:
    st.info("No upgrades make money right now.")
else:
    bank = (prof or {}).get("bank", {})
    ready = [u for u in ups if u["can"] > 0]
    if prof:
        c = st.columns(2)
        c[0].metric("Upgrades you can do now", f"{sum(u['can'] for u in ready):,}")
        c[1].metric("GP from doing them all", gp(sum(u["total"] for u in ready)))

    def progress(u):
        """How close your bank is: the input you're shortest on, e.g. '81 / 100 Amulet of Ranged'."""
        if not prof:
            return "-"
        worst = min(u["inputs"], key=lambda iq: bank.get(iq[0], 0) / iq[1])
        name = (gd.items.get(worst[0]) or {}).get("name", worst[0])
        return f"{bank.get(worst[0], 0):,} / {worst[1]:,} {name}"

    table = pd.DataFrame([{
        "Upgrade into": f"{u['qty']:,} × {u['name']}" if u["qty"] > 1 else u["name"],
        "Costs": u["input_text"], "GP per upgrade": round(u["profit"]),
        "You can do": u["can"] if u["allowed"] else "-", "Total GP": round(u["total"]),
        "Closest": progress(u) if u["can"] == 0 else "ready",
        "Needs": u["needs"] or "-",
    } for u in ups])
    event_up = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                            column_config={"GP per upgrade": st.column_config.NumberColumn(format="localized"),
                                           "Total GP": st.column_config.NumberColumn(format="localized"),
                                           "Costs": st.column_config.TextColumn(width="large")})
    st.caption("Click a row to see where to get the part you're shortest on (Item finder). "
               "Values use the game's sell prices.")
    pick = event_up.selection.rows if event_up and event_up.selection else []
    if pick:
        u = ups[pick[0]]
        short = min(u["inputs"], key=lambda iq: bank.get(iq[0], 0) / iq[1])[0]
        st.session_state["source_item"] = short
        st.switch_page("views/3_Item_finder.py")

sidebar_status()
