"""
Combat - three tools that share one setup (style, gear, stance, spell, prayers):

  1. Gear optimiser  the best gear you own for melee / ranged / magic
  2. Best enemies    every enemy you can reach: kill speed, XP/hr, GP/hr, danger
  3. Prayers         which prayers are worth their points with this setup

All maths is in planner/combat.py (copied from the game's code).
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, game_data, profile, rank_overrides, icon, item_name, gp, need_save_note
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import combat as cb

setup_page("Combat", "⚔️")
gd, _ = game_data()
st.title("Combat")
need_save_note()
st.caption("Uses the game's own combat formulas (accuracy vs evasion, max hit, protection vs power, the "
           "combat triangle, elements and darkness). Enemies' special attacks and effects like poison "
           "aren't included yet, so treat danger as a lower bound for enemies marked with a ⚠.")


@st.cache_resource(show_spinner=False)
def combat_data():
    return cb.CombatData(game_data()[0])


cd = combat_data()
prof = profile()


def my_mods():
    """Your non-gear combat bonuses, worked out once per save."""
    key = (id(prof), tuple(sorted(rank_overrides().items())))
    if st.session_state.get("_cmods_key") != key:
        st.session_state["_cmods"] = cb.profile_mods(gd, prof, rank_overrides())
        st.session_state["_cmods_key"] = key
    return st.session_state["_cmods"]


mods, xp_mods = my_mods()
levels = cb.player_levels(prof)
current = {s: v["item"] for s, v in (prof or {}).get("equipment", {}).items() if v.get("item") in cd.items}


def name_of(item_id):
    return item_name(item_id) if item_id else "-"


def stance_name(s):
    return cb.display(cd.stances[s])


def describe(loadout, stance, spell, prayers=()):
    """Headline numbers for a setup (no particular enemy)."""
    pl, _ = cb.build_player(cd, levels, loadout, stance, spell, prayers, mods)
    return {"Accuracy": cb.accuracy(cd, pl, stance), "Max hit": cb.max_hit(cd, pl),
            "Attack speed": f"{pl.interval / 1000:.2f}s", "Max HP": pl.max_hp,
            "Protection": pl.protection, "Light": int(cb.total(pl.mods, "FlatLight", cb.Situation()))}


tab_gear, tab_enemies, tab_prayers = st.tabs(["1. Gear optimiser", "2. Best enemies", "3. Prayers"])

# =====================================================================
# 1. Gear optimiser
# =====================================================================
with tab_gear:
    if not prof:
        st.info("Load your save on the Home page: the optimiser picks from the gear in your bank.")
    else:
        c1, c2, c3 = st.columns(3)
        style = c1.radio("Style", ["Melee", "Ranged", "Magic"], horizontal=True)
        goal = c2.radio("Goal", ["Most XP (fastest kills)", "Least damage taken"], horizontal=True)
        # Targets: your best few enemies with your current gear, or one you pick
        open_rows = cb.enemy_table(cd, gd, prof, current, cd.weapon_stances(current["Weapon"])[0], None, (),
                                   mods, xp_mods) if current.get("Weapon") else []
        open_rows = [r for r in open_rows if r["danger"] != "Too risky"]
        open_rows.sort(key=lambda r: -r["combat_xp_hr"])
        auto = [r["enemy"] for r in open_rows[:5]]
        names = {e: cb.display(cd.enemies[e]) for e in cd.enemy_areas}
        target_pick = c3.selectbox("Optimise against",
                                   ["My top 5 enemies (auto)"] + sorted(names.values()),
                                   help="Auto = your 5 best XP enemies right now that aren't too risky.")
        targets = auto if target_pick.startswith("My top") else [e for e, n in names.items() if n == target_pick]
        if target_pick.startswith("My top") and auto:
            st.caption("Optimising against: " + ", ".join(cb.display(cd.enemies[e]) for e in auto))

        if st.button("Find my best gear", type="primary", disabled=not targets):
            bar = st.progress(0.0, text="Trying weapons...")
            best = cb.optimise(cd, prof, style, targets, goal="xp" if goal.startswith("Most") else "tank",
                               extra_mods=mods, xp_mods=xp_mods,
                               progress=lambda f, w: bar.progress(min(1.0, f), text=f"Trying {w}..."))
            bar.empty()
            st.session_state["combat_best"] = best and {**best, "style": style, "targets": targets}
            if not best:
                st.warning(f"You don't own a {style.lower()} weapon you can use"
                           + (" (with ammo)" if style == "Ranged" else "") + ".")

        best = st.session_state.get("combat_best")
        if best and best["style"] == style:
            lo = best["loadout"]
            rows = [{"Slot": s.replace("RingSlot", "Ring "), "": icon(name_of(lo.get(s)) if lo.get(s) else "-"),
                     "Best": name_of(lo.get(s)) if lo.get(s) else "-",
                     "Now": name_of(current.get(s)) if current.get(s) else "-",
                     "Change": "✓ swap" if lo.get(s) != current.get(s) else ""}
                    for s in cb.open_slots(cd, prof) if lo.get(s) or current.get(s)]
            left, right = st.columns([3, 2])
            with left:
                st.subheader("Best gear")
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                             column_config={"": st.column_config.ImageColumn(width="small")})
                extra = f"Stance: **{stance_name(best['stance'])}**"
                if best["spell"]:
                    extra += f" · Spell: **{cb.display(cd.spells[best['spell']])}**"
                st.markdown(extra)
            with right:
                st.subheader("Compared with now")
                new = describe(lo, best["stance"], best["spell"])
                now = describe(current, cd.weapon_stances(current["Weapon"])[0], None) if current.get("Weapon") else {}
                st.dataframe(pd.DataFrame([{"Stat": k, "Best": str(v), "Now": str(now.get(k, "-"))} for k, v in new.items()]),
                             hide_index=True, use_container_width=True)
                s_new, t_new, _ = cb.evaluate(cd, levels, lo, best["stance"], best["spell"], (), mods, xp_mods, best["targets"])
                st.metric("Combat XP/hr vs targets", f"{s_new:,.0f}")
                st.metric("Damage taken/hr", f"{t_new:,.0f}")
            if st.button("Use this gear on the other tabs"):
                st.session_state["combat_setup"] = {"loadout": lo, "stance": best["stance"], "spell": best["spell"]}
                st.success("Done. The Best enemies and Prayers tabs now use this gear.")

# ---------------------------------------------------------------------
# Shared setup for tabs 2 and 3
# ---------------------------------------------------------------------
setup = st.session_state.get("combat_setup") or ({"loadout": current, "stance": None, "spell": None} if current else None)


def setup_controls(where):
    """Stance / spell / prayer pickers for the current setup."""
    if not setup or not setup["loadout"].get("Weapon"):
        return None
    lo = setup["loadout"]
    weapon = lo["Weapon"]
    stances = cd.weapon_stances(weapon)
    # Keys include the setup, so loading a new optimised setup resets these pickers
    tag = f"{where}_{abs(hash((tuple(sorted(lo.items())), setup['stance'], setup['spell']))) % 10**8}"
    c1, c2, c3 = st.columns(3)
    gear_label = "Optimised gear" if st.session_state.get("combat_setup") else "What you're wearing"
    c1.markdown(f"**Gear:** {gear_label}  \n{name_of(weapon)}")
    stance = c1.selectbox("Stance", stances, format_func=stance_name, key=f"stance_{tag}",
                          index=stances.index(setup["stance"]) if setup["stance"] in stances else 0)
    spell = None
    if cd.weapon_style(weapon) == "Magic":
        spells = cb.spells_for(cd, weapon, prof)
        if spells:
            spell = c2.selectbox("Spell", spells, format_func=lambda s: cb.display(cd.spells[s]), key=f"spell_{tag}",
                                 index=spells.index(setup["spell"]) if setup["spell"] in spells else 0)
    ok, slots = cb.prayer_options(cd, prof)
    prayers = c3.multiselect("Prayers on", ok, format_func=lambda p: cb.display(cd.prayers[p]), key=f"pray_{tag}",
                             max_selections=sum(slots.values()) or 1)
    if st.session_state.get("combat_setup") and c1.button("Back to what I'm wearing", key=f"reset_{where}"):
        st.session_state.pop("combat_setup")
        st.rerun()
    return lo, stance, spell, tuple(prayers)


# =====================================================================
# 2. Best enemies
# =====================================================================
with tab_enemies:
    chosen = setup_controls("enemies")
    if not chosen:
        st.info("Load your save (with a weapon equipped), or run the gear optimiser first.")
    else:
        lo, stance, spell, prayers = chosen
        f1, f2, f3 = st.columns(3)
        rank = f1.radio("Rank by", ["Combat XP/hr", "GP/hr"], horizontal=True)
        hide_risky = f2.toggle("Hide 'Too risky'", value=True)
        only_open = f3.toggle("Only areas I can enter", value=prof is not None, disabled=prof is None)
        rows = cb.enemy_table(cd, gd, prof, lo, stance, spell, prayers, mods, xp_mods, only_open)
        if hide_risky:
            rows = [r for r in rows if r["danger"] != "Too risky"]
        rows.sort(key=lambda r: -(r["combat_xp_hr"] if rank.startswith("Combat") else r["gp_hr"]))
        if not rows:
            st.warning("Nothing matches those filters.")
        else:
            table = pd.DataFrame([{
                "Enemy": r["name"] + (" ⚠" if r["specials"] else ""), "Area": r["area"], "HP": r["hp"],
                "Hit %": round(r["hit_chance"] * 100), "Kills/hr": round(r["kills_hr"]),
                "Combat XP/hr": round(r["combat_xp_hr"]), "HP XP/hr": round(r["xp_hr"].get("Hitpoints", 0)),
                "GP/hr": round(r["gp_hr"]), "Danger": r["danger"],
                "Its max hit": f"{r['enemy_max_hit']} / {r['player_max_hp']}",
                "Taken/hr": round(r["taken_hr"]),
            } for r in rows])
            st.dataframe(table, hide_index=True, use_container_width=True, height=min(700, 40 + 35 * len(rows)),
                         column_config={
                             "Hit %": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100, width="small"),
                             "Enemy": st.column_config.TextColumn(width="medium"),
                             "Kills/hr": st.column_config.NumberColumn(format="%d"),
                             "Combat XP/hr": st.column_config.NumberColumn(format="localized"),
                             "HP XP/hr": st.column_config.NumberColumn(format="localized"),
                             "GP/hr": st.column_config.NumberColumn(format="localized",
                                                                    help="Coins + every drop at bank sell price, on average."),
                             "Its max hit": st.column_config.TextColumn(help="Its biggest hit on you / your max HP"),
                             "Taken/hr": st.column_config.NumberColumn(format="localized",
                                                                       help="Damage you take per hour: HP you'd need "
                                                                            "to heal back with food."),
                             "Danger": st.column_config.TextColumn(
                                 help="Safe: max hit under 30% of your HP and under 2x your HP an hour. "
                                      "Needs food: under 60% and under 30x. Too risky: worse.")})
            st.caption("⚠ = has special attacks (not counted yet). XP/hr counts every combat skill your stance "
                       "trains; Hitpoints XP is shown on its own. Includes the 3 s wait between enemies.")
            # Drops for one enemy
            pick = st.selectbox("Drops for", [r["name"] for r in rows])
            r = next(x for x in rows if x["name"] == pick)
            loot = [{"": icon(item_name(i)), "Item": item_name(i), "Per kill": q, "Per hour": q * r["kills_hr"],
                     "GP/hr": round(q * r["kills_hr"] * (gd.items.get(i) or {}).get("sell_gp", 0))}
                    for i, q in sorted(r["loot"].items(), key=lambda kv: -kv[1])]
            loot.insert(0, {"": icon("GP"), "Item": "Coins", "Per kill": r["coins_per_kill"],
                            "Per hour": r["coins_per_kill"] * r["kills_hr"], "GP/hr": round(r["coins_per_kill"] * r["kills_hr"])})
            st.dataframe(pd.DataFrame(loot), hide_index=True, use_container_width=True,
                         column_config={"": st.column_config.ImageColumn(width="small"),
                                        "Per kill": st.column_config.NumberColumn(format="%.3f"),
                                        "Per hour": st.column_config.NumberColumn(format="%.1f"),
                                        "GP/hr": st.column_config.NumberColumn(format="localized")})
            if r["specials"]:
                st.warning(f"{r['name']} also has special attacks: {', '.join(r['specials'])}. "
                           "They aren't in the danger numbers yet.")

# =====================================================================
# 3. Prayers
# =====================================================================
with tab_prayers:
    chosen = setup_controls("prayers")
    if not chosen:
        st.info("Load your save (with a weapon equipped), or run the gear optimiser first.")
    else:
        lo, stance, spell, _ = chosen
        options = sorted({cb.display(cd.enemies[e]): e for e in cd.enemy_areas}.items())
        default = next((i for i, (n, _) in enumerate(options) if n == "Hobgolbin"), 0)
        pick = st.selectbox("Against", [n for n, _ in options], index=default, key="pray_enemy")
        enemy = dict(options)[pick]
        rows, best = cb.rank_prayers(cd, prof, lo, stance, spell, [enemy], mods, xp_mods)
        if best["prayers"]:
            gain = best["xp_hr"] - best["base_xp_hr"]
            st.success("**Best combination:** " + " + ".join(cb.display(cd.prayers[p]) for p in best["prayers"])
                       + f" (+{gain:,.0f} combat XP/hr, {gain / best['base_xp_hr']:.1%})")
        st.caption(f"You have {sum(best['slots'].values())} prayer slot(s). Prayers cost points on every attack you "
                   "make, so faster weapons burn them quicker. Points come from burying bones.")
        if rows:
            table = pd.DataFrame([{
                "Prayer": r["name"], "XP/hr gained": round(r["xp_gain"]), "Damage taken/hr cut": round(r["taken_cut"]),
                "Points/hr": round(r["points_hr"]), "XP per point": r["xp_per_point"],
                "Unique slot": r["slot"] == "UniqueCombatPrayer"} for r in rows])
            st.dataframe(table, hide_index=True, use_container_width=True,
                         column_config={"XP/hr gained": st.column_config.NumberColumn(format="%.0f"),
                                        "Damage taken/hr cut": st.column_config.NumberColumn(format="%.0f"),
                                        "Points/hr": st.column_config.NumberColumn(format="%.0f"),
                                        "XP per point": st.column_config.NumberColumn(format="%.2f"),
                                        "Unique slot": st.column_config.CheckboxColumn()})
            st.caption("Prayers that only add defence show 0 XP but cut the damage you take. "
                       f"You have {(prof or {}).get('wallet', {}).get('PrayerPoints', 0):,} prayer points.")

sidebar_status()
