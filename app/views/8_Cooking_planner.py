"""
Cooking planner - pick the categories you like cooking, then see:

  1. Recipes:            every recipe at your level, with burn chance,
                         XP/hr, XP per ingredient, GP per XP and healing
  2. Cook your bank:     everything your bank can cook (in the categories you
                         picked), in the order that wastes the fewest
                         ingredients, and the level it gets you to
  3. Levelling route:    the best recipe for every level up to a target,
                         grouped into stretches, with hours and ingredients

The maths lives in planner/cooking.py (straight from the game's code).
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, game_data, profile, rank_overrides, icon, item_name, gp, need_save_note
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import cooking as ck

setup_page("Cooking", "🍳")
gd, _ = game_data()
st.title("🍳 Cooking")
st.caption("Every attempt takes 3 s. Your chance to succeed is (69 + your Cooking level) ÷ (69 + the recipe's "
           "difficulty). A burn still **uses up the ingredients** but gives no XP and no food, so a "
           "high-XP recipe that burns a lot can waste more of your stock than it's worth.")
need_save_note()

# "How it works" pictures for Cooking (app/visualisers.py), like the other skill pages
import visualisers as viz  # noqa: E402
with st.expander("🔍 How it works: " + ", ".join(viz.VISUALISERS[k]["title"].split(" ", 1)[1]
                                                for k in viz.for_skill("Cooking"))):
    viz.show(viz.for_skill("Cooking"), key="hiw_Cooking", skill="Cooking")

p = profile()
bank = (p or {}).get("bank", {})
recs = ck.recipes(gd, p, rank_overrides())

# =====================================================================
# Settings
# =====================================================================
c1, c2, c3 = st.columns([2, 2, 1])
present = {r["category"] for r in recs}
cat_ids = [c for c in ck.CATEGORY_ORDER if c in present] + sorted(present - set(ck.CATEGORY_ORDER))
cats = c1.multiselect("Categories", cat_ids, default=["BasicRecipes"],
                      format_func=lambda c: gd.category_names.get(c, c),
                      help="Basic Food is one raw item per cook, so it's the simplest to keep stocked.")
subs = sorted({r["subcat"] for r in recs if r["category"] in cats})
pick_subs = c2.multiselect("Subcategories", subs, default=subs,
                           help="E.g. only Sushi and Soup inside Intermediate Food.")
if p:
    cook = p["skills"].get("Cooking", {"xp": 0, "level": 1})
    my_level, my_xp = cook["level"], cook["xp"]
    level = c3.number_input("Cooking level", 1, ck.MAX_LEVEL, my_level,
                            help="Your level from the save. Change it to see a future level.")
else:
    level = c3.number_input("Cooking level", 1, ck.MAX_LEVEL, 1)
    my_level = level
my_xp = ck.xp_at_level(level) if (not p or level != my_level) else my_xp

o1, o2, o3, o4 = st.columns(4)
only_can = o1.checkbox("Only ones I can cook now", value=True)
only_stock = o2.checkbox("Only ones I have ingredients for", value=False, disabled=not p)
chain = o3.checkbox("Count cooking the bases myself", value=False,
                    help="Intermediate and Advanced recipes use cooked bases (Bread, Soup Base...). "
                         "Ticked, their XP/hr includes the time (and XP) of cooking those bases first, "
                         "and the ingredient lists show the raw items.")
metric = o4.radio("Rank by", list(ck.METRICS), format_func=lambda k: ck.METRICS[k][0])

allowed = {r["id"] for r in recs if r["category"] in cats and r["subcat"] in pick_subs}
if not allowed:
    st.info("Pick at least one category.")
    sidebar_status()
    st.stop()

# =====================================================================
# 1. Recipes
# =====================================================================
st.header("1. Recipes")
rows = [r for r in ck.recipe_table(gd, recs, level, bank, chain=chain) if r["id"] in allowed]
if only_can:
    rows = [r for r in rows if r["unlocked"] and not r["blocked"]]
if only_stock and p:
    rows = [r for r in rows if r["attempts_in_bank"] >= 1]
best_high = ck.METRICS[metric][1]
rows.sort(key=lambda r: (r[metric] is None, -(r[metric] or 0) if best_high else (r[metric] or 0)))


def needs(r):
    """What's stopping you cooking it (level first, then anything else)."""
    out = [f"Cooking {r['level_req']}"] if not r["unlocked"] else []
    return ", ".join(out + r["blocked"])


table = pd.DataFrame([{
    "": icon(r["name"], "Cooking"), "Recipe": r["name"], "Type": r["subcat"],
    "Lvl": r["level_req"], "Difficulty": round(r["difficulty"]),
    "Success": round(r["success"] * 100),
    "XP/hr": round(r["xp_hr"]),
    "XP per ingredient": r["xp_per_set"],
    "GP per XP": r["gp_per_xp"],
    "Heals": r["heals"],
    "Food/hr": round(r["food_hr"]),
    "Cooks in bank": int(r["attempts_in_bank"]) if p else None,
    "Needs": needs(r),
} for r in rows])

if table.empty:
    st.info("Nothing matches those filters.")
else:
    if not p:
        table = table.drop(columns=["Cooks in bank"])
    if not table["Needs"].any():
        table = table.drop(columns=["Needs"])
    st.dataframe(table, hide_index=True, use_container_width=True, column_config={
        "": st.column_config.ImageColumn(width="small"),
        "Success": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100,
                                                   help="Chance each attempt works. The rest burn."),
        "XP/hr": st.column_config.NumberColumn(format="localized",
                                               help="Burns included." + (" Includes cooking the bases."
                                                                         if chain else "")),
        "XP per ingredient": st.column_config.NumberColumn(
            format="%.1f", help="XP for each ingredient (or full set of ingredients) used up, burns included. "
                                "High = your stock goes further."),
        "GP per XP": st.column_config.NumberColumn(
            format="%.2f", help="What the ingredients would sell for, per XP. Low = cheap XP."),
        "Heals": st.column_config.NumberColumn(help="HP one of these heals in combat (before healing bonuses)."),
        "Food/hr": st.column_config.NumberColumn(format="localized", help="Food made per hour, burns taken out."),
        "Cooks in bank": st.column_config.NumberColumn(format="localized",
                                                       help="How many attempts your bank's ingredients cover. Preservation means some attempts don't use them up, so this can be more than the raw items you have."),
    })

    # Explain the top pick in plain words
    top = rows[0]
    st.markdown(f"**Best by {ck.METRICS[metric][0].split(' (')[0].lower()}: {top['name']}**. It burns "
                f"{top['burn']:.0%} of the time at level {level} and gives {top['xp_hr']:,.0f} XP/hr.")
    # The burn trade-off: a faster recipe that wastes more stock
    fast = max(rows, key=lambda r: r["xp_hr"])
    thrifty = max((r for r in rows if r["xp_per_set"]), key=lambda r: r["xp_per_set"], default=None)
    if thrifty and fast["id"] != thrifty["id"]:
        st.caption(f"Trade-off: **{fast['name']}** is fastest, but **{thrifty['name']}** gets the most XP "
                   f"out of each ingredient ({thrifty['xp_per_set']:.1f} vs {fast['xp_per_set']:.1f}).")

    with st.expander("Ingredients each recipe uses per hour"):
        st.caption("Burns included" + (", raw ingredients for the whole chain." if chain else "."))
        ing_rows = []
        for r in rows:
            src = r["raw_hr"].items() if chain else r["ingredients_hr"]
            ing_rows.append({"Recipe": r["name"],
                             "Per hour": ", ".join(f"{q:,.0f} {item_name(i)}" for i, q in src),
                             "Made from cooked items": ", ".join(item_name(i) for i in r["cooked_inputs"]) or "-"})
        st.dataframe(pd.DataFrame(ing_rows), hide_index=True, use_container_width=True)

# =====================================================================
# 2. Cook what's in your bank
# =====================================================================
st.header("2. Cook what's in your bank")
if not p:
    st.info("Load your save on the Home page to plan around what's in your bank.")
else:
    steps, end_xp = ck.bank_plan(recs, my_xp, bank, allowed)
    if not steps:
        st.info("Your bank doesn't have the ingredients for anything in these categories.")
    else:
        b1, b2, b3 = st.columns(3)
        b1.metric("XP from your bank", f"{end_xp - my_xp:,.0f}")
        b2.metric("Cooking level", f"{ck._level_of(my_xp)} → {ck._level_of(end_xp)}")
        b3.metric("Time", f"{sum(s['hours'] for s in steps):.1f} hrs")
        st.caption("Cook these **in this order**. Easiest first, so you've levelled up (and burn less) by the "
                   "time you get to the hard ones. Ingredients used by more than one recipe go to the one "
                   "that gets the most XP from them. Only uses what's in your bank now.")
        st.dataframe(pd.DataFrame([{
            "": icon(s["name"], "Cooking"), "Cook": s["name"], "Attempts": s["attempts"],
            "Burns at start": round(s["burn_start"] * 100),
            "Food made": round(s["made"]), "XP": round(s["xp"]),
            "Level": f"{s['level_before']} → {s['level_after']}",
            "Time": f"{s['hours']:.1f} hrs",
        } for s in steps]), hide_index=True, use_container_width=True, column_config={
            "": st.column_config.ImageColumn(width="small"),
            "Attempts": st.column_config.NumberColumn(format="localized"),
            "Burns at start": st.column_config.NumberColumn(format="%d%%"),
            "Food made": st.column_config.NumberColumn(format="localized"),
            "XP": st.column_config.NumberColumn(format="localized"),
        })

# =====================================================================
# 3. Levelling route
# =====================================================================
st.header("3. Levelling route")
start_level = ck._level_of(my_xp)
if start_level >= ck.MAX_LEVEL:
    st.success("You're already max level.")
else:
    target = st.number_input("Target Cooking level", start_level + 1, ck.MAX_LEVEL,
                             min(ck.MAX_LEVEL, start_level + 10))
    route = ck.level_route(gd, recs, my_xp, target, allowed, metric=metric, chain=chain)
    if route and route[-1]["name"] is None:
        st.warning(f"Nothing in these categories can be cooked at level {route[-1]['from']}. "
                   "Add another category.")
        route = route[:-1]
    if route:
        total_hrs = sum(s["hours"] for s in route)
        st.caption(f"Ranked by **{ck.METRICS[metric][0]}**. Total: **{total_hrs:.1f} hrs** "
                   f"({sum(s['attempts'] for s in route):,.0f} attempts). Your success chance goes up as "
                   "you level, so the best recipe changes along the way.")

        def ing_text(s):
            """'1,200 Raw Lobster (have 1,702)', short of stock in bold."""
            parts = []
            for i, q in sorted(s["ingredients"].items(), key=lambda kv: -kv[1]):
                have = bank.get(i, 0)
                txt = f"{q:,.0f} {item_name(i)}"
                if p:
                    txt += f" (have {have:,})" if have >= q else f" (short {q - have:,.0f})"
                parts.append(txt)
            return ", ".join(parts)

        st.dataframe(pd.DataFrame([{
            "": icon(s["name"], "Cooking"), "Cook": s["name"], "Levels": f"{s['from']} → {s['to']}",
            "Burns": f"{1 - s['success_start']:.0%} → {1 - s['success_end']:.0%}",
            "Time": f"{s['hours']:.1f} hrs", "Attempts": round(s["attempts"]),
            "Ingredients": ing_text(s),
        } for s in route]), hide_index=True, use_container_width=True, column_config={
            "": st.column_config.ImageColumn(width="small"),
            "Attempts": st.column_config.NumberColumn(format="localized"),
            "Ingredients": st.column_config.TextColumn(width="large"),
        })
        st.caption("Ingredients are the raw ones." if chain else "Ingredients are what the recipe itself uses.")
        if any(r["bonuses_skipped"] for r in recs if r["id"] in allowed):
            skipped = sorted({s for r in recs if r["id"] in allowed for s, _, _ in r["bonuses_skipped"]})
            st.caption("Bonuses not in the maths yet: " + ", ".join(skipped))

sidebar_status()
