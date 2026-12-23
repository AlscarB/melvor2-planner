"""
dashboard_ui.py - the dashboard at the top of Home once a save is loaded.

  1. Doing right now: what you were doing when you saved, with your rates
  2. Account at a glance: tiles (total level, Completion %, collection, shop
     upgrades, pets, closest Mastery Guild rank, most trained skill)
  3. Next level-ups: the skills closest to their next level

The maths is in planner/dashboard.py. Worked out once per save and kept in
the session, so moving around the site doesn't redo it.
"""
import streamlit as st

from common import (game_data, profile, rates, item_sources, combat_data, combat_setup, query, open_skill,
                    SKILL_EMOJI, _save_token)
from planner import dashboard as dsh, progress as pg, quests as qu, combat as cb
from skill_page import mark_used_up, limited


def hrs_text(h):
    """0.2 -> '12 min', 1.5 -> '1 h 30 min', 30 -> '1 day 6 h'."""
    if h is None:
        return "-"
    m = int(round(h * 60))
    if m < 1:
        return "under 1 min"
    if m < 60:
        return f"{m} min"
    if m < 48 * 60:
        return f"{m // 60} h {m % 60:02d} min"
    return f"{m // 1440} days {m % 1440 // 60} h"


def short(n):
    """13123 -> '13.1k', 2.3M ..."""
    n = float(n or 0)
    for div, s in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(n) >= div:
            return f"{n / div:.1f}{s}"
    return f"{n:,.0f}"


@st.cache_data(ttl=3600, show_spinner=False)
def _shop_tables():
    purchases = query("SELECT purchase_id, buy_limit FROM shop_purchase").to_dict("records")
    provides = query("SELECT purchase_id FROM shop_provides").to_dict("records")
    costs = query("SELECT purchase_id, cost_id, is_currency, qty FROM shop_cost").to_dict("records")
    return purchases, provides, costs


def _work_out():
    """Everything the dashboard shows, worked out once per save."""
    gd, _ = game_data()
    prof = profile()
    all_rates = mark_used_up(gd, rates())
    _, _, enemies, _ = item_sources()
    cd = combat_data()
    setup, _ = combat_setup(cd)
    food = cb.food_plan(cd, prof, 1.0, setup["mods"]) if setup else None
    quests = [q for q in qu.quests(gd) if not q["hidden"]]
    done = sum(1 for q in quests if qu.status(q, prof, gd)[0] == "Done")
    overall, cats = pg.summary(gd, prof, done, len(quests))
    best = dsh.best_xp(all_rates, enemies, limited)
    top = max(prof["skills"].items(), key=lambda kv: kv[1]["xp"])
    purchases, provides, costs = _shop_tables()
    return {
        "activity": dsh.activity(gd, prof, all_rates, enemies, food),
        "best": best,
        "food": food,
        "overall": overall, "cats": {c["key"]: c for c in cats},
        "next": dsh.next_levels(prof, best, 8),
        "shop": dsh.shop_counts(gd, prof, purchases, provides, costs, st.session_state.get("rank_overrides")),
        "rank": dsh.closest_rank(gd, prof),
        "top": top,
        "total_level": sum(s["level"] for s in prof["skills"].values()),
        "total_xp": sum(s["xp"] for s in prof["skills"].values()),
    }


def render():
    prof = profile()
    if not prof:
        return
    key = (_save_token(), str(st.session_state.get("combat_setup")))
    if st.session_state.get("_dash_key") != key:
        with st.spinner("Reading your account..."):
            st.session_state["_dash"] = _work_out()
            st.session_state["_dash_key"] = key
    d = st.session_state["_dash"]
    gd, _ = game_data()

    # ---------------- 1. Doing right now ----------------
    a = d["activity"]
    with st.container(border=True):
        st.markdown("##### ⏱️ Doing right now")
        if not a:
            st.caption("Nothing was running when this save was made.")
        elif a["kind"] == "unknown":
            st.markdown(f"**{SKILL_EMOJI.get(a['skill'], '')} {a['skill']}**")
            st.caption("Couldn't tell exactly which action from the save.")
        elif a["kind"] == "skill":
            st.markdown(f"**{SKILL_EMOJI.get(a['skill'], '')} {a['skill']}: {a['name']}**")
            k = st.columns(4)
            k[0].metric("XP per hour", short(a["xp_hr"]))
            k[1].metric("GP per hour", short(a["gp_hr"]))
            k[2].metric(f"To level {a['level'] + 1}" if a["level"] < 99 else "Level", hrs_text(a["next_hrs"])
                        if a["next_hrs"] is not None else "99")
            k[3].metric("Ingredients last", hrs_text(a["inputs_last_hrs"]) if a["inputs_last_hrs"] is not None
                        else "No ingredients")
            if a["short_input"] and a["inputs_last_hrs"] is not None and a["inputs_last_hrs"] < 24:
                st.caption(f"First to run out: {(gd.items.get(a['short_input']) or {}).get('name', a['short_input'])}.")
            if st.button(f"Open {a['skill']} →", key="dash_open_skill"):
                open_skill(a["skill"])
        else:                                                     # combat
            r = a["row"]
            st.markdown(f"**💀 Fighting {a['name']}**"
                        + (f" in {r['area']}" if r and r.get("area") else ""))
            if r:
                k = st.columns(4)
                k[0].metric("Kills per hour", f"{r['kills_hr']:,.0f}")
                food_gp = (a["food_per_hr"] or 0) * (gd.items.get((d["food"] or {}).get("food")) or {}).get("sell_gp", 0)
                k[1].metric("GP per hour", short(r["gp_hr"] - food_gp), help="Loot minus the food you eat.")
                k[2].metric("XP per hour", short(r["combat_xp_hr"]))
                k[3].metric("Danger", r["danger"])
                lines = []
                if a["food_per_hr"] and d["food"]:
                    lines.append(f"Your {(gd.items.get(d['food']['food']) or {}).get('name', '')} last "
                                 f"**{hrs_text(a['food_lasts_hrs'])}** ({a['food_per_hr']:,.0f} eaten per hour).")
                elif r.get("taken_hr") == 0:
                    lines.append("It can't hurt you: no food needed.")
                s_ = a["slayer"]
                if s_:
                    lines.append(f"Slayer task ({s_['master']}) **{s_['progress']}/{s_['length']}**: done in "
                                 f"**{hrs_text(s_['hrs_left'])}**.")
                st.markdown("  \n".join(lines))
                st.caption("With what you wear in the save.")
            else:
                st.caption("A dungeon, quest or event enemy: open it in the Database for its stats.")
            if st.button("Open in Combat →", key="dash_open_combat"):
                st.session_state["combat_tab_default"] = "2. Best enemies"
                st.session_state["combat_enemy"] = a["enemy"]
                st.switch_page("views/7_Combat.py")

    # ---------------- 📌 To-do ----------------
    import pins_ui
    pins_ui.render(d.get("best") or {})

    # ---------------- 2. Account at a glance ----------------
    c = d["cats"]
    bought, total, can = d["shop"]
    t1 = st.columns(4)
    t1[0].metric("Total level", f"{d['total_level']:,}", help=f"Across 25 skills, {short(d['total_xp'])} XP in all.")
    t1[1].metric("Completion", f"{d['overall']:.2f}%", help="The game's Completion Log. See Progress.")
    t1[2].metric("Collection", f"{c['items']['have']:,} / {c['items']['total']:,}",
                 help="Items you've had in your bank at least once.")
    t1[3].metric("Shop upgrades", f"{bought} / {total}", help=f"{can} you can buy right now. See Shop upgrades.")
    t2 = st.columns(4)
    sk, row = d["top"]
    t2[0].metric("Most trained", f"{SKILL_EMOJI.get(sk, '')} {sk}", help=f"Level {row['level']}, {short(row['xp'])} XP.")
    t2[1].metric("Pets found", f"{c['pets']['have']} / {c['pets']['total']}")
    rk = d["rank"]
    t2[2].metric("Closest guild rank", f"{rk['points_to_go']} pts" if rk else "All done",
                 help=f"To {rk['rank']} ({rk['skill']})" if rk else None)
    t2[3].metric("Total XP", short(d["total_xp"]))
    st.caption((f"Closest Mastery Guild rank: **{rk['points_to_go']} point{'s' if rk['points_to_go'] != 1 else ''}** "
                f"to {rk['rank']}. " if rk else "") + f"Shop: **{can}** upgrades you can buy right now.")

    # ---------------- 3. Next level-ups ----------------
    with st.container(border=True):
        st.markdown("##### ⬆️ Next level-ups")
        cols = st.columns(2)
        for i, n in enumerate(d["next"]):
            col = cols[i % 2]
            if col.button(f"{SKILL_EMOJI.get(n['skill'], '')} {n['skill']} {n['level']} → {n['level'] + 1} · "
                          f"{hrs_text(n['hrs'])}", key=f"dash_lvl_{n['skill']}", width="stretch"):
                open_skill(n["skill"])
            col.caption(n["how"])
    st.caption("💡 Press **Ctrl+K** anywhere to jump to the search box.")
