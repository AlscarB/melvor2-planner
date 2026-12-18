"""
Item finder - search any item and see:

  1. Every way to get it:  skills, enemy drops, dungeon rewards, chests,
                           shops and quests, ranked by how many you'd get
                           per hour at YOUR rates
  2. Make it from scratch: for crafted/cooked items, the whole chain down to
                           what you gather, minus your bank, with hours,
                           XP per skill and GP
  3. Used in:              what you can turn it into

Replaces the old Item sources page. The maths is in planner/sources.py.
"""
import re

import pandas as pd
import streamlit as st

from common import (setup_page, sidebar_status, game_data, rates, profile, rank_overrides, query, icon,
                    item_name, gp, need_save_note, _STAMP)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import combat as cb, sources as so

setup_page("Item finder", "🔎")
gd, _ = game_data()
st.title("Item finder")
need_save_note()
prof = profile()
bank = (prof or {}).get("bank", {})


# ---------------------------------------------------------------------
# Build every source once per save / combat setup (about half a second)
# ---------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def combat_data():
    return cb.CombatData(game_data()[0])


@st.cache_data(ttl=3600, show_spinner=False)
def shop_and_quests():
    provides = query("SELECT sp.purchase_id, p.name, p.buy_limit, sp.item_id, sp.qty "
                     "FROM shop_provides sp JOIN shop_purchase p ON p.purchase_id = sp.purchase_id")
    costs = query("SELECT purchase_id, cost_id, is_currency, qty FROM shop_cost")
    quests = query("SELECT qr.reward_id AS item_id, q.quest_id, q.name, qr.qty FROM quest_reward qr "
                   "JOIN quest q ON q.quest_id = qr.quest_id WHERE qr.is_currency = FALSE")
    return provides.to_dict("records"), costs.to_dict("records"), quests.to_dict("records")


def combat_rows(cd):
    """Enemy and dungeon rows for your gear: the Combat page's chosen setup
    if you've picked one there, otherwise what you're wearing."""
    if not prof:
        return None, None, "Load your save to see kill rates."
    setup = st.session_state.get("combat_setup")
    loadout = setup["loadout"] if setup else {s: v["item"] for s, v in prof.get("equipment", {}).items()
                                              if v.get("item") in cd.items}
    if not loadout.get("Weapon"):
        return None, None, "Equip a weapon (or use the Combat page's optimiser) to see kill rates."
    stance = (setup or {}).get("stance") or cd.weapon_stances(loadout["Weapon"])[0]
    spell = (setup or {}).get("spell")
    if spell is None and cd.weapon_style(loadout["Weapon"]) == "Magic":
        spells = cb.spells_for(cd, loadout["Weapon"], prof)
        spell = spells[0] if spells else None
    mods, xp_mods = cb.profile_mods(gd, prof, rank_overrides())
    enemies = cb.enemy_table(cd, gd, prof, loadout, stance, spell, (), mods, xp_mods, only_open=False)
    dungeons = cb.dungeon_table(cd, gd, prof, loadout, stance, spell, (), mods, xp_mods)
    where = "the gear you picked on the Combat page" if setup else "what you're wearing"
    return enemies, dungeons, f"Enemy and dungeon rates use {where}, no prayers."


def all_sources():
    setup = st.session_state.get("combat_setup")
    key = (id(prof), tuple(sorted(rank_overrides().items())), _STAMP["version"],
           repr(sorted((setup or {}).get("loadout", {}).items())), (setup or {}).get("stance"))
    if st.session_state.get("_src_key") != key:
        cd = combat_data()
        provides, costs, quests = shop_and_quests()
        enemies, dungeons, note = combat_rows(cd)
        st.session_state["_src"] = (so.all_sources(gd, rates(), so.shop_rows(provides, costs, gd, prof), quests,
                                                   enemies, dungeons, cd), note)
        st.session_state["_src_key"] = key
    return st.session_state["_src"]


with st.spinner("Working out every source..."):
    sources, combat_note = all_sources()
all_rates = rates()

# ---------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------
uses_index = {}
for r in all_rates:
    for i, _ in r["inputs"]:
        uses_index.setdefault(i, []).append(r)
choices = sorted(set(sources) | set(uses_index), key=lambda i: item_name(i).lower())
labels = [item_name(i) for i in choices]
default = st.session_state.get("source_item", "BirdNest")
pick = st.selectbox("Search for an item", labels,
                    index=choices.index(default) if default in choices else 0,
                    help="Start typing any part of the name.")
item = choices[labels.index(pick)]
st.session_state["source_item"] = item

# ---- What it is -------------------------------------------------------
info = gd.items.get(item, {})
facts = [f"sells for {gp(info.get('sell_gp', 0))} GP"]
if prof:
    facts.append(f"you have {bank.get(item, 0):,}")
food = (gd.combat.get("Food") or {}).get(item)
if food:
    facts.append(f"food, heals {food['Capabilities']['MelvorBase:Food']['BaseHealing']}")
equip = cb.equipment_of(gd.combat.get("Equipment", {}).get(item) or {})
if equip.get("Type"):
    slot = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cb.strip(equip["Type"]))
    facts.append(f"gear ({slot.lower()} slot)")
if so.openable_contents(gd, item):
    facts.append("can be opened")
st.markdown(f'<img src="{icon(pick)}" width="48"> '
            f'<span style="font-size:1.5rem;font-weight:700;color:#f0c860">{pick}</span> '
            f'<span class="muted">{" · ".join(facts)}</span>', unsafe_allow_html=True)

# =====================================================================
# 1. Every way to get it
# =====================================================================
st.header("1. Every way to get it")
mine = sources.get(item, [])
only_can = st.checkbox("Only ones I can do now", value=prof is not None, disabled=prof is None)
shown = [s for s in mine if s["can_do"] or not only_can]


def rate_text(s):
    """Per hour for the table. Farming plots and the mill wait in real time."""
    return so.real_rate(s)


def note_of(s):
    if s["timer"]:
        hrs = s["cycle_ms"] / 3_600_000
        wait = f"{hrs * 60:.0f} min" if hrs < 1 else f"{hrs:g} hrs"
        unit = "mill batch" if "GrainMillRecipe" in s["key"] else "harvest (per plot)"
        return f"{s['per_cycle']:,.0f} per {unit}, waits {wait} (real time, runs on its own)"
    if s["kind"] == "shop":
        return s["detail"] + (" (limited)" if s.get("limit") else "")
    if s["kind"] == "quest":
        return "One-off quest reward"
    if s["kind"] == "open":
        return f"{s['per_cycle']:.2f} per {s['name']} opened" if s["per_cycle"] < 1 else \
            f"{s['per_cycle']:,.1f} per {s['name']} opened"
    if s["kind"] == "enemy":
        return f"{s['detail']}, {s['per_cycle']:.2f} per kill" if s["per_cycle"] < 1 else \
            f"{s['detail']}, {s['per_cycle']:,.1f} per kill"
    return s["detail"]


if not shown:
    st.info("No sources you can use right now. Untick the box to see the locked ones." if mine
            else "Nothing in the game data gives this item.")
else:
    shown.sort(key=lambda s: (not s["can_do"], -(rate_text(s) or 0)))
    has_danger = any(s.get("danger") for s in shown)
    df = pd.DataFrame([{
        "": icon(*s["icon"]) if s["icon"][1] else icon(s["icon"][0]),
        "Source": s["name"], "Type": so.KIND_LABEL[s["kind"]],
        "Per hour": rate_text(s), "Chance": s["chance"],
        "Danger": s.get("danger") or "",
        "XP/hr": s["xp_hr"], "GP/hr": s["gp_hr"],
        "Details": note_of(s), "Needs": s["needs"],
    } for s in shown])
    if not has_danger:
        df = df.drop(columns=["Danger"])
    if not df["Needs"].any():
        df = df.drop(columns=["Needs"])
    st.dataframe(df, hide_index=True, use_container_width=True, column_config={
        "": st.column_config.ImageColumn(width="small"),
        "Per hour": st.column_config.NumberColumn(format="%.2f", help="How many you'd get per hour at your rates. "
                                                  "Farming and the mill: per hour of real time, per plot."),
        "Chance": st.column_config.NumberColumn(format="percent", help="Chance per action / kill / run / opening."),
        "XP/hr": st.column_config.NumberColumn(format="localized", help="Combat XP for enemies and dungeons."),
        "GP/hr": st.column_config.NumberColumn(format="localized"),
        "Details": st.column_config.TextColumn(width="medium"),
    })
    best = so.best_source(mine, prefer_shop=False)
    if best and best["can_do"] and so.real_rate(best):
        st.success(f"Fastest for you right now: **{best['name']}** ({so.KIND_LABEL[best['kind']].lower()}), "
                   f"about **{so.real_rate(best):,.1f} per hour**.")
    if any(s["kind"] in ("enemy", "dungeon") for s in mine):
        st.caption(combat_note + " 'Too risky' enemies count as not doable.")

# =====================================================================
# 2. Make it from scratch
# =====================================================================
# Only for things that are crafted/cooked/bought with items, not loot
craftable = [s for s in mine if s["inputs"] and s["kind"] in ("skill", "shop")]
if craftable:
    st.header("2. Make it from scratch")
    st.caption("Follows every ingredient down to what you gather, using the fastest source for each "
               "(change any of them below). Your bank is used first at every step.")
    m1, m2, m3 = st.columns([1, 1, 1])
    qty = m1.number_input("How many?", 1, 10_000_000, 100, step=50)
    use_bank = m2.checkbox("Use what's in my bank", value=prof is not None, disabled=prof is None)
    prefer_shop = m3.checkbox("Buy cheap shop items with GP", value=True,
                              help="E.g. a Bucket of Water for 5 GP instead of stealing one. Only shop items "
                                   "that cost just GP, have no buy limit and you can afford.")

    choices_key = "chain_choices"
    chosen = st.session_state.setdefault(choices_key, {})
    chain = so.build_chain(gd, sources, item, qty, bank, chosen, use_bank, prefer_shop)
    steps, tot = chain["steps"], chain["totals"]

    def time_text(sp):
        if sp["grow"]:
            g = sp["grow"]
            each = f"{g['hours_each'] * 60:.0f} min" if g["hours_each"] < 1 else f"{g['hours_each']:g} hrs"
            return f"{g['harvests']} × {each} wait"
        if sp["source"] and sp["source"]["kind"] == "shop":
            return "Instant"
        return f"{sp['hours']:.2f} hrs" if sp["hours"] else "-"

    def how_text(sp):
        s = sp["source"]
        if s is None:
            return sp["note"]
        verb = {"skill": s.get("skill", "Skill"), "enemy": "Kill", "dungeon": "Run", "open": "Open",
                "shop": "Buy"}[s["kind"]]
        count = sp["cycles"]
        unit = {"enemy": "kills", "dungeon": "runs", "open": "opened", "shop": "bought"}.get(s["kind"], "actions")
        if s.get("skill") == "Grain mill":
            unit = "batches"
        elif s.get("skill") == "Farming":
            unit = "harvests"
        return f"{verb}: {s['name']} ({count:,.0f} {unit})" if count >= 1 else f"{verb}: {s['name']}"

    rows = []
    for sp in steps:
        rows.append({
            "Item": ("    " * sp["depth"]) + ("↳ " if sp["depth"] else "") + item_name(sp["item"]),
            "Still needed": round(sp["need"]),
            "From bank": round(sp["have_used"]) if use_bank else None,
            "How": how_text(sp) if sp["need"] > 1e-9 else sp["note"],
            "Time": time_text(sp) if sp["need"] > 1e-9 else "",
            "XP": ", ".join(f"{x:,.0f} {k}" for k, x in sp["xp"].items() if x >= 1),
        })
    tree = pd.DataFrame(rows)
    if not use_bank:
        tree = tree.drop(columns=["From bank"])
    st.dataframe(tree, hide_index=True, use_container_width=True, column_config={
        "Item": st.column_config.TextColumn(width="medium"),
        "Still needed": st.column_config.NumberColumn(format="localized"),
        "From bank": st.column_config.NumberColumn(format="localized"),
        "How": st.column_config.TextColumn(width="large"),
    })

    # ---- Totals -------------------------------------------------------
    waits = [g["harvests"] * g["hours_each"] for g in tot["harvests"].values()]
    t1, t2, t3, t4 = st.columns(4)
    t1.metric("Active time", f"{tot['hours']:.1f} hrs")
    t2.metric("Waiting", f"{max(waits):.1f} hrs" if waits else "None",
              help="Farming plots and the grain mill run on their own while you do the rest. "
                   "This is the longest one, with one plot each.")
    t3.metric("GP spent", gp(max(0, -tot["coins"])) if tot["coins"] < 0 else "0",
              help="Shop purchases. Coins you pick up along the way (e.g. thieving) are taken off.")
    t4.metric("Value made", gp(tot["made_value"]),
              help=f"The {tot['made']:,.0f} you'd make x the sell price of {pick}.")
    if tot["xp"]:
        st.markdown("**XP along the way:** " + ", ".join(f"{x:,.0f} {k}" for k, x in
                                                         sorted(tot["xp"].items(), key=lambda kv: -kv[1])))
    # Is crafting it worth more than selling the raw stuff?
    if tot["hours"] > 0:
        gain = tot["made_value"] - tot["raw_value"] + min(0, tot["coins"])
        st.markdown(f"**Money check:** everything this uses up (what you gather plus what comes out of "
                    f"your bank) would sell for **{gp(tot['raw_value'])} GP** as it is. Making {pick} instead is worth "
                    f"**{gp(gain)} GP more**, about **{gp(gain / tot['hours'])} GP per active hour** "
                    f"on top of selling them raw." if gain > 0 else
                    f"**Money check:** you'd get more selling the gathered items "
                    f"and the bank ingredients as they are ({gp(tot['raw_value'])} GP) than selling the {pick} "
                    f"({gp(tot['made_value'])} GP). "
                    "Only make it if you want to use it.")
    for sp in steps:
        if sp["note"] and sp["note"] not in ("In your bank",) and sp["need"] > 1e-9:
            st.warning(f"{item_name(sp['item'])}: {sp['note']}")

    # ---- Change the route -----------------------------------------------
    pickable = []
    seen = set()
    for sp in steps:
        opts = [s for s in sp.get("options", []) if s["kind"] in so.REPEATABLE]
        if sp["source"] and len(opts) > 1 and sp["item"] not in seen:
            seen.add(sp["item"])
            pickable.append((sp, opts))
    if pickable:
        with st.expander(f"Change the route ({len(pickable)} items have other sources)"):
            for sp, opts in pickable:
                keys = [s["key"] for s in opts]
                labels_ = {s["key"]: f"{s.get('skill') or so.KIND_LABEL[s['kind']]}: {s['name']} ("
                                     + (f"{so.real_rate(s):,.1f}/hr" if so.real_rate(s) else so.KIND_LABEL[s["kind"]].lower())
                                     + ("" if s["can_do"] else ", locked") + ")" for s in opts}
                cur = sp["source"]["key"]
                new = st.selectbox(item_name(sp["item"]), keys, index=keys.index(cur),
                                   format_func=labels_.get, key=f"route_{item}_{sp['item']}")
                if new != cur:
                    chosen[sp["item"]] = new
                    st.rerun()
            if chosen and st.button("Back to the fastest route"):
                st.session_state[choices_key] = {}
                for k in [k for k in st.session_state if str(k).startswith("route_")]:
                    del st.session_state[k]
                st.rerun()

# =====================================================================
# 3. Used in
# =====================================================================
st.header("3. Used in" if craftable else "2. Used in")
uses = []
for r in uses_index.get(item, []):
    per_hr = 3_600_000 / r["cycle_ms"]
    q = sum(qq for i, qq in r["inputs"] if i == item)
    uses.append({"": icon(r["name"], r["skill"]), "Skill": r["skill"], "Action": r["name"],
                 "Level": r["level_req"], "Uses per hour": q * per_hr, "XP/hr": r["xp_hr"],
                 "GP/hr": r["gp_hr"], "Can do": "✓" if r["can_do"] else ""})
if uses:
    st.dataframe(pd.DataFrame(uses).sort_values(["Can do", "XP/hr"], ascending=[False, False]),
                 hide_index=True, use_container_width=True, column_config={
                     "": st.column_config.ImageColumn(width="small"),
                     "Uses per hour": st.column_config.NumberColumn(format="%.1f"),
                     "XP/hr": st.column_config.NumberColumn(format="localized"),
                     "GP/hr": st.column_config.NumberColumn(format="localized",
                                                            help="Selling what it makes, minus the ingredients."),
                 })
else:
    st.caption("Not used by any skill recipe.")

sidebar_status()
