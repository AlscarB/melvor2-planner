"""
effects_ui.py - the Effects view on the Database page: pick an effect
("Rune Preservation Chance", "Auto Eat Threshold", "XP Gained"...) and see
every source of it, biggest first, with whether you already have it.

The list itself is built by planner/effects.py.
"""
import pandas as pd
import streamlit as st

from common import game_data, combat_data, profile, query
from planner import effects as ef
from planner.bonus_engine import active_bonuses

# Shown before anything is picked: common things people look for
EXAMPLES = ["XP Gained", "Preservation Chance", "Doubling Chance", "Rune Preservation Chance",
            "Auto Eat Threshold", "Max Hit", "Ammo Preservation Chance", "Product Quantity"]

# Where a click on each kind of source goes (pages are in app/views/)
PAGE_FOR = {"shop": "views/18_Shop_upgrades.py", "astro": "views/5_Astrology.py",
            "guild": "views/19_Progress.py", "pet": "views/16_Pets.py", "prayer": "views/13_Prayer.py"}


@st.cache_data(ttl=3600, show_spinner="Gathering every effect in the game...")
def _index(version):
    """Every effect row for this game version (no save needed, so shared by everyone)."""
    gd, _ = game_data()
    shop = query("SELECT purchase_id, name FROM shop_purchase")
    names = dict(zip(shop["purchase_id"], shop["name"]))
    return ef.build_index(gd, combat_data(), names)


def _rows_for_you():
    """The index with 'have' filled in from your save (worked out per visitor,
    not cached across visitors, since it's your save)."""
    gd, _ = game_data()
    rows = [dict(r) for r in _index(gd.version)]
    prof = profile()
    if prof:
        active = {b["bonus_id"] for b, _, _ in active_bonuses(gd, prof)}
        owned = set((prof.get("bank") or {}).keys())
        owned |= {s["item"] for slots in (prof.get("toolbelt") or {}).values() for s in slots.values() if s["item"]}
        owned |= {s["item"] for s in (prof.get("equipment") or {}).values() if s["item"]}
        ef.mark_have(rows, active, owned)
    return rows


def render(open_item):
    """open_item(item_id): the Database page's own 'open this item' (switches to Items)."""
    st.caption("Every source of an effect: items, toolbelt, gear stats, shop upgrades, Astrology nodes, "
               "Mastery Guild ranks, pets, prayers, set bonuses and food. Biggest first.")
    rows = _rows_for_you()
    effects = ef.effect_list(rows)
    counts = dict(effects)
    names = [e for e, _ in effects]

    # An example button (or ?effect= in the link) sets the pick for the next run
    if "_effect_next" in st.session_state:
        st.session_state["db_effect"] = st.session_state.pop("_effect_next")
    if st.session_state.get("db_effect") not in counts:
        st.session_state["db_effect"] = None

    c1, c2 = st.columns([3, 2])
    pick = c1.selectbox("Effect", names, key="db_effect", index=None,
                        placeholder="Type an effect: rune preservation, auto eat, XP gained...",
                        format_func=lambda e: f"{e}  ({counts[e]:,} sources)",
                        help="Type part of a name to filter. Percent and flat versions are grouped together.")
    if not pick:
        st.markdown("**Popular searches:**")
        cols = st.columns(4)
        for i, e in enumerate(x for x in EXAMPLES if x in counts):
            if cols[i % 4].button(e, key=f"fx_{e}", width="stretch"):
                st.session_state["_effect_next"] = e
                st.rerun()
        return

    # Effects with a "How it works" picture (app/visualisers.py)
    if pick in ("Junk Reroll Chance", "Fish Chance"):
        with st.expander("🎣 How it works", expanded=True):
            from visualisers import priority_angler
            priority_angler(key="pa_fx")

    found = ef.find(rows, pick)
    skills = sorted({r["skill"] for r in found if r["skill"]})
    skill = c2.selectbox("Skill", ["Any"] + skills, key=f"fx_skill_{pick}",
                         help="Some effects only work in one skill (or only in combat).")
    types = sorted({r["source_type"] for r in found}, key=lambda t: list(ef.SOURCE_LABELS).index(t))
    f1, f2 = st.columns([4, 1])
    chosen = f1.pills("Sources", types, selection_mode="multi", key=f"fx_types_{pick}",
                      format_func=lambda t: ef.SOURCE_LABELS.get(t, t), label_visibility="collapsed")
    missing = f2.toggle("Only ones I don't have", key="fx_missing", disabled=profile() is None,
                        help="Hides what's already working for you (and items you own).")
    shown = ef.find(rows, pick, None if skill == "Any" else skill, set(chosen or []), missing)
    if not shown:
        st.info("Nothing matches those filters.")
        return

    table = pd.DataFrame([{
        "Source": ef.SOURCE_LABELS.get(r["source_type"], r["source_type"]),
        "Name": r["source_name"],
        "Amount": r["value_text"],
        "Skill": r["skill"] or "",
        "Only when": r["condition"],
        **({"You": {"Active": "✓ active", "In bank": "in bank"}.get(r["have"], "")} if profile() else {}),
    } for r in shown])
    ev = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      key=f"fx_table_{pick}", column_config={
                          "Name": st.column_config.TextColumn(width="medium"),
                          "Only when": st.column_config.TextColumn(width="medium"),
                          "You": st.column_config.TextColumn(
                              help="Active: it's working for you right now. In bank: you own it but "
                                   "it isn't equipped.")})
    st.caption(f"{len(shown):,} sources. Click a row to open it. Amounts are as the game lists them: "
               "a % is added on top of your other bonuses of the same kind.")

    sel = list(ev.selection.rows) if ev and ev.selection else []
    memo = f"_fx_sel_{pick}"
    if sel and st.session_state.get(memo) != sel:          # only react to a NEW click
        st.session_state[memo] = sel
        link = shown[sel[0]]["link"]
        if link and link[0] == "item":
            open_item(link[1])
        elif link and link[0] in PAGE_FOR:
            st.switch_page(PAGE_FOR[link[0]])
    elif not sel:
        st.session_state[memo] = sel
