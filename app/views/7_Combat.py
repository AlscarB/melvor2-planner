"""
Combat - three tools that share one setup (style, gear, stance, spell, prayers):

  1. Gear optimiser  the best gear you own for melee / ranged / magic
  2. Best enemies    every enemy you can reach: kill speed, XP/hr, GP/hr, danger
  3. Prayers         which prayers are worth their points with this setup

All maths is in planner/combat.py (copied from the game's code).
"""
import pandas as pd
import streamlit as st

from common import page_title, guide_link, item_sources, unlock_link
from common import (setup_page, sidebar_status, game_data, profile, rank_overrides, icon, item_name, gp,
                    need_save_note, COMBAT_STYLE)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import combat as cb
from planner import drop_time as dt
from planner import database as dbx, combat_guild as cg, slayer_plan as sp
from planner.progress import task_text

setup_page("Combat", "⚔️")
gd, _ = game_data()
page_title("Combat", art="Icons/Combat")
# The combat skill picked in the skill list (or Attack), for the unlocks link
unlock_link(st.session_state.get("combat_train") or "Defence", key="ul_link_combat")
need_save_note()
st.caption("Uses the game's own combat formulas (accuracy vs evasion, max hit, protection vs power, the "
           "combat triangle, elements and darkness), including enemies' special attacks, damage over time, "
           "stuns, and effects that last a few turns or build up (debuffs on you, its own buffs), as "
           "averages over a fight. Anything still not counted is marked †.")

# "How it works" pictures for combat (app/visualisers.py)
import visualisers as viz  # noqa: E402
with st.expander("🔍 How it works: hit chance, damage, Auto Eat, ammo and runes"):
    viz.show(viz.for_skill("Combat"), key="hiw_Combat", skill="Combat")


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
    """e.g. 'Block (Defence)' so you can see which skill a stance levels."""
    return f"{cb.display(cd.stances[s])} ({', '.join(cb.stance_trains(cd, s))})"


def describe(loadout, stance, spell, prayers=()):
    """Headline numbers for a setup (no particular enemy)."""
    pl, _ = cb.build_player(cd, levels, loadout, stance, spell, prayers, mods)
    # Max hit here is BEFORE the enemy's resistance; the game's combat screen
    # shows it after (e.g. 75 x (1 - 3%) = 73 against a Hobgolbin)
    return {"Accuracy": cb.accuracy(cd, pl, stance), "Max hit (before resistance)": cb.max_hit(cd, pl),
            "Attack speed": f"{pl.interval / 1000:.2f}s", "Max HP": pl.max_hp,
            "Protection": pl.protection, "Light": int(cb.total(pl.mods, "FlatLight", cb.Situation()))}


def hrs_text(h):
    """1.5 -> '1h 30m', 0.2 -> '12m', None -> '-'."""
    if h is None:
        return "-"
    if h >= 48:
        return f"{h / 24:.0f} days"
    m = int(round(h * 60))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def uses_text(sup):
    """'775 Stone Arrows' / '1,715 Air Rune + 857 Chaos Rune' per hour."""
    return " + ".join(f"{r['per_hr']:,.0f} {item_name(r['item']) if r['item'] else 'ammo (none equipped)'}"
                      for r in sup) or "-"


def net_gp(r, food):
    """Loot GP/hr minus ammo/runes and food at sell price."""
    food_gp = (r["taken_hr"] / food["heal"]) * (gd.items.get(food["food"]) or {}).get("sell_gp", 0) if food else 0
    return r["gp_hr"] - r.get("supply_gp_hr", 0) - food_gp


def supplies_block(sup, key):
    """Table of what a setup uses up, with a button to see how to get more
    of whatever runs out first."""
    if not sup:
        return
    st.dataframe(pd.DataFrame([{
        "Uses": item_name(x["item"]) if x["item"] else "No ammo equipped",
        "Per attack": x["per_attack"], "Saved": f"{x['save']:.0%}",
        "Per hour": round(x["per_hr"]), "You have": x["have"], "Lasts": hrs_text(x["lasts_hr"]),
        "GP/hr (sell value)": round(x["gp_hr"])} for x in sup]), hide_index=True, width="stretch",
        column_config={c: st.column_config.NumberColumn(format="localized")
                       for c in ("Per hour", "You have", "GP/hr (sell value)")})
    first = min((x for x in sup if x["item"]), key=lambda x: x["lasts_hr"] if x["lasts_hr"] is not None else 1e9,
                default=None)
    if first and st.button(f"How to get more {item_name(first['item'])}", key=f"more_{key}"):
        st.session_state["source_item"] = first["item"]
        st.switch_page("views/3_Item_finder.py")


tab_gear, tab_enemies, tab_prayers, tab_slayer, tab_dungeons = st.tabs(
    ["1. Gear optimiser", "2. Best enemies", "3. Prayers", "4. Slayer", "5. Dungeons"],
    # the search box sets this so an enemy search opens on Best enemies (only affects the first tab shown)
    default=st.session_state.get("combat_tab_default"))

# =====================================================================
# 1. Gear optimiser
# =====================================================================
with tab_gear:
    guide_link("ammo_runes", "How ammo and runes work", key="gl_ammo")
    if not prof:
        st.info("Load your save on the Home page: the optimiser picks from the gear in your bank.")
    else:
        c1, c2, c3, c4 = st.columns([3, 3, 3, 4])
        # Clicking Attack / Ranged / Magic... in the skill list picks the style and skill to train
        want = st.session_state.get("combat_train")
        styles = ["Melee", "Ranged", "Magic"]
        style = c1.radio("Style", styles, horizontal=True,
                         index=styles.index(COMBAT_STYLE[want]) if want in COMBAT_STYLE else 0)
        # Which skill to level: only the ones this style's stances can train
        trainable = {"Melee": ["Attack", "Strength", "Defence"], "Ranged": ["Ranged", "Strength", "Defence"],
                     "Magic": ["Magic", "Defence"]}[style]
        train_opts = ["Any (most combat XP)"] + trainable
        train_pick = c2.selectbox("Train", train_opts, index=train_opts.index(want) if want in trainable else 0,
                                  help="Only counts XP for this skill, and only uses stances that train it "
                                       "(e.g. Defence -> Block for melee).")
        train = None if train_pick.startswith("Any") else train_pick
        goal_ids = list(cb.GOALS)
        goal = c3.selectbox("Goal", goal_ids, format_func=lambda g: cb.GOALS[g], key="opt_goal",
                            help="Balanced: most XP over your session. You stop when your ammo, runes or food run "
                                 "out, so a slightly slower setup that lasts can beat a fast one that runs dry. "
                                 "Most XP per hour: pure speed, ignores running out. Most profit: loot minus ammo, "
                                 "runes and food over the session. Best AFK: most XP from one offline run (up to "
                                 "24h). Least damage taken: safest.")
        session = 8.0
        if goal in ("balanced", "profit"):
            session = c3.slider("Session length (hours)", 1, 24, 8, key="opt_session",
                                help="How long you'll leave it running.")
        # Targets: your best few enemies with your current gear, or one you pick
        open_rows = cb.enemy_table(cd, gd, prof, current, cb.saved_stance(cd, prof, current["Weapon"]), None,
                                   cb.saved_prayers(cd, prof), mods, xp_mods) if current.get("Weapon") else []
        open_rows = [r for r in open_rows if r["danger"] != "Too risky"]
        open_rows.sort(key=lambda r: -r["combat_xp_hr"])
        auto = [r["enemy"] for r in open_rows[:5]]
        names = {e: cb.display(cd.enemies[e]) for e in cd.enemy_areas}
        target_pick = c4.selectbox("Optimise against",
                                   ["My top 5 enemies (auto)"] + sorted(names.values()),
                                   help="Auto = your 5 best XP enemies right now that aren't too risky.")
        targets = auto if target_pick.startswith("My top") else [e for e, n in names.items() if n == target_pick]
        if target_pick.startswith("My top") and auto:
            st.caption("Optimising against: " + ", ".join(cb.display(cd.enemies[e]) for e in auto))

        pool = st.segmented_control(
            "Pick from", list(cb.POOLS), format_func=lambda k: cb.POOLS[k], default="owned", key="opt_pool",
            help="Gear I own: your bank and what you're wearing. Any gear I can wear now: best-in-slot for your "
                 "levels, owned or not. Best in the game: best-in-slot at any level, for something to aim for."
        ) or "owned"
        if pool != "owned" and goal in ("balanced", "profit", "afk"):
            st.caption("For gear you don't own yet, how long ammo and food would last can't be known, so this "
                       "uses **Most XP per hour**.")

        if st.button("Find my best gear", type="primary", disabled=not targets):
            bar = st.progress(0.0, text="Trying weapons...")
            # gear that can be got: anything with a source, or a bank upgrade of something
            srcs_now = item_sources()[0]
            obtainable = {i for i, v in srcs_now.items() if v} | set(gd.combat.get("ItemUpgrade") or {})
            best = cb.optimise(cd, prof, style, targets, goal=goal, session_hrs=float(session),
                               prayers=cb.saved_prayers(cd, prof),
                               extra_mods=mods, xp_mods=xp_mods, train=train, pool=pool, obtainable=obtainable,
                               progress=lambda f, w: bar.progress(min(1.0, f), text=f"Trying {w}..."))
            bar.empty()
            st.session_state["combat_best"] = best and {**best, "style": style, "targets": targets, "train": train,
                                                         "session": float(session)}
            if not best:
                st.warning(f"You don't own a {style.lower()} weapon you can use"
                           + (" (with ammo)" if style == "Ranged" else "")
                           + (f" that can train {train}" if train else "") + ".")

        best = st.session_state.get("combat_best")
        if best and best["style"] == style:
            lo = best["loadout"]
            not_owned = set(best.get("not_owned") or [])
            srcs_all = item_sources()[0]

            def get_it(i):
                """Where to get gear you don't own: a bank upgrade, else its quickest source
                you can use (any source if none is open to you yet)."""
                from planner.sources import best_source
                up = (gd.combat.get("ItemUpgrade") or {}).get(i)
                if up and up.get("Items"):
                    base = name_of(up["Items"][0][0])
                    return f"Bank upgrade of {base} (+ {len(up['Items']) - 1} materials)"
                top = best_source(srcs_all.get(i, []), prefer_shop=True)
                if not top:
                    return "No known source"
                where = {"skill": top.get("skill") or "Skill", "enemy": "Dropped by", "shop": "Shop",
                         "open": "Found in", "quest": "Quest", "dungeon": "Dungeon"}.get(top["kind"], top["kind"])
                return f"{where}: {top['name']}" + ("" if top.get("can_do") else " (locked for you)")

            slots_shown = [s for s in cb.open_slots(cd, prof) if lo.get(s) or current.get(s)]
            rows = [{"Slot": s.replace("RingSlot", "Ring "), "": icon(name_of(lo.get(s)) if lo.get(s) else "-"),
                     "Best": (name_of(lo.get(s)) + (" 🛒" if lo.get(s) in not_owned else "")) if lo.get(s) else "-",
                     "Now": name_of(current.get(s)) if current.get(s) else "-",
                     "Change": "✓ swap" if lo.get(s) != current.get(s) else "",
                     **({"Get it from": get_it(lo[s]) if lo.get(s) in not_owned else ""}
                        if not_owned else {})}
                    for s in slots_shown]
            left, right = st.columns([3, 2])
            with left:
                st.subheader("Best gear" if best.get("pool", "owned") == "owned" else
                             f"Best in slot: {cb.POOLS[best['pool']]}")
                ev_bis = st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                                      on_select="rerun", selection_mode="single-row", key="bis_table",
                                      column_config={"": st.column_config.ImageColumn(width="small")})
                if not_owned:
                    st.caption("🛒 = you don't own it yet. Click a row to open that item in the Database "
                               "(who drops it, how to make it).")
                    sel = ev_bis.selection.rows if ev_bis and ev_bis.selection else []
                    if sel and lo.get(slots_shown[sel[0]]) and st.session_state.get("_bis_sel") != sel:
                        st.session_state["_bis_sel"] = sel
                        st.session_state.update(db_item=lo[slots_shown[sel[0]]], _db_kind_next="Items",
                                                _db_qp=("i", lo[slots_shown[sel[0]]]))
                        st.switch_page("views/21_Database.py")
                extra = f"Stance: **{stance_name(best['stance'])}**"
                if best["spell"]:
                    extra += f" · Spell: **{cb.display(cd.spells[best['spell']])}**"
                st.markdown(extra)
            with right:
                st.subheader("Compared with now")
                new = describe(lo, best["stance"], best["spell"])
                # "Now" uses the same stance as Best where your weapon has it, so they compare fairly
                if current.get("Weapon"):
                    now_st = cd.weapon_stances(current["Weapon"])
                    now = describe(current, best["stance"] if best["stance"] in now_st else now_st[0], None)
                else:
                    now = {}
                st.dataframe(pd.DataFrame([{"Stat": k, "Best": str(v), "Now": str(now.get(k, "-"))} for k, v in new.items()]),
                             hide_index=True, use_container_width=True)
                m = best.get("metrics") or {}
                k1, k2 = st.columns(2)
                k1.metric(f"{best.get('train') or 'Combat'} XP/hr", f"{m.get('xp', 0):,.0f}")
                k2.metric("Damage taken/hr", f"{m.get('taken', 0):,.0f}")
                k1.metric("Lasts", "No limit" if m.get("lasts", float("inf")) == float("inf") else hrs_text(m["lasts"]),
                          help="Until the first of your ammo, runes or food runs out (from your bank).")
                k2.metric("Profit/hr", f"{m.get('profit', 0):,.0f}",
                          help="Loot minus ammo, runes and food, at sell price.")

            # What runs out first, and what that means for the session
            if m:
                limits = []
                if m.get("supply_lasts") is not None:
                    first = min((x for x in m["supplies"] if x["lasts_hr"] is not None), key=lambda x: x["lasts_hr"])
                    limits.append((m["supply_lasts"], f"{item_name(first['item'])} ({first['have']:,})"
                                   if first["item"] else "ammo (none equipped)"))
                if m.get("food_lasts") is not None:
                    food = cb.food_plan(cd, prof, 1.0, mods)
                    limits.append((m["food_lasts"], f"food ({food['have']:,} {item_name(food['food'])})" if food else "food"))
                if limits:
                    h, what = min(limits)
                    sess = best.get("session", 8.0) if best.get("goal") in ("balanced", "profit") else cb.AFK_CAP_HRS
                    if h < sess:
                        st.warning(f"**Runs out first: {what}**, after {hrs_text(h)}. Over a {sess:g}h session that's "
                                   f"about {m['xp'] * h:,.0f} XP, then nothing until you top up.")
                    else:
                        st.success(f"Lasts the whole {sess:g}h session (first to run out: {what}, after {hrs_text(h)}).")
                if m.get("supplies"):
                    with st.expander(f"Uses up: {uses_text(m['supplies'])} per hour"):
                        supplies_block(m["supplies"], "gear")

            # What the goal traded away compared with pure speed
            fast = best.get("fastest")
            notes = []
            if best.get("goal") not in ("xp", "tank") and fast and fast["metrics"]["xp"] > m.get("xp", 0) * 1.001:
                fm = fast["metrics"]
                diff = {s_: (fast["loadout"].get(s_), lo.get(s_)) for s_ in ("Weapon", "Ammo")
                        if fast["loadout"].get(s_) != lo.get(s_)}
                what = ", ".join(f"{name_of(f)} instead of {name_of(p)}" for f, p in diff.values())
                if fast["spell"] != best["spell"] and fast["spell"]:
                    what = (what + ", " if what else "") + f"{cb.display(cd.spells[fast['spell']])} instead of " \
                                                           f"{cb.display(cd.spells[best['spell']])}"
                notes.append(f"**Fastest setup** ({what or 'other gear'}): {fm['xp'] / max(1, m['xp']) - 1:+.0%} XP/hr, "
                             f"but lasts {hrs_text(fm['lasts']) if fm['lasts'] != float('inf') else 'forever'} "
                             f"instead of {hrs_text(m['lasts']) if m['lasts'] != float('inf') else 'forever'}.")
            for slot, t in (best.get("tradeoffs") or {}).items():
                fm, pm = t["fast"], t["pick"]
                why = []
                if pm["lasts"] > fm["lasts"]:
                    why.append(f"lasts {hrs_text(pm['lasts'])} instead of {hrs_text(fm['lasts'])}")
                if pm["profit"] > fm["profit"]:
                    why.append(f"{pm['profit'] - fm['profit']:+,.0f} profit/hr")
                if pm["taken"] < fm["taken"]:
                    why.append(f"{1 - pm['taken'] / max(1, fm['taken']):.0%} less damage taken")
                notes.append(f"**{slot.replace('RingSlot', 'Ring ')}:** {name_of(t['picked'])} instead of "
                             f"{name_of(t['fastest'])} ({pm['xp'] / max(1, fm['xp']) - 1:+.1%} XP/hr"
                             + (", " + ", ".join(why) if why else "") + ")")
            if notes:
                st.markdown("**Why not the fastest gear?**")
                for n_ in notes:
                    st.markdown("- " + n_)
            if st.button("Use this gear on the other tabs"):
                st.session_state["combat_setup"] = {"loadout": lo, "stance": best["stance"], "spell": best["spell"]}
                st.success("Done. The Best enemies and Prayers tabs now use this gear"
                           + (" (including the 🛒 pieces you don't own yet, to see what they'd do)."
                              if best.get("not_owned") else "."))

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
    # Starts on the optimiser's stance, else the one your save has for this weapon type
    start = setup["stance"] if setup["stance"] in stances else cb.saved_stance(cd, prof, weapon)
    stance = c1.selectbox("Stance", stances, format_func=stance_name, key=f"stance_{tag}",
                          index=stances.index(start) if start in stances else 0,
                          help="Starts on the stance you picked in the game for this kind of weapon.")
    spell = None
    if cd.weapon_style(weapon) == "Magic":
        spells = cb.spells_for(cd, weapon, prof)
        if spells:
            spell = c2.selectbox("Spell", spells, format_func=lambda s: cb.display(cd.spells[s]), key=f"spell_{tag}",
                                 index=spells.index(setup["spell"]) if setup["spell"] in spells else 0)
    ok, slots = cb.prayer_options(cd, prof)
    prayers = c3.multiselect("Prayers on", ok, format_func=lambda p: cb.display(cd.prayers[p]), key=f"pray_{tag}",
                             max_selections=sum(slots.values()) or 1, default=list(cb.saved_prayers(cd, prof)),
                             help="Starts on the prayers you have switched on in your save.")
    if st.session_state.get("combat_setup") and c1.button("Back to what I'm wearing", key=f"reset_{where}"):
        st.session_state.pop("combat_setup")
        st.rerun()
    return lo, stance, spell, tuple(prayers)


# =====================================================================
# 2. Best enemies
# =====================================================================
with tab_enemies:
    guide_link("combat_basics", "How combat works", key="gl_combat")
    chosen = setup_controls("enemies")
    if not chosen:
        st.info("Load your save (with a weapon equipped), or run the gear optimiser first.")
    else:
        lo, stance, spell, prayers = chosen
        f1, f2, f3 = st.columns(3)
        rank = f1.radio("Rank by", ["Combat XP/hr", "GP/hr", "Net GP/hr", "Guild pts/hr"], horizontal=True,
                        help="Net GP/hr = loot minus the ammo, runes and food you use, at their sell price. "
                             "Guild pts/hr = how fast this fight completes your unfinished combat Mastery Guild "
                             "tasks (Attack, Strength, Defence, Ranged, Magic, Hitpoints, Prayer, Slayer).")
        hide_risky = f2.toggle("Hide 'Too risky'", value=True)
        only_open = f3.toggle("Only areas I can enter", value=prof is not None, disabled=prof is None)
        rows = cb.enemy_table(cd, gd, prof, lo, stance, spell, prayers, mods, xp_mods, only_open)
        if hide_risky:
            rows = [r for r in rows if r["danger"] != "Too risky"]
        best_food = cb.food_plan(cd, prof, 1.0, mods)              # just to know which food you'd eat
        for r in rows:
            r["net_gp_hr"] = net_gp(r, best_food)
        rows.sort(key=lambda r: -(r["combat_xp_hr"] if rank.startswith("Combat")
                                  else r["net_gp_hr"] if rank.startswith("Net")
                                  else r["guild"]["points_hr"] if rank.startswith("Guild") else r["gp_hr"]))
        uses_supplies = any(r["supplies"] for r in rows)
        if not rows:
            st.warning("Nothing matches those filters.")
        else:
            table = pd.DataFrame([{
                "Enemy": r["name"] + (" †" if r["unmodelled_effects"] else "") + (" 🎯" if r.get("on_task") else ""),
                "Area": r["area"], "HP": r["hp"],
                "Hit %": round(r["hit_chance"] * 100), "Kills/hr": round(r["kills_hr"]),
                "Combat XP/hr": round(r["combat_xp_hr"]),
                "HP XP/hr": round(r["xp_hr"].get("Hitpoints", 0)),
                "GP/hr": round(r["gp_hr"]), "Net GP/hr": round(r["net_gp_hr"]),
                **({"Uses/hr": uses_text(r["supplies"]), "Supplies last": hrs_text(r["supply_lasts_hr"])}
                   if uses_supplies else {}),
                **({"Guild pts/hr": round(r["guild"]["points_hr"], 1),
                    "Next guild task": (f"{r['guild']['next']['skill']}: {task_text(gd, r['guild']['next']['task'])}"
                                        f" ({hrs_text(r['guild']['next']['hrs'])})") if r["guild"]["next"] else "-"}
                   if prof else {}),
                "Danger": r["danger"],
                "Its max hit": f"{r['enemy_max_hit']} / {r['player_max_hp']}",
                "Taken/hr": round(r["taken_hr"]),
                "Food/hr": round(r["taken_hr"] / best_food["heal"], 1) if best_food else None,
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
                             "Guild pts/hr": st.column_config.NumberColumn(
                                 format="%.1f", help="Combat Mastery Guild points per hour from this fight: each "
                                                     "matching unfinished task's points x its progress per hour / "
                                                     "its size. Depends on your stance and style."),
                             "Next guild task": st.column_config.TextColumn(
                                 width="large", help="The task this fight finishes soonest, from your saved progress."),
                             "Net GP/hr": st.column_config.NumberColumn(
                                 format="localized", help="GP/hr minus ammo, runes and food at their sell price."),
                             "Uses/hr": st.column_config.TextColumn(
                                 help="Ammo or runes used per hour, after your saving chance."),
                             "Supplies last": st.column_config.TextColumn(
                                 help="Until the first of your ammo or runes runs out, from your bank."),
                             "Its max hit": st.column_config.TextColumn(
                                 help="Its biggest turn on you (all hits of its strongest attack landing at max, "
                                      "after your resistance) / your max HP"),
                             "Food/hr": st.column_config.NumberColumn(
                                 format="%.1f", help="How many of your best food you'd eat per hour "
                                                     + (f"({item_name(best_food['food'])}, heals {best_food['heal']})"
                                                        if best_food else "(no food in your bank)")),
                             "Taken/hr": st.column_config.NumberColumn(format="localized",
                                                                       help="Damage you take per hour: HP you'd need "
                                                                            "to heal back with food."),
                             "Danger": st.column_config.TextColumn(
                                 help="Safe: you barely take damage (max hit under 30% of your HP, under 2x "
                                      "your HP an hour). Needs food: its biggest hit can't kill you through "
                                      "auto-eat, and you have food. Too risky: one hit can take you from just "
                                      "above your eating point to 0, or you have no food.")})
            split = {k: v for k, v in rows[0]["xp_hr"].items() if k != "Hitpoints"}
            tot = sum(split.values()) or 1
            st.caption("† = has an effect that isn't counted (e.g. a curse). 🎯 = your current Slayer task, so "
                       "'while on task' gear bonuses count against it. Combat XP/hr goes "
                       + ", ".join(f"{v / tot:.0%} to {k}" for k, v in split.items())
                       + " with this stance; Hitpoints XP is shown on its own. Includes the 3 s wait between enemies.")
            if prof:
                close = cg.closest_tasks([x for x in rows if x["danger"] != "Too risky"])
                with st.expander("🏛️ Closest combat Mastery Guild tasks (with this gear and stance)"):
                    if close:
                        st.dataframe(pd.DataFrame([{
                            "Guild": t["skill"], "Task": task_text(gd, t["task"]), "Points": t["points"],
                            "Done": t["done"] * 100, "Fight": t["enemy"], "Area": t["area"],
                            "Finishes in": hrs_text(t["hrs"])} for t in close]),
                            hide_index=True, width="stretch",
                            column_config={"Done": st.column_config.ProgressColumn(format="%.0f%%", min_value=0,
                                                                                    max_value=100)})
                        st.caption("Many tasks need a certain stance (e.g. Block for Defence) or style, so "
                                   "switching stance above changes this list. One-off tasks (equip an item) and "
                                   "effect tasks (bleed, stun, ward, lifesteal) aren't counted.")
                    else:
                        st.caption("None of the enemies shown move an unfinished combat guild task with this "
                                   "stance. Try another stance or style.")

            # Drops for one enemy
            # Coming from the search box: pick that enemy (if it's in the list)
            want = st.session_state.pop("combat_enemy", None)
            if want:
                hit = next((x["name"] for x in rows if x["enemy"] == want), None)
                if hit:
                    st.session_state["drops_pick"] = hit
                else:
                    raw = cd.enemies.get(want) or {}
                    st.info(f"**{cb.display(raw) or want}** isn't in the list above with these filters: its area "
                            "may be locked, it may be a dungeon or quest enemy, or a filter hides it. Try "
                            "changing the filters.")
            pick = st.selectbox("Drops for", [r["name"] for r in rows], key="drops_pick")
            r = next(x for x in rows if x["name"] == pick)
            # Chance per kill of each drop (for the time-to-drop columns, planner/drop_time.py)
            chance = {d["item"]: d["chance"] for d in dbx.drops(cd, gd, r["enemy"])[0]}
            loot = [{"": icon(item_name(i)), "Item": item_name(i), "Per kill": q, "Per hour": q * r["kills_hr"],
                     "GP/hr": round(q * r["kills_hr"] * (gd.items.get(i) or {}).get("sell_gp", 0)),
                     **dt.columns(chance.get(i), r["kills_hr"])}
                    for i, q in sorted(r["loot"].items(), key=lambda kv: -kv[1])]
            loot.insert(0, {"": icon("GP"), "Item": "Coins", "Per kill": r["coins_per_kill"],
                            "Per hour": r["coins_per_kill"] * r["kills_hr"], "GP/hr": round(r["coins_per_kill"] * r["kills_hr"]),
                            **dt.columns(None)})
            st.dataframe(pd.DataFrame(loot), hide_index=True, use_container_width=True,
                         column_config={"": st.column_config.ImageColumn(width="small"),
                                        "Per kill": st.column_config.NumberColumn(format="%.3f"),
                                        "Per hour": st.column_config.NumberColumn(format="%.1f"),
                                        "GP/hr": st.column_config.NumberColumn(format="localized"),
                                        "Kills (avg)": st.column_config.TextColumn(
                                            help="Kills it takes on average (1 / chance). Blank for drops commoner than 1 in 2."),
                                        "50% by": st.column_config.TextColumn(
                                            help="Half of players have it by this time."),
                                        "90% by": st.column_config.TextColumn(
                                            help="9 in 10 players have it by this time.")})
            st.caption("Drop times use this setup's kill speed. Every kill is a fresh roll, so you're never "
                       "\"due\" a drop. For a chest, the time is to get the chest, not what's inside it.")
            if r["specials"]:
                note = f"{r['name']}'s special attacks: {', '.join(r['specials'])} (counted in the danger numbers"
                if r["dot_hr"]:
                    note += f"; {r['dot_hr']:,.0f} of the damage per hour is poison/burn-style damage over time"
                if r["stun_share"]:
                    note += f"; its stuns cost you {r['stun_share']:.0%} of your attacks"
                st.info(note + ").")
            # Its effects that last a few turns, build up, or hurt at the end of your turns
            # (planner/combat.py effect_adjustments), as averages over one fight
            if r.get("effects_counted"):
                def eff_text(c):
                    who = "on you" if c["on"] == "you" else "on itself"
                    if c["kind"] == "turns":
                        how = f"on {c['amount']:.0%} of the fight"
                    elif c["kind"] == "stacks":
                        how = f"{c['amount']:.1f} stacks on average"
                    else:
                        how = f"{c['amount']:,.0f} damage a fight"
                    return f"**{c['name']}** {who}, {how}" + ("" if c["full"] else " (partly)")
                st.markdown("Its effects, counted as averages over one fight: "
                            + "; ".join(eff_text(c) for c in r["effects_counted"]) + ".")
            if r["unmodelled_effects"]:
                st.warning(f"Not counted: {', '.join(r['unmodelled_effects'])}, so it may be a bit worse.")
            plan = cb.food_plan(cd, prof, r["taken_hr"], mods)
            if plan and r["taken_hr"] > 0:
                last = f"{plan['lasts_hr']:.1f} hrs" if plan["lasts_hr"] else "-"
                st.caption(f"Food: about {plan['per_hr']:.1f} {item_name(plan['food'])}/hr "
                           f"(heals {plan['heal']}). Your {plan['have']:,} last about {last}.")
            if r["supplies"]:
                st.markdown(f"**What {r['name']} uses up** with this setup")
                supplies_block(r["supplies"], "enemy")

            if r["guild"]["tasks"]:
                with st.expander(f"🏛️ Mastery Guild tasks {r['name']} moves ({r['guild']['count']}, "
                                 f"{r['guild']['points_hr']:.1f} pts/hr)"):
                    st.dataframe(pd.DataFrame([{
                        "Guild": t["skill"], "Task": task_text(gd, t["task"]), "Points": t["points"],
                        "Done": t["done"] * 100, "Finishes in": hrs_text(t["hrs"])} for t in r["guild"]["tasks"]]),
                        hide_index=True, width="stretch",
                        column_config={"Done": st.column_config.ProgressColumn(format="%.0f%%", min_value=0,
                                                                                max_value=100)})

            # Magic: how every spell you can cast compares against your top enemies
            if spell:
                top = [x["enemy"] for x in rows[:5]]
                with st.expander("🔮 Compare spells (against the top 5 enemies above)"):
                    sp_rows = cb.spell_table(cd, gd, prof, lo, stance, prayers, mods, xp_mods, top)
                    st.dataframe(pd.DataFrame([{
                        "Spell": x["name"] + (" ✓" if x["spell"] == spell else ""), "Element": x["element"],
                        "Combat XP/hr": round(x["xp_hr"]), "Kills/hr": round(x["kills_hr"]),
                        "Runes/hr": uses_text(x["supplies"]), "Rune GP/hr": round(x["supply_gp_hr"]),
                        "Runes last": hrs_text(x["supply_lasts_hr"])} for x in sp_rows]),
                        hide_index=True, width="stretch",
                        column_config={"Combat XP/hr": st.column_config.NumberColumn(format="localized"),
                                       "Rune GP/hr": st.column_config.NumberColumn(format="localized")})
                    st.caption("✓ = the spell picked above. Rune costs include your staff or wand's discount "
                               "(never below 1 per rune) and your rune saving chance. Pick a spell in the Spell box "
                               "to use it everywhere on this page.")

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

# =====================================================================
# 4. Slayer
# =====================================================================
with tab_slayer:
    guide_link("slayer", "How Slayer works", key="gl_slayer")
    chosen = setup_controls("slayer")
    if not chosen:
        st.info("Load your save (with a weapon equipped), or run the gear optimiser first.")
    else:
        lo, stance, spell, prayers = chosen
        masters = cb.slayer_table(cd, gd, prof, lo, stance, spell, prayers, mods, xp_mods)
        metric = st.radio("Optimise for", list(sp.METRICS), format_func=lambda k: sp.METRICS[k], horizontal=True,
                          key="sl_metric", help="Which reward the reroll and block advice aims for. Rerolls and "
                                                "blocks always cost Slayer coins.")
        unit = {"coins": "coins/hr", "xp": "Slayer XP/hr", "guild": "guild pts/hr"}[metric]
        for m in masters:
            m["plan"] = sp.reroll_plan(m["rows"], m["reroll_cost"], metric)
        masters.sort(key=lambda m: (not m["unlocked"], -m["plan"]["rate"]))     # yours first, best first
        st.caption("Each kill ON TASK gives Slayer XP (enemy HP / 8 + 4) and Slayer coins (0.1 x HP^1.15), on top "
                   "of normal combat XP and drops. There's no bonus for finishing a task, and the next task starts "
                   "straight away. Masters pick evenly from the enemies in their areas you haven't blocked; task "
                   "length is random between the base and base + 3 x your Slayer level.")
        st.caption("Rates are **long-run**: total over many tasks / total time, so slow tasks count for more "
                   "(they take longer). They assume you reroll the tasks marked Reroll below.")

        # ---- Your tasks right now: keep or reroll?
        current = [m for m in masters if m["current"]]
        if current:
            st.subheader("Your tasks now")
            now_rows = []
            for m in current:
                c = m["current"]
                if c["row"]:
                    yes, why = sp.should_reroll_now(c["row"], c["left"], m["plan"]["rate"], m["reroll_cost"], metric)
                else:
                    yes, why = False, "-"
                now_rows.append({
                    "Master": m["name"], "Task": c["name"], "Progress": f"{c['progress']} / {c['length']}",
                    "Time left": hrs_text(c["hrs_left"]), "Coins left": round(c["coins_left"]),
                    "Danger": c["danger"], "Advice": ("🔁 Reroll" if yes else "✅ Keep"), "Why": why,
                    "Reroll cost": m["reroll_cost"]})
            st.dataframe(pd.DataFrame(now_rows), hide_index=True, width="stretch",
                         column_config={"Coins left": st.column_config.NumberColumn(format="localized"),
                                        "Reroll cost": st.column_config.NumberColumn(format="localized")})
            wallet = ((prof or {}).get("wallet") or {}).get("SlayerCoins")
            if wallet is not None:
                st.caption(f"You have {wallet:,} Slayer coins.")

        # ---- Masters compared
        st.subheader("Masters")
        st.dataframe(pd.DataFrame([{
            "Master": m["name"], "Unlocked": m["unlocked"], "Enemies": len(m["rows"]),
            "Task length": f"{m['task_len'][0]}-{m['task_len'][1]}",
            "Avg task": hrs_text(m["avg_task_hrs"]) if m["avg_task_hrs"] else "-",
            f"Best {unit}": round(m["plan"]["rate"], 1 if metric == "guild" else 0),
            "Coins/hr (safe tasks)": round(m["avg_coins_hr"]), "Slayer XP/hr (safe tasks)": round(m["avg_slayer_xp_hr"]),
            "Reroll": f"{len(m['plan']['reroll'])} of {len(m['rows'])}",
            "Block slots": f"{m['block_slots_open']} of {m['block_slots']}",
            "Reroll cost": m["reroll_cost"]}
            for m in masters]), hide_index=True, width="stretch",
            column_config={"Unlocked": st.column_config.CheckboxColumn(),
                           f"Best {unit}": st.column_config.NumberColumn(
                               format="localized" if metric != "guild" else "%.1f",
                               help="Long-run, rerolling the tasks the advice says to (reroll costs taken off "
                                    "for coins). Negative = you'd spend more on rerolls than you earn: not worth "
                                    "it with this gear yet."),
                           "Coins/hr (safe tasks)": st.column_config.NumberColumn(
                               format="localized", help="Long-run if you only ever got the tasks you can do "
                                                        "(ignores the cost of rerolling the too risky ones)."),
                           "Slayer XP/hr (safe tasks)": st.column_config.NumberColumn(
                               format="localized", help="Long-run if you only ever got the tasks you can do."),
                           "Reroll": st.column_config.TextColumn(
                               help="Tasks worth rerolling: too risky with this setup, or slow for what they give."),
                           "Reroll cost": st.column_config.NumberColumn(format="localized")})

        # ---- One master in detail: its enemies, rerolls and blocks
        pick = st.selectbox("Master in detail", [m["name"] for m in masters if m["rows"] or m["blocked_rows"]],
                            key="sl_pick")
        m = next(x for x in masters if x["name"] == pick)
        plan = m["plan"]
        if m["rows"] and len(plan["reroll"]) >= len(m["rows"]):
            st.warning(f"Every task {m['name']} gives is too risky or too slow with this setup: not worth it yet.")
        elif plan["rate"] < 0:
            st.warning(f"With this setup most of {m['name']}'s tasks are too risky, so rerolls cost more than you'd "
                       "earn. Better gear (or blocks) first.")
        st.dataframe(pd.DataFrame([{
            "Enemy": r["name"] + (" (blocked)" if r["blocked"] else ""), "Area": r["area"], "HP": r["hp"],
            "Kills/hr": round(r["kills_hr"]), "Avg task": hrs_text(r["task_hrs"]),
            "Coins/task": round(r["coins_per_task"]), "Coins/hr": round(r["coins_hr"]),
            "Slayer XP/hr": round(r["slayer_xp_hr"]), "Guild pts/hr": round(r["guild"]["points_hr"], 1),
            "Combat XP/hr": round(r["combat_xp_hr"]), "Danger": r["danger"],
            "Advice": "-" if r["blocked"] else ("🔁 Reroll: " + plan["reroll"][r["enemy"]]
                                                if r["enemy"] in plan["reroll"] else "✅ Do it")}
            for r in sorted(m["rows"], key=lambda r: -(sp.reward(r, metric) / r["task_hrs"] if r["task_hrs"] else -1))
            + m["blocked_rows"]]),
            hide_index=True, width="stretch",
            column_config={c: st.column_config.NumberColumn(format="localized")
                           for c in ("Coins/task", "Coins/hr", "Slayer XP/hr", "Combat XP/hr")})

        # Block advice
        free = m["block_slots_open"] - len(m["blocked_rows"])
        if m["block_slots_open"] == 0:
            st.caption(f"No block slots yet: the first unlocks after 5 tasks with {m['name']} "
                       f"({m['block_slots']} slots in all; the last needs the Veteran Slayer guild rank).")
        else:
            picks, start_rate = sp.best_blocks(m["rows"] + m["blocked_rows"], m["block_slots_open"], metric)
            best_names = [p_["name"] for p_ in picks]
            now_names = [r["name"] for r in m["blocked_rows"]]
            if picks:
                gain = picks[-1]["rate_after"] - start_rate
                text = (f"**Best blocks for {m['name']}** ({m['block_slots_open']} slot"
                        f"{'s' if m['block_slots_open'] != 1 else ''}): "
                        + ", ".join(f"{p_['name']} ({p_['why'].lower()})" for p_ in picks)
                        + f". Long-run {unit} {start_rate:,.0f} → {picks[-1]['rate_after']:,.0f} "
                          f"if you'd otherwise do every task.")
                if metric == "coins" and gain > 0 and m["block_cost"]:
                    new_blocks = len([n_ for n_ in best_names if n_ not in now_names])
                    if new_blocks:
                        text += (f" The {new_blocks} new block{'s' if new_blocks != 1 else ''} cost "
                                 f"{m['block_cost'] * new_blocks:,} coins, paid back in about "
                                 f"{hrs_text(m['block_cost'] * new_blocks / gain)}.")
                if sorted(best_names) == sorted(now_names):
                    st.success("Your blocks are already the best ones. " + text)
                else:
                    st.info(text + (f" You're blocking: {', '.join(now_names)}." if now_names else "")
                            + (f" {free} slot{'s' if free != 1 else ''} free." if free > 0 else ""))
            else:
                st.caption("Blocking wouldn't help here: every enemy is about as good as the average.")

# =====================================================================
# 5. Dungeons
# =====================================================================
with tab_dungeons:
    chosen = setup_controls("dungeons")
    if not chosen:
        st.info("Load your save (with a weapon equipped), or run the gear optimiser first.")
    else:
        lo, stance, spell, prayers = chosen
        dungeons = cb.dungeon_table(cd, gd, prof, lo, stance, spell, prayers, mods, xp_mods)
        only = st.toggle("Only dungeons I can enter", value=prof is not None, disabled=prof is None, key="dg_only")
        if only:
            dungeons = [d for d in dungeons if d["unlocked"]]
        dungeons.sort(key=lambda d: (not d["unlocked"], -(d["gp_hr"] or 0)))
        st.caption("One run = every enemy in order with a 3 s gap. Enemies don't drop loot in dungeons: you "
                   "get the dungeon's rewards at the end. Chests are valued by what's inside them, on average.")
        if not dungeons:
            st.warning("None you can enter yet. Turn off the filter to see what they need.")
        else:
            st.dataframe(pd.DataFrame([{
                "Dungeon": d["name"] + (" †" if d["unmodelled"] else ""),
                "Run": f"{d['run_min']:.1f} min" if d["run_min"] else "-",
                "Runs/hr": round(d["runs_hr"], 1), "Combat XP/hr": round(d["combat_xp_hr"]),
                "GP per run": round(d["gp_per_run"]), "GP/hr": round(d["gp_hr"]),
                "Damage per run": f"{d['taken_per_run']:,.0f} / {d['player_max_hp']} HP",
                "Danger": d["worst"] + (f" ({d['worst_enemy']})" if d["worst"] != "Safe" else ""),
                "Needs": "; ".join(d["blocked_by"])} for d in dungeons]),
                hide_index=True, use_container_width=True,
                column_config={"Combat XP/hr": st.column_config.NumberColumn(format="localized"),
                               "GP per run": st.column_config.NumberColumn(format="localized"),
                               "GP/hr": st.column_config.NumberColumn(format="localized"),
                               "Danger": st.column_config.TextColumn(width="medium",
                                                                     help="The most dangerous enemy inside."),
                               "Damage per run": st.column_config.TextColumn(
                                   help="Total damage you take over one run, vs your max HP. More than your HP "
                                        "means eating during the run.")})
            pick = st.selectbox("Inside", [d["name"] for d in dungeons], key="dg_pick")
            d = next(x for x in dungeons if x["name"] == pick)
            st.dataframe(pd.DataFrame([{"Enemy": e["name"], "Count": round(e["count"], 2), "HP": e["hp"],
                                        "Kill": f"{e['kill_s']:.1f}s", "Its max hit": e["max_hit"],
                                        "Danger": e["danger"]} for e in d["enemies"]]),
                         hide_index=True, use_container_width=True)
            rewards = ", ".join(f"{q:g} x {item_name(i)} (~{cb.chest_value(gd, i):,.0f} GP each)"
                                for i, q in d["rewards"].items())
            st.caption(f"Rewards per run: {d['coins']:,.0f} coins" + (f", {rewards}" if rewards else "") + ".")

sidebar_status()
