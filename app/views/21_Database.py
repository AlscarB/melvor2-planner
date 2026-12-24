"""
Database - every monster and item in the game.

Monsters: stats, special attacks, where they live, drops with the chance per
kill, and (with a save) how the fight goes for you.
Items: type, gear stats, who drops it, what uses it.

Each one has its own link: /database?monster=Hobgolbin or /database?item=OakLog.
The facts come from planner/database.py.
"""
import pandas as pd
import streamlit as st

from common import page_title
from common import (setup_page, sidebar_status, game_data, profile, rates, item_sources, combat_data,
                    pretty_stat, SKILL_EMOJI, query, art_for, art_on, icon)
from planner import database as dbx, combat as cb
from planner import drop_time as dt, hunt_target as ht
from planner.progress import task_text

setup_page("Database", "📚")
gd, _ = game_data()
cd = combat_data()
prof = profile()
page_title("Database", "📚", art="Icons/Bank")
st.caption("Every monster and item in the game. Pick one to see everything about it. Each one has its own link "
           "you can share.")


@st.cache_resource(show_spinner=False)
def _indexes(version):
    """Built once per game data version: who drops what, dungeons, Slayer masters."""
    cd_ = combat_data()
    mon, chests = dbx.dropped_by(cd_, gd)
    return mon, chests, dbx.dungeon_of(cd_, gd), dbx.slayer_masters_of(cd_, gd)


@st.cache_data(ttl=3600, show_spinner=False)
def _shop_costs():
    return query("SELECT purchase_id, cost_id, is_currency, qty FROM shop_cost").to_dict("records")


DROPPED_BY, IN_CHESTS, DUNGEONS, MASTERS = _indexes(gd.version)
found = ((prof or {}).get("item_stats") or {}).get("BankItemFound") or {}
kills = ((prof or {}).get("item_stats") or {}).get("CombatEnemyKilled") or {}
_, _, enemy_rows, _ = item_sources()
FIGHT = {r["enemy"]: r for r in enemy_rows or []}

# ---------------------------------------------------------------------
# What's open: from the link (?monster= / ?item=) or a click
# ---------------------------------------------------------------------
if "_db_kind_next" in st.session_state:              # set by a click on the last run
    st.session_state["db_kind"] = st.session_state.pop("_db_kind_next")
qp = st.query_params
if qp.get("monster") in cd.enemies and st.session_state.get("_db_qp") != ("m", qp["monster"]):
    st.session_state.update(db_monster=qp["monster"], db_kind="Monsters", _db_qp=("m", qp["monster"]))
if qp.get("item") in gd.items and st.session_state.get("_db_qp") != ("i", qp["item"]):
    st.session_state.update(db_item=qp["item"], db_kind="Items", _db_qp=("i", qp["item"]))
if qp.get("view") == "containers" and st.session_state.get("_db_qp") != ("c", "containers"):
    st.session_state.update(db_kind="Containers", _db_qp=("c", "containers"))
if qp.get("effect") and st.session_state.get("_db_qp") != ("e", qp["effect"]):
    st.session_state.update(_effect_next=qp["effect"], db_kind="Effects", _db_qp=("e", qp["effect"]))


def open_monster(eid):
    st.session_state.update(db_monster=eid, _db_kind_next="Monsters", _db_qp=("m", eid))
    st.query_params.clear()
    st.query_params["monster"] = eid
    st.rerun()


def open_item(iid):
    st.session_state.update(db_item=iid, _db_kind_next="Items", _db_qp=("i", iid))
    st.query_params.clear()
    st.query_params["item"] = iid
    st.rerun()


def clicked(event, memo):
    """The row a table click picked, only when it's a NEW click (so closing a
    page doesn't reopen it from the table's remembered selection)."""
    rows = list(event.selection.rows) if event and event.selection else []
    if rows and st.session_state.get(memo) != rows:
        st.session_state[memo] = rows
        return rows[0]
    if not rows:
        st.session_state[memo] = rows
    return None


def name_of(iid):
    return (gd.items.get(iid) or {}).get("name", iid)


# Monsters / Items / Effects / Containers switch. A switch (not st.tabs) so clicking a drop can jump to
# the Items side: tabs can't be changed by code once they're on screen.
KINDS = {"Monsters": "💀 Monsters", "Items": "📦 Items", "Effects": "✨ Effects", "Containers": "🎁 Containers"}
if st.session_state.get("db_kind") not in KINDS:
    st.session_state["db_kind"] = "Monsters"
kind = st.segmented_control("Show", list(KINDS), key="db_kind", label_visibility="collapsed",
                            format_func=KINDS.get) or "Monsters"

# Keep the address bar matching what's open, so it can always be copied and shared
_param, _short = {"Monsters": ("monster", "m"), "Items": ("item", "i"), "Effects": ("effect", "e"),
                  "Containers": ("view", "c")}[kind]
if kind == "Containers":
    _cur = "containers"                   # /database?view=containers
else:
    _cur = st.session_state.get({"Monsters": "db_monster", "Items": "db_item", "Effects": "db_effect"}[kind])
if kind == "Effects":                # an effect from a link or button is applied further down, this same run
    _cur = st.session_state.get("_effect_next") or _cur
_want = {_param: _cur} if _cur else {}
if dict(st.query_params) != _want:
    st.query_params.from_dict(_want)
    st.session_state["_db_qp"] = (_short, _cur) if _cur else None

# Effects: its own view (app/effects_ui.py)
if kind == "Effects":
    import effects_ui
    effects_ui.render(open_item)
    sidebar_status()
    st.stop()
if kind == "Containers":                  # open or sell? (app/containers_ui.py)
    import containers_ui
    containers_ui.render(open_item)
    sidebar_status()
    st.stop()

# Drop-time columns (planner/drop_time.py): shared help text and the note under each table
DROP_TIME_HELP = {
    "Kills (avg)": st.column_config.TextColumn(help="Kills it takes on average (1 / chance). Blank for drops commoner than 1 in 2."),
    "Time (avg)": st.column_config.TextColumn(help="Average time to get one, at your kill speed."),
    "50% by": st.column_config.TextColumn(help="Half of players have it by this time."),
    "90% by": st.column_config.TextColumn(help="9 in 10 players have it by this time."),
}


def _drop_time_note(kills_hr, danger=None):
    if not prof:
        return "Load your save to turn kills into times at your own kill speed."
    if not kills_hr:
        return "No times: this monster isn't in an area you can fight normally."
    text = (f"Times use your {kills_hr:,.0f} kills/hr. Every kill is a fresh roll, so you're never \"due\" "
            "a drop: the average wait is the same however long you've been going.")
    if danger == "Too risky":
        text = "⚠️ This fight is marked Too risky for you, so these times may not be reachable. " + text
    return text


def dry_streak_box(iid, mon):
    """'How unlucky am I?': pick the monster you're farming and how many kills
    you've done without the drop. Starts on your quickest monster, with your
    kill count from the save."""
    rare = [m for m in mon if 0 < m["chance"] < 1]
    if not rare:
        return
    fastest = min(rare, key=lambda m: (dt.hours(dt.avg_kills(m["chance"]),
                                                (FIGHT.get(m["enemy"]) or {}).get("kills_hr")) or 1e18,
                                       -m["chance"]))
    with st.expander("🎲 Still waiting for it? Check your luck", expanded=bool(prof) and iid not in found):
        c1, c2 = st.columns([2, 1])
        names = [m["name"] for m in rare]
        pick = c1.selectbox("Monster you're farming", range(len(rare)), format_func=lambda i: names[i],
                            index=rare.index(fastest), key=f"dry_mon_{iid}")
        m = rare[pick]
        start = int(kills.get(m["enemy"], 0)) if iid not in found else 0
        done = c2.number_input("Kills so far without it", min_value=0, value=start, step=50,
                               key=f"dry_kills_{iid}_{m['enemy']}",
                               help="Starts at your total kills of this monster from your save (if you "
                                    "haven't found the item yet).")
        kh = (FIGHT.get(m["enemy"]) or {}).get("kills_hr")
        d = dt.dry_streak(m["chance"], done, kh)
        p = m["chance"]
        if done == 0:
            st.markdown(f"It's {dbx.one_in(p)} per kill: about **{dt.avg_kills(p):,.0f} kills** on average"
                        + (f" (**{dt.fmt_hours(d['avg_left_hours'])}** at your {kh:,.0f} kills/hr)." if kh else "."))
        else:
            luck = ("about average" if 0.35 <= d["share"] <= 0.65 else
                    "on the lucky side so far, it's early days" if d["share"] < 0.35 else
                    "unlucky" if d["share"] < 0.9 else "very unlucky" if d["share"] < 0.99 else "extremely unlucky")
            st.markdown(f"After **{done:,} kills**, **{d['share']:.0%}** of players would have it by now, "
                        f"so you're {luck}.")
            if d["next_share"]:
                st.markdown(f"In **{d['kills_left']:,} more kills**"
                            + (f" (about {dt.fmt_hours(d['hours_left'])})" if kh else "")
                            + f", {d['next_share']:.0%} of players would have it.")
        st.caption("Your next kill has the same chance as your first: on average it's still "
                   f"{dt.avg_kills(p):,.0f} more kills"
                   + (f" ({dt.fmt_hours(d['avg_left_hours'])})" if kh else "")
                   + " from any point, however long you've been going.")


# =====================================================================
# Monsters
# =====================================================================
if kind == "Monsters":
    eid = st.session_state.get("db_monster")
    if eid in cd.enemies:
        f = dbx.monster_facts(cd, gd, eid)
        with st.container(border=True):
            h1, h2 = st.columns([5, 1])
            pic = art_for("Enemy", eid)               # the game's picture, when the art is on
            if pic:
                h1.markdown(f'<h2 style="display:flex;align-items:center;gap:14px"><img src="{pic}" height="96">'
                            f'{f["name"]}</h2>', unsafe_allow_html=True)
            else:
                h1.header(f"💀 {f['name']}")
            if h2.button("✕ Close", key="m_close"):
                st.session_state.pop("db_monster", None)
                st.query_params.clear()
                st.rerun()
            st.caption(f"{' / '.join(f['styles']) or 'Melee'} · {f['element']} · "
                       f"attacks every {f['attack_speed']:.1f}s"
                       + (f" · you've killed {int(kills.get(eid, 0)):,}" if prof else ""))
            k = st.columns(5)
            k[0].metric("Combat level", f["level"])
            k[1].metric("HP", f"{f['hp']:,.0f}")
            k[2].metric("Max hit", f"{f['max_hit']:,.0f}" if f["max_hit"] else "-")
            k[3].metric("Armour", f"{f['armour']:,.0f}")
            k[4].metric("Ward", f"{f['ward']:,.0f}")

            # Where
            where = []
            if f["areas"]:
                where.append("**Areas:** " + ", ".join(f["areas"]))
            if DUNGEONS.get(eid):
                where.append("**Dungeons:** " + ", ".join(DUNGEONS[eid]))
            if MASTERS.get(eid):
                where.append("**Slayer task from:** " + ", ".join(MASTERS[eid]))
            st.markdown("  \n".join(where) or "Only appears in quests or events.")
            if f["specials"]:
                st.markdown("**Special attacks:**")
                for s_ in f["specials"]:
                    st.markdown(f"- {s_}")

            # Drops
            rows, (clo, chi) = dbx.drops(cd, gd, eid)
            st.subheader("Drops")
            coin_text = "" if not chi else (f"{clo:,} GP" if clo == chi else f"{clo:,}-{chi:,} GP")
            avg_gp = sum(r["gp"] for r in rows) + (clo + chi) / 2
            st.caption((f"Also drops {coin_text} every kill. " if coin_text else "")
                       + f"On average a kill is worth about **{avg_gp:,.0f} GP** (items at sell price). "
                         "Click a drop to open it.")
            kh = (FIGHT.get(eid) or {}).get("kills_hr")         # your kills/hr here (None without a save)
            if rows:
                ev = st.dataframe(pd.DataFrame([{
                    "Item": r["name"] + (" (chest)" if r["chest"] else ""), "Chance": dbx.one_in(r["chance"]),
                    "%": r["chance"] * 100, "Quantity": r["qty"], "Each (GP)": round(r["each"]),
                    "GP per kill": round(r["gp"], 1),
                    **dt.columns(r["chance"], kh),
                    **({"Found": "✓" if r["item"] in found else ""} if prof else {})} for r in rows]),
                    hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                    key=f"drops_{eid}",
                    column_config={"%": st.column_config.ProgressColumn("Chance %", format="%.1f%%",
                                                                        min_value=0, max_value=100),
                                   "Each (GP)": st.column_config.NumberColumn(
                                       format="localized", help="Sell price. Chests: average value of what's inside."),
                                   **DROP_TIME_HELP})
                st.caption(_drop_time_note(kh, (FIGHT.get(eid) or {}).get("danger")))
                pick = clicked(ev, f"_drops_sel_{eid}")
                if pick is not None:
                    open_item(rows[pick]["item"])
            else:
                st.caption("No item drops.")

            # Stats
            with st.expander("Stats: levels and evasion"):
                c1, c2 = st.columns(2)
                c1.dataframe(pd.DataFrame([{"Level": k_, "Value": v} for k_, v in f["levels"].items()]),
                             hide_index=True, width="stretch")
                c2.dataframe(pd.DataFrame([{"Evasion against": k_, "Rating": v} for k_, v in f["evasion"].items()]),
                             hide_index=True, width="stretch")
                st.caption("Higher evasion = harder to hit with that style. Attack style weights: "
                           + ", ".join(f"{n} {w}" for n, w in f["stances"]))

            # Your fight
            r = FIGHT.get(eid)
            st.subheader("Your fight")
            if not prof:
                st.caption("Load your save to see how this fight goes with your gear.")
            elif not r:
                st.caption("Not in an area you can fight normally (dungeon, quest or event enemy).")
            else:
                y = st.columns(5)
                y[0].metric("Your hit chance", f"{r['hit_chance']:.0%}")
                y[1].metric("Kills/hr", f"{r['kills_hr']:,.0f}")
                y[2].metric("Combat XP/hr", f"{r['combat_xp_hr']:,.0f}")
                y[3].metric("Danger", r["danger"])
                y[4].metric("Damage taken/hr", f"{r.get('taken_hr', 0):,.0f}")
                g = r.get("guild") or {}
                if g.get("tasks"):
                    st.markdown(f"**Mastery Guild tasks it moves** ({g['points_hr']:.1f} points/hr):")
                    for t in g["tasks"][:5]:
                        st.markdown(f"- {t['skill']}: {task_text(gd, t['task'])} ({t['done']:.0%} done)")
                st.caption("With the gear you're wearing (or picked on the Combat page), in its current stance.")
            from pins_ui import pin_button
            pin_button("monster", eid, key="m_pin")
            if st.button("Fight it on the Combat page →", key="m_combat"):
                st.session_state["combat_tab_default"] = "2. Best enemies"
                st.session_state["combat_enemy"] = eid
                st.switch_page("views/7_Combat.py")

    # The list
    with st.expander(f"All monsters ({len(cd.enemies)})", expanded=eid not in cd.enemies):
        c1, c2, c3 = st.columns([2, 2, 1])
        q = c1.text_input("Name", placeholder="e.g. slime", key="m_q")
        all_areas = sorted({cd.areas[a].get("DisplayName") or a for v in cd.enemy_areas.values() for a in v
                            if a in cd.areas})
        area = c2.selectbox("Area", ["All"] + all_areas, key="m_area")
        not_killed = c3.toggle("Not killed yet", key="m_nk") if prof else False
        mons = []
        for e_id, raw in cd.enemies.items():
            n = cb.display(raw) or e_id
            areas = [cd.areas[a].get("DisplayName") or a for a in cd.enemy_areas.get(e_id) or [] if a in cd.areas]
            if q and q.lower() not in n.lower():
                continue
            if area != "All" and area not in areas:
                continue
            if not_killed and kills.get(e_id):
                continue
            ff = dbx.monster_facts(cd, gd, e_id)
            fr = FIGHT.get(e_id) or {}
            mons.append({"id": e_id, "Monster": n, "Level": ff["level"], "HP": round(ff["hp"]),
                         "Style": "/".join(ff["styles"]), "Max hit": ff["max_hit"],
                         "Where": ", ".join(areas) or ", ".join(DUNGEONS.get(e_id, [])) or "Quest/event",
                         **({"Killed": int(kills.get(e_id, 0)), "Danger": fr.get("danger", "-"),
                             "Kills/hr": round(fr["kills_hr"]) if fr else None,
                             "GP/hr": round(fr["gp_hr"]) if fr else None} if prof else {})})
        mons.sort(key=lambda m: (m["Level"], m["Monster"]))
        ev = st.dataframe(pd.DataFrame(mons).drop(columns=["id"]) if mons else pd.DataFrame(),
                          hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key="m_list", column_config={"GP/hr": st.column_config.NumberColumn(format="localized")})
        st.caption(f"{len(mons)} monsters. Click one to open it.")
        pick = clicked(ev, "_m_list_sel")
        if pick is not None and pick < len(mons):
            open_monster(mons[pick]["id"])

# =====================================================================
# Items
# =====================================================================
if kind == "Items":
    iid = st.session_state.get("db_item")
    if iid in gd.items:
        it = gd.items[iid]
        with st.container(border=True):
            h1, h2 = st.columns([5, 1])
            if art_on():
                h1.markdown(f'<h2 style="display:flex;align-items:center;gap:14px"><img src="{icon(it["name"])}" '
                            f'height="64">{it["name"]}</h2>', unsafe_allow_html=True)
            else:
                h1.header(f"📦 {it['name']}")
            if h2.button("✕ Close", key="i_close"):
                st.session_state.pop("db_item", None)
                st.query_params.clear()
                st.rerun()
            typ = dbx.item_type(cd, gd, iid)
            k = st.columns(3)
            k[0].metric("Type", typ)
            k[1].metric("Sell price", f"{it.get('sell_gp', 0):,} GP")
            if prof:
                k[2].metric("You've found", f"{int(found.get(iid, 0)):,}" if iid in found else "Not yet")
            if typ == "Chest":
                st.caption(f"Opening one is worth about {cb.chest_value(gd, iid):,.0f} GP on average "
                           "(what's inside, at sell price).")

            gear = dbx.gear_facts(cd, iid)
            if gear:
                st.subheader("Gear stats")
                st.caption(f"Slot: {gear['slot']}"
                           + (f" (also takes up {', '.join(gear['occupies'])})" if gear["occupies"] else "")
                           + (f" · Needs: {', '.join(gear['requirements'])}" if gear["requirements"] else ""))
                stats = [{"Bonus": "Attack speed" if k_ == "AttackInterval" else pretty_stat(k_),
                          "Value": f"{v / 1000:.1f}s per attack" if k_ == "AttackInterval" else f"{v:+,}"}
                         for k_, v in gear["stats"].items() if v]
                if stats:
                    st.dataframe(pd.DataFrame(stats), hide_index=True, width="stretch")

            # Who drops it
            mon = DROPPED_BY.get(iid) or []
            chests = IN_CHESTS.get(iid) or []
            hunts = ht.caught_from(rates(), iid, (prof or {}).get("bank"))      # planner/hunt_target.py
            st.subheader("Dropped by")
            if mon:
                ev = st.dataframe(pd.DataFrame([{
                    "Monster": m["name"], "Chance per kill": dbx.one_in(m["chance"]), "%": m["chance"] * 100,
                    "Quantity": m["qty"],
                    **({"Kills/hr": round(FIGHT[m["enemy"]]["kills_hr"]) if m["enemy"] in FIGHT else None,
                        "Danger": FIGHT[m["enemy"]]["danger"] if m["enemy"] in FIGHT else "-"} if prof else {}),
                    **dt.columns(m["chance"], (FIGHT.get(m["enemy"]) or {}).get("kills_hr"))} for m in mon]),
                    hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                    key=f"dropby_{iid}",
                    column_config={"%": st.column_config.ProgressColumn("Chance %", format="%.1f%%",
                                                                        min_value=0, max_value=100),
                                   "Kills/hr": st.column_config.NumberColumn(format="localized"),
                                   **DROP_TIME_HELP})
                st.caption("Times use your kill speed against each monster with your current gear, so the "
                           "fastest monster to farm isn't always the one with the best chance. Every kill is a "
                           "fresh roll: you're never \"due\" a drop." if prof else
                           "Load your save to turn kills into times at your own kill speed.")
                pick = clicked(ev, f"_dropby_sel_{iid}")
                if pick is not None:
                    open_monster(mon[pick]["enemy"])
                dry_streak_box(iid, mon)
            elif not hunts:
                st.caption("No monster drops it.")
            # Hunting: animals that give it (catches, traps, time)
            if hunts:
                st.markdown("**Caught from (Hunting)**")
                st.dataframe(pd.DataFrame([{
                    "Animal": h["rate"]["name"] + ("" if h["rate"]["can_do"] else " 🔒"),
                    "Chance per catch": "every catch" if h["plan"]["chance"] >= 0.999 else dbx.one_in(h["plan"]["chance"]),
                    "Catches (avg)": f"{h['plan']['catches_avg']:,.0f}",
                    "Time (avg)": dt.fmt_hours(h["plan"]["hours_avg"]),
                    "50% by": dt.fmt_hours(h["plan"]["hours_50"]),
                    "90% by": dt.fmt_hours(h["plan"]["hours_90"]),
                    "Traps (avg)": (f"{h['plan']['trap']['avg']:,} {name_of(h['plan']['trap']['id'])}"
                                    if h["plan"]["trap"] else "none (trapless)"),
                    **({"Traps you have": f"{h['plan']['trap']['have']:,}" if h["plan"]["trap"] else "-"} if prof else {}),
                } for h in hunts]), hide_index=True, width="stretch", column_config={
                    "Traps (avg)": st.column_config.TextColumn(
                        help="Traps used up on average to get one, after your chance to keep them."),
                    **DROP_TIME_HELP})
                st.caption("For one of it, at your Hunting speed. The 🎯 Hunt for a target box on the Hunting "
                           "page works it out for any number.")
            if chests:
                st.markdown("**Found in chests and packs:** " + ", ".join(
                    f"{c['name']} ({dbx.one_in(c['chance'])})" for c in chests))

            # What uses it
            uses = dbx.used_in(rates(), iid)
            shop = dbx.shop_uses(gd, _shop_costs(), iid)
            st.subheader("Used in")
            if uses:
                ev = st.dataframe(pd.DataFrame([{
                    "Skill": f"{SKILL_EMOJI.get(u['skill'], '')} {u['skill']}", "Makes / does": u["name"],
                    "Level": u["level"], "Uses per action": u["per_action"]} for u in uses]),
                    hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                    key=f"uses_{iid}")
                pick = clicked(ev, f"_uses_sel_{iid}")
                if pick is not None:
                    st.session_state["detail_action"] = uses[pick]["action_id"]
                    st.switch_page("views/2_Action_detail.py")
            if shop:
                st.markdown("**Shop purchases that cost it:** " + ", ".join(
                    f"{s_['name']} ({s_['qty']:,})" for s_ in shop))
            if not uses and not shop:
                st.caption("Nothing uses it: it's safe to sell (unless it's gear you wear).")

            from pins_ui import pin_button
            pin_button("item", iid, key="i_pin")
            b1, b2 = st.columns(2)
            if b1.button("Every way to get it (Item finder) →", key="i_finder"):
                st.session_state["source_item"] = iid
                st.switch_page("views/3_Item_finder.py")
            if mon and b2.button(f"Fight {mon[0]['name']} for it →", key="i_fight"):
                st.session_state["combat_tab_default"] = "2. Best enemies"
                st.session_state["combat_enemy"] = mon[0]["enemy"]
                st.switch_page("views/7_Combat.py")

    with st.expander(f"All items ({len(gd.items):,})", expanded=iid not in gd.items):
        c1, c2, c3 = st.columns([2, 2, 1])
        q = c1.text_input("Name", placeholder="e.g. oak", key="i_q")
        types = c2.multiselect("Type", ["Material", "Food", "Chest", "Weapon", "Helmet", "Platebody", "Platelegs",
                                        "Boots", "Gloves", "Shield", "Amulet", "Ring", "Cape", "Ammo"],
                               key="i_types", placeholder="All types")
        not_found = c3.toggle("Not found yet", key="i_nf") if prof else False
        items = []
        for i_id, it_ in gd.items.items():
            n = it_.get("name") or i_id
            if q and q.lower() not in n.lower():
                continue
            if not_found and i_id in found:
                continue
            typ = dbx.item_type(cd, gd, i_id)
            if types and typ not in types:
                continue
            items.append({"id": i_id, "Item": n, "Type": typ, "Sell (GP)": it_.get("sell_gp", 0),
                          "Dropped by": len(DROPPED_BY.get(i_id) or []),
                          **({"Found": int(found.get(i_id, 0)) if i_id in found else None} if prof else {})})
        items.sort(key=lambda x: x["Item"])
        ev = st.dataframe(pd.DataFrame(items).drop(columns=["id"]) if items else pd.DataFrame(),
                          hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key="i_list", column_config={
                              "Sell (GP)": st.column_config.NumberColumn(format="localized"),
                              "Dropped by": st.column_config.NumberColumn(help="How many monsters drop it.")})
        st.caption(f"{len(items):,} items. Click one to open it.")
        pick = clicked(ev, "_i_list_sel")
        if pick is not None and pick < len(items):
            open_item(items[pick]["id"])

sidebar_status()
