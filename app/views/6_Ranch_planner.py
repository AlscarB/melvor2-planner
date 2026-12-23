"""
Ranch planner - Ranching is passive (it runs alongside whatever else you're
training), so it gets its own page instead of a row in Skill rates.

  1. Your ranch:      what your enclosures make each hour right now, food
                      and upkeep warnings, and quick wins (from your save)
  2. Compare animals: every animal, per animal and per full enclosure, with
                      switches for treats, petting and how full the pen is
"""
import pandas as pd
import streamlit as st

from common import page_title, setup_page, sidebar_status, game_data, profile, rank_overrides, icon, item_name, gp
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner.bonus_engine import my_ranch, ranch_animals

setup_page("Ranch planner", "🐄")
gd, _ = game_data()
page_title("Ranch planner", art="Icons/Ranching")
st.caption("Ranching runs in the background while you train other skills, so its XP is on top of "
           "everything else. Every hour each animal gives XP and products x its **happiness**, and eats.")


def hrs(h):
    """Hours -> '45 min' / '12.5 hrs' / '3.2 days'."""
    if h is None:
        return "-"
    if h < 1:
        return f"{h * 60:.0f} min"
    if h < 48:
        return f"{h:.1f} hrs"
    return f"{h / 24:.1f} days"


# =====================================================================
# 1. Your ranch
# =====================================================================
st.header("1. Your ranch")
ranch = my_ranch(gd, profile(), rank_overrides()) if profile() else None
if not profile():
    st.info("Load your save on the Home page to see your ranch here.")
elif not ranch or not any(land["enclosure"] for land in ranch["lands"]):
    st.info("Your save has no enclosures yet. Use the comparison below to pick your first animals.")
else:
    built = [land for land in ranch["lands"] if land["enclosure"]]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Ranching XP/hr", f"{ranch['totals']['xp_hr']:,.0f}")
    m2.metric("GP/hr (products - food)", gp(round(ranch["totals"]["gp_hr"])))
    m3.metric("Animals", f"{sum(land['animals'] for land in built)} / {sum(land['limit'] or 0 for land in built)}")
    m4.metric("Land bought", f"{sum(land['bought'] for land in ranch['lands'])} / {len(ranch['lands'])}")

    # ---- Food: how long your bank lasts ---------------------------------
    if ranch["food"]:
        st.subheader("Food")
        food_rows = [{"": icon(item_name(f["item"])), "Food": item_name(f["item"]),
                      "Eaten per hour": f["per_hr"], "In bank": f["have"], "Lasts": hrs(f["hours_left"])}
                     for f in sorted(ranch["food"], key=lambda f: f["hours_left"] or 0)]
        st.dataframe(pd.DataFrame(food_rows), hide_index=True, use_container_width=True,
                     column_config={"": st.column_config.ImageColumn(width="small"),
                                    "Eaten per hour": st.column_config.NumberColumn(format="%.1f"),
                                    "In bank": st.column_config.NumberColumn(format="localized")})
        for f in ranch["food"]:
            if f["hours_left"] is not None and f["hours_left"] < 24:
                st.warning(f"**{item_name(f['item'])}** runs out in {hrs(f['hours_left'])}. A hungry animal "
                           "makes nothing at all (no XP, no products), so restock before then.")

    # ---- Enclosures ---------------------------------------------------------
    st.subheader("Enclosures")
    rows = []
    for land in built:
        for g in land["groups"]:
            rows.append({
                "Enclosure": f"{land['land'][4:]}. {land['enclosure']}",
                "Animal": g["animal"],
                "Count": f"{g['count']} / {land['limit']}" if len(land["groups"]) == 1 else str(g["count"]),
                "Children": g["children"], "Happiness": round(g["happiness"] * 100),
                "XP/hr": g["xp_hr"], "GP/hr": g["gp_hr"],
                "First dies in": hrs(g["soonest_death_hrs"]),
                "Maintenance": round(land["maintenance"] * 100),
                "Repair in": hrs(land["hrs_to_75"]) if land["hrs_to_75"] else "Now",
            })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                 column_config={"Happiness": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=130,
                                                                             help="Can go over 100% with treats, "
                                                                                  "petting and a full pen."),
                                "Maintenance": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
                                "XP/hr": st.column_config.NumberColumn(format="%.0f"),
                                "GP/hr": st.column_config.NumberColumn(format="%.0f"),
                                "Repair in": st.column_config.TextColumn(
                                    help="Maintenance drops about 1% an hour. Below 75% the animals get less happy, "
                                         "so repair before then.")})
    st.caption("Children (the first 10% of an animal's life) give half XP and half products. "
               "GP/hr = products minus food at bank sell prices.")

    # ---- Quick wins ---------------------------------------------------------
    tips = []
    by_animal = {a["name"]: a for a in gd.actions if a["skill_id"] == "Ranching"}
    for land in built:
        for g in land["groups"]:
            raw = by_animal.get(g["animal"], {}).get("raw", {})
            if not g["treats_given"] and raw.get("Treats"):
                names = ", ".join(f"{item_name(t['Item'].split(':')[-1])} (+{t['Satisfaction'] * 40:.1f}% happy)"
                                  for t in raw["Treats"])
                tips.append(f"Your **{g['animal']}** animals ({land['land'].replace('Land', 'Land ')}) aren't getting treats. "
                            f"Each treat is eaten once a day: {names}.")
            if g["wants_pets"]:
                tips.append(f"{g['wants_pets']} **{g['animal']}(s)** want petting (+1.6% happy for 2 days).")
        if land["limit"] and land["animals"] < land["limit"]:
            tips.append(f"{land['land'].replace('Land', 'Land ')} has room for "
                        f"{land['limit'] - land['animals']} more animal(s). A fuller pen also earns pack bonuses.")
    if tips:
        st.subheader("Quick wins")
        for t in dict.fromkeys(tips):                 # drop repeats, keep order
            st.markdown(f"- {t}")

# =====================================================================
# 2. Compare animals
# =====================================================================
st.header("2. Compare animals")
st.caption("Per animal and per full enclosure, averaged over the animal's whole life: the half-rate "
           "child stage, the chance of a bonus variant (e.g. Chonky = double products), and its price "
           "spread over its life. Assumes fed and the enclosure kept above 75%.")

c1, c2, c3 = st.columns(3)
treat_pick = c1.radio("Treats", ["Ones in my bank", "All treats", "None"], horizontal=True,
                      help="Each treat is eaten once a day and adds to happiness.")
petted = c2.toggle("Pet them every 2 days", value=True, help="Animals that like petting get +1.6% happiness.")
pack_pick = c3.radio("Enclosure", ["Full", "Just one animal"], horizontal=True,
                     help="Full uses the biggest enclosure you can build (pack bonuses included).")
settings = {"treats": {"Ones in my bank": "bank", "All treats": "all", "None": "none"}[treat_pick],
            "petted": petted, "pack": None if pack_pick == "Full" else 1}
if not profile() and settings["treats"] == "bank":
    settings["treats"] = "none"

only_can = st.toggle("Only animals I can keep now", value=profile() is not None, disabled=profile() is None)
animals = ranch_animals(gd, profile(), rank_overrides(), settings)
if only_can:
    animals = [a for a in animals if a["unlock"] == "ok"]
animals.sort(key=lambda a: -a["full_xp_hr"])

table = pd.DataFrame([{
    "": icon(a["name"], "Ranching"), "Animal": a["name"], "Level": a["level_req"],
    "Happiness": round(a["happiness"] * 100),
    "XP/hr each": a["xp_hr"], "Pen size": a["pack"], "XP/hr full pen": a["full_xp_hr"],
    "GP/hr each": a["gp_hr"], "GP/hr full pen": a["full_gp_hr"],
    "Eats per hr": ", ".join(f"{q:.1f} {item_name(i)}" for i, q in a["inputs"] if q >= 0.05) or "Grazes (free)",
    "Lives": hrs(a["lifespan_hrs"]),
    "Needs": ", ".join(a["missing"]),
} for a in animals])
if table.empty:
    st.warning("No animals match.")
else:
    st.dataframe(table, hide_index=True, use_container_width=True,
                 column_config={"": st.column_config.ImageColumn(width="small"),
                                "Happiness": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=130),
                                "XP/hr each": st.column_config.NumberColumn(format="%.1f"),
                                "XP/hr full pen": st.column_config.NumberColumn(format="%.0f"),
                                "GP/hr each": st.column_config.NumberColumn(format="%.0f",
                                                                            help="Products minus food minus the "
                                                                                 "animal's price spread over its life."),
                                "GP/hr full pen": st.column_config.NumberColumn(format="%.0f"),
                                "Pen size": st.column_config.NumberColumn(
                                    help="Biggest enclosure you can build for it (first tier if you can't build "
                                         "any yet).")})
st.caption("Products are counted at bank sell prices, which undersells materials you'll use for crafting. "
           "Not counted: illness (0.025% a hour, -30% happy until cured) and free animals from breeding.")

sidebar_status()
