"""
Levelling path - the order to train skills in to get the most levels for
your time ("levelling en masse").

  1. Your goal: hours you have / a total level / every skill to at least N
  2. The plan: summary, total level over time, then blocks in order
  3. Run alongside: Farming plots and the Ranch level in the background
  4. Key unlocks along the way

The maths is in planner/levelling.py (greedy with a look-ahead: each block
trains whichever skill gives levels quickest, counting time to gather
ingredients, and staying on a skill unless another is clearly faster).
"""
import altair as alt
import pandas as pd
import streamlit as st

from common import page_title, guide_link
from common import (setup_page, sidebar_status, game_data, rates, profile, need_save_note, item_sources,
                    combat_data, combat_setup, farm_plot_counts, rank_overrides, open_skill, SKILL_EMOJI,
                    SKILL_GROUPS, _save_token)
from skill_page import mark_used_up
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import levelling as lv
from planner import money as mo
from planner.bonus_engine import my_ranch

setup_page("Levelling path", "🧭")
gd, _ = game_data()
page_title("Most efficient levelling path", "🧭", art="Icons/SkillIcon")
need_save_note()
prof = profile()
if not prof:
    st.info("This page plans from your current levels, so it needs your save. Load it on the Home page.")
    sidebar_status()
    st.stop()

all_rates = mark_used_up(gd, rates())
start_xp = {k: v["xp"] for k, v in prof["skills"].items()}
start_levels = {k: v["level"] for k, v in prof["skills"].items()}
total_now = sum(start_levels.values())
st.caption("Each block trains whichever skill gives you levels the quickest right now. Low levels are cheap, "
           "and it looks a few levels ahead so it doesn't miss a skill that's about to unlock a faster action. "
           "Processing skills count the time to gather their ingredients, and the gathering skills get that XP.")

# ---------------------------------------------------------------------
# Settings shared by both tabs
# ---------------------------------------------------------------------
possible = sorted({r["skill"] for r in all_rates} - lv.PASSIVE - {"Astrology"})
with st.expander("Settings (both tabs)"):
    c1, c2 = st.columns(2)
    include = c1.multiselect("Skills to level", possible, default=possible,
                             help="Drop any you don't want to train. Farming and Ranching run in the background. "
                                  "Astrology is only in the AFK plan.")
    gather_mode = c2.radio("Ingredients", ["Gather them myself", "Use my bank first, then gather"],
                           help="Processing skills (Fletching, Smithing, Herblore...) need materials. Gathering "
                                "them takes time but also levels the gathering skill.")
    with_combat = c2.toggle("Include combat skills", value=False,
                            help="Attack, Strength, Defence, Ranged and Magic, using your gear against the best "
                                 "Safe or Needs food enemy for each of your weapon's stances. Hitpoints comes along.")
use_bank = gather_mode.startswith("Use")


def active_tab():
    """Switch skills as often as it's worth it: most levels per hour."""
    st.header("1. Your goal")
    a, b = st.columns([2, 1])
    kind = a.radio("Goal", ["Most levels in the time I have", "Reach a total level", "Every skill to at least level"],
                   horizontal=True)
    if kind.startswith("Most"):
        goal = ("hours", b.number_input("Hours you have", 1, 2000, 20, step=5))
    elif kind.startswith("Reach"):
        goal = ("total", b.number_input("Total level", total_now + 1, 99 * len(start_levels), min(total_now + 50,
                                        99 * len(start_levels))))
    else:
        goal = ("floor", b.number_input("Level", 2, 99, 50))

    # ---------------------------------------------------------------------
    # Build the plan (combat candidates are slow, so they're kept per save)
    # ---------------------------------------------------------------------
    with st.spinner("Planning..."):
        sources, _, _, _ = item_sources()
        cands, _ = lv.candidates(all_rates, gd, sources, set(include), gather=True)
        if with_combat:
            cd = combat_data()
            setup, why = combat_setup(cd)
            if setup:
                key = ("lv_combat", _save_token(), str(setup["loadout"]))
                if st.session_state.get("_lv_combat_key") != key:
                    st.session_state["_lv_combat"] = lv.combat_candidates(cd, gd, prof, setup)
                    st.session_state["_lv_combat_key"] = key
                cands.update(st.session_state["_lv_combat"])
            else:
                st.warning(f"Combat skills left out: {why}")
        result = lv.plan(cands, start_xp, goal, prof.get("bank"), use_bank)

    blocks = result["blocks"]
    end_levels = {k: v for k, v in result["end_levels"].items()}
    for k, v in start_levels.items():
        end_levels.setdefault(k, v)
    total_end = sum(end_levels.values())

    # ---------------------------------------------------------------------
    # 2. The plan
    # ---------------------------------------------------------------------
    st.header("2. The plan")
    if not blocks:
        st.info("Nothing to train for that goal with these settings.")
        return


    c = st.columns(4)
    c[0].metric("Total level", f"{total_now:,} → {total_end:,}")
    c[1].metric("Levels gained", f"+{total_end - total_now}")
    c[2].metric("Time", hrs(result["hours"]))
    c[3].metric("Per hour", f"{(total_end - total_now) / result['hours']:.1f} levels" if result["hours"] else "-")
    if goal[0] != "hours" and result["timeline"][-1][1] < (goal[1] if goal[0] == "total" else 0):
        st.warning("The plan ran out of things to train before reaching the goal (everything left is locked "
                   "behind quests, items or skills you've left out).")

    tl = pd.DataFrame(result["timeline"], columns=["Hours played", "Total level"]).drop_duplicates("Hours played")
    # Start the y axis near your level (not 0) so the climb is visible
    st.altair_chart(alt.Chart(tl).mark_line(color="#f0c860", strokeWidth=2.5, interpolate="step-after").encode(
        x=alt.X("Hours played:Q"), y=alt.Y("Total level:Q", scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("Hours played:Q", format=".1f"), "Total level:Q"]).properties(height=260),
        width="stretch")

    st.subheader("Steps, in order")
    st.caption("Click a row to open that skill's page. **Also gives** is XP other skills get from gathering the "
               "ingredients (or Hitpoints from combat), which is why some skills level without their own block.")
    rows = []
    for i, b_ in enumerate(blocks, 1):
        others = sorted(b_["actions"].items(), key=lambda kv: -kv[1])
        train = others[0][0] + (f", then {', '.join(n for n, _ in others[1:3])}" if len(others) > 1 else "")
        extra = sorted(((k, v) for k, v in b_["other_xp"].items() if v >= 1 and k != b_["skill"]), key=lambda kv: -kv[1])
        grow = ", ".join(f"{(gd.items.get(k) or {}).get('name', k)} ×{v:.0f}" for k, v in b_["grow"].items() if v >= 0.5)
        rows.append({
            "#": i, "Starts at": hrs(b_["start_hr"]) if b_["start_hr"] else "now",
            "Skill": f"{SKILL_EMOJI.get(b_['skill'], '')} {b_['skill']}",
            "Levels": f"{b_['from']} → {b_['to']}", "Time": hrs(b_["hours"]), "Train": train,
            "Also gives": ", ".join(f"{k} {v:,.0f} XP" for k, v in extra[:3]) or "-",
            "Also grow (harvests)": grow or "-",
            "Shop GP": f"{b_['coins']:,.0f}" if b_["coins"] >= 1 else "-",
        })
    event = st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", on_select="rerun",
                         selection_mode="single-row",
                         column_config={"Train": st.column_config.TextColumn(width="large"),
                                        "Also gives": st.column_config.TextColumn(width="medium")})
    picked = event.selection.rows if event and event.selection else []
    if picked:
        open_skill(blocks[picked[0]]["skill"])

    # Every skill: before and after
    with st.expander("Every skill: before and after"):
        names = [s for g in SKILL_GROUPS.values() for s in g if s in start_levels]
        st.dataframe(pd.DataFrame([{"Skill": f"{SKILL_EMOJI.get(s, '')} {s}", "Now": start_levels[s],
                                    "After": end_levels.get(s, start_levels[s]),
                                    "Gained": end_levels.get(s, start_levels[s]) - start_levels[s]}
                                   for s in names]), hide_index=True, width="stretch")

    # ---------------------------------------------------------------------
    # 3. Run alongside
    # ---------------------------------------------------------------------
    st.header("3. Run alongside")
    st.caption(f"These run in the background while you do the plan ({hrs(result['hours'])}), so they're extra levels "
               "on top. Growing times here are separate from any herbs the plan asks you to grow.")
    plots = farm_plot_counts() or {}
    passive = mo.passive_rows(all_rates, my_ranch(gd, prof, rank_overrides()))
    farm_xp = sum(f["xp_hr"] * plots.get(cat, 0) for cat, f in
                  {c_: max((x for x in passive["farm"] if x["category"] == c_), key=lambda x: x["xp_hr"])
                   for c_ in {x["category"] for x in passive["farm"]}}.items())
    ranch_xp = (my_ranch(gd, prof, rank_overrides()).get("totals") or {}).get("xp_hr", 0)
    c = st.columns(2)
    for col, skill, xp_hr, how in [(c[0], "Farming", farm_xp, "your plots, each growing its best-XP crop"),
                                   (c[1], "Ranching", ranch_xp, "your animals as they are")]:
        if skill not in start_xp:
            continue
        a_, b2 = lv.passive_levels(start_xp[skill], xp_hr, result["hours"])
        col.metric(f"{SKILL_EMOJI[skill]} {skill}", f"{a_} → {b2}", f"{xp_hr:,.0f} XP/hr from {how}", delta_color="off")

    # ---------------------------------------------------------------------
    # 4. Key unlocks
    # ---------------------------------------------------------------------
    st.header("4. Key unlocks along the way")
    cross, jumps = lv.key_unlocks(all_rates, start_levels, end_levels, cands)
    a, b = st.columns(2)
    with a:
        st.subheader("Opens things in other skills")
        if cross:
            st.dataframe(pd.DataFrame(cross).rename(columns={"when": "At", "unlocks": "Unlocks"}).drop_duplicates(),
                         hide_index=True, width="stretch")
        else:
            st.caption("Nothing in other skills opens up during this plan.")
    with b:
        st.subheader("Big speed-ups")
        if jumps:
            st.dataframe(pd.DataFrame(jumps).rename(columns={"when": "At", "unlocks": "Faster with"}),
                         hide_index=True, width="stretch")
        else:
            st.caption("No skill gets 25%+ faster during this plan.")
    st.caption("Uses your bonuses today, so later levels may go a bit quicker (mastery, new gear, Astrology). "
               "Actions locked behind quests or rare items only count once you have them.")



def afk_tab():
    """Long sessions you set and leave: each one sets up the next."""
    from planner import afk
    st.caption("For when you set something running and walk away (overnight, at work). Each session is one "
               "action. Gathering runs the whole time; processing runs until the session ends or your "
               "materials run out, like the game's \"until depleted\" timer. Each session is picked by also "
               "checking what it sets up for the next one, so gather → process chains appear.")
    a, b = st.columns(2)
    session = a.number_input("How long you leave it (hours)", 1, afk.OFFLINE_CAP_HRS, 8,
                             help="The game keeps going for up to 24 hours offline (more with offline-time "
                                  "bonuses). 8 hours suits overnight; 2 suits checking in between other things.")
    count = b.number_input("How many sessions", 1, 21, 7, help="e.g. 7 = a week of overnights.")
    afk_skills = set(include) | {"Astrology"}
    with st.spinner("Planning your sessions (this one takes a few seconds)..."):
        sources, _, _, _ = item_sources()
        key = (_save_token(), session, count, tuple(sorted(afk_skills)))
        if st.session_state.get("_afk_key") != key:
            opts = afk.options(all_rates, gd, sources, afk_skills)
            st.session_state["_afk"] = afk.plan(opts, start_xp, prof.get("bank"),
                                                prof.get("wallet", {}).get("GoldPieces", 0), session, count, gd)
            st.session_state["_afk_key"] = key
        res = st.session_state["_afk"]
    sessions = res["sessions"]
    if not sessions:
        st.info("Nothing to set running with these settings.")
        return
    end_levels = {k: lv.level_of(v) for k, v in res["end_xp"].items()}
    gained = sum(end_levels.get(k, v) - v for k, v in start_levels.items())
    busy = sum(x["busy"] for x in sessions)
    c = st.columns(3)
    c[0].metric("Total level", f"{total_now:,} → {total_now + gained:,}")
    c[1].metric("Levels gained", f"+{gained}", f"over {len(sessions)} sessions", delta_color="off")
    c[2].metric("Time actually busy", f"{busy:.0f} of {len(sessions) * session} hrs",
                help="A processing session stops when its materials run out and the rest of it is idle. "
                     "Shorter sessions waste less.")

    name = lambda i: (gd.items.get(i) or {}).get("name", i)            # noqa: E731
    for x in sessions:
        with st.container(border=True):
            top, btn = st.columns([5, 1])
            idle = f", then idle {hrs(x['idle'])}" if x["idle"] >= 0.1 else ""
            top.markdown(f"**Session {x['n']} · {SKILL_EMOJI.get(x['skill'], '')} {x['skill']}** · "
                         f"{hrs(x['busy'])}{idle}")
            if btn.button("Open skill", key=f"afk_open_{x['n']}"):
                open_skill(x["skill"])
            levels = f"{x['skill']} **{x['from']} → {x['to']}**" if x["to"] > x["from"] else \
                f"{x['skill']} stays {x['from']} (progress toward {x['from'] + 1})"
            st.markdown(f"**{x['action']}**. {levels}.")
            if x["why"]:
                st.markdown("Why: " + "; ".join(x["why"]) + ".")
            used = ", ".join(f"{q:,.0f} {name(i)}" for i, q in x["used"].items() if q >= 1)
            made = ", ".join(f"{q:,.0f} {name(i)}" for i, q in sorted(x["made"].items(), key=lambda kv: -kv[1])[:4]
                             if q >= 1)
            # Uses in dark red, Banks in dark green (shades picked to stay readable on the dark background)
            parts = []
            if used:
                parts.append(f'<span style="color:#c0504d">Uses {used}.</span>')
            if made:
                parts.append(f'<span style="color:#4c9a52">Banks {made}.</span>')
            if parts:
                st.markdown(f'<div style="font-size:.875rem">{" ".join(parts)}</div>', unsafe_allow_html=True)
    st.caption("Uses your bonuses today. Combat isn't in the AFK plan yet (it needs food and Safe enemies). "
               "Farming and Ranching keep going in the background on top of this.")


def hrs(h):
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:.1f} hrs" if h < 48 else f"{h / 24:.1f} days")


# Only the chosen view runs (tabs would run both on every click, and AFK takes a few seconds)
mode = st.segmented_control("Plan for", ["⚡ Active: most levels per hour", "💤 AFK: set it and leave it"],
                            default="⚡ Active: most levels per hour", key="lv_mode") or "⚡ Active: most levels per hour"
if mode.startswith("⚡"):
    active_tab()
else:
    guide_link("offline_afk", "How offline and AFK work", key="gl_afk")
    afk_tab()

sidebar_status()
