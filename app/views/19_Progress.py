"""
Progress - the game's Completion Log worked out from your save, laid out like
the game's screen (overall ring on the left, category list, detail on the
right), plus a "Fastest % gains" view the game doesn't have.

All the maths is in planner/progress.py. This file only draws it.
"""
import pandas as pd
import streamlit as st

from common import page_title, guide_link
from common import (setup_page, sidebar_status, game_data, rates, profile, item_sources,
                    open_skill, SKILL_EMOJI)
from skill_page import mark_used_up, limited, _hrs
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import progress as pg, quests as qu, pets as pe

setup_page("Progress", "🏆")
gd, _ = game_data()
prof = profile()
page_title("Progress", "🏆", art="Icons/CompletionLog")
guide_link("completion_log", "How the Completion Log works")

if not prof:
    st.info("Progress needs your save: load it on the Home page. It works out the game's "
            "**Completion Log** (overall %, Skill Levels, Mastery Guilds, Items, Monsters, Quests, Pets) "
            "and what would raise it fastest.")
    sidebar_status()
    st.stop()

# ---------------------------------------------------------------------
# Work everything out once per save (cached in the session)
# ---------------------------------------------------------------------
srcs, combat_note, enemies, _ = item_sources()
key = (id(prof), id(srcs))
if st.session_state.get("_prog_key") != key:
    # Your best XP/hr per skill: skilling from your rates, combat from your best safe enemy
    # (the same way the Pets page does it)
    best = {}
    for r in mark_used_up(gd, rates()):
        if r["unlock"] in ("ok", "equip") and not limited(r) and r["xp_hr"] > best.get(r["skill"], (0, ""))[0]:
            best[r["skill"]] = (r["xp_hr"], r["name"])
    for e in enemies or []:
        if e["unlocked"] and e["danger"] in ("Safe", "Needs food"):
            for sk, x in e["xp_hr"].items():
                if x > best.get(sk, (0, ""))[0]:
                    best[sk] = (x, e["name"])

    quests = [q for q in qu.quests(gd) if not q["hidden"]]
    q_status = {q["id"]: qu.status(q, prof, gd) for q in quests}
    done = sum(1 for s in q_status.values() if s[0] == "Done")
    overall, cats = pg.summary(gd, prof, done, len(quests))
    levels = pg.skill_cards(gd, prof, best)
    pets = [p for p in pe.pet_rows(gd, prof, best) if not p["master"]]
    items = pg.item_rows(gd, prof, srcs)
    monsters = pg.monster_rows(gd, prof, enemies)
    st.session_state["_prog"] = dict(
        overall=overall, cats=cats, levels=levels, pets=pets, items=items, monsters=monsters,
        quests=quests, q_status=q_status, guilds=pg.guild_cards(gd, prof),
        closest=pg.guild_closest(gd, prof, limit=25),
        gains=pg.fastest_gains(cats, levels, None, items, monsters, quests, pets, limit=12))
    st.session_state["_prog_key"] = key
P = st.session_state["_prog"]
cats = {c["key"]: c for c in P["cats"]}

# ---------------------------------------------------------------------
# Look: gold ring, gold bars and dark cards like the game's Completion Log
# ---------------------------------------------------------------------
st.markdown("""
<style>
  .pg-ring { display:flex; justify-content:center; margin: .3rem 0 1rem; }
  .pg-bar { height: 8px; background:#3a2f22; border-radius:4px; overflow:hidden; margin:.15rem 0 .55rem; }
  .pg-bar > div { height:100%; background:#f0c860; }
  .pg-card { border:1px solid #4a3a22; border-radius:6px; background:#211b14; padding:.5rem .65rem;
             margin-bottom:.5rem; min-height: 80px; }
  .pg-card .h { display:flex; justify-content:space-between; gap:.4rem; }
  .pg-card .t { font-weight:600; color:#eadfc8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .pg-card .n { color:#f0c860; font-weight:600; white-space:nowrap; }
  .pg-card .s { color:#a89878; font-size:.82rem; }
  .pg-done { border-color:#6b8f3a; }
  /* Category list: label on the left, count on the right, bar tucked under
     (same trick as the sidebar skill list: stretch Streamlit's label wrappers) */
  .st-key-pg_cats { gap: 0 !important; }
  .st-key-pg_cats [data-testid="stElementContainer"] { margin: 0 !important; }
  .st-key-pg_cats button { justify-content:flex-start !important; margin-top:.35rem; }
  .st-key-pg_cats button > div, .st-key-pg_cats button span,
  .st-key-pg_cats button [data-testid="stMarkdownContainer"] {
      justify-content:flex-start !important; text-align:left !important; width:100%; display:block; }
  .st-key-pg_cats button p { width:100%; display:flex; justify-content:space-between; gap:.5rem; }
  /* each button's progress is a gold strip along its bottom edge (set per button below) */
  .st-key-pg_cats button { background-repeat:no-repeat !important; background-position:left bottom !important;
                           padding-bottom:.55rem; }
</style>""", unsafe_allow_html=True)


def bar(frac):
    return f"<div class='pg-bar'><div style='width:{max(0, min(1, frac)) * 100:.1f}%'></div></div>"


def ring(pct):
    """The big overall % ring, drawn as an SVG circle with a gold arc."""
    r, c = 70, 2 * 3.14159 * 70
    return f"""<div class='pg-ring'><svg width='180' height='180' viewBox='0 0 180 180'>
      <circle cx='90' cy='90' r='{r}' fill='none' stroke='#3a2f22' stroke-width='14'/>
      <circle cx='90' cy='90' r='{r}' fill='none' stroke='#f0c860' stroke-width='14'
              stroke-dasharray='{c * pct / 100:.1f} {c:.1f}' transform='rotate(-90 90 90)' stroke-linecap='round'/>
      <text x='90' y='86' text-anchor='middle' fill='#f0c860' font-size='30' font-weight='700'>{pct:.2f}%</text>
      <text x='90' y='110' text-anchor='middle' fill='#a89878' font-size='13'>Completion</text>
    </svg></div>"""


def card(title, num, frac, sub="", done=False):
    return (f"<div class='pg-card{' pg-done' if done else ''}'><div class='h'><span class='t' title='{title}'>"
            f"{title}</span><span class='n'>{num}</span></div>{bar(frac)}<div class='s'>{sub}</div></div>")


def grid(cards, cols=4):
    """Cards in rows of `cols`."""
    for i in range(0, len(cards), cols):
        row = st.columns(cols)
        for col, html in zip(row, cards[i:i + cols]):
            col.markdown(html, unsafe_allow_html=True)


# ---------------------------------------------------------------------
# Left: ring + category list. Right: the picked category.
# ---------------------------------------------------------------------
# Gold progress strip on each category button
st.markdown("<style>" + "".join(
    f".st-key-pg_b_{c['key']} button {{ background-image: linear-gradient(#f0c860,#f0c860) !important;"
    f" background-size: {c['pct']:.1f}% 4px !important; }}" for c in P["cats"]) + "</style>",
    unsafe_allow_html=True)

left, right = st.columns([1, 2.6], gap="medium")
pick = st.session_state.setdefault("pg_pick", "gains")

with left:
    st.markdown(ring(P["overall"]), unsafe_allow_html=True)
    with st.container(key="pg_cats"):
        if st.button("⚡ Fastest % gains", key="pg_b_gains", width="stretch",
                     type="primary" if pick == "gains" else "secondary"):
            st.session_state["pg_pick"] = "gains"
            st.rerun()
        for c in P["cats"]:
            if st.button(f"{c['label']}  **{c['have']:,} / {c['total']:,}**", key=f"pg_b_{c['key']}",
                         width="stretch", type="primary" if pick == c["key"] else "secondary"):
                st.session_state["pg_pick"] = c["key"]
                st.rerun()
    st.caption("Overall is the plain average of the six categories, the same as the game's.")

with right:
    # ---------------- Fastest % gains ----------------
    if pick == "gains":
        st.subheader("⚡ Fastest % gains")
        st.caption("Every category counts as one sixth of your overall %, so one more of something is worth "
                   "very different amounts. Here's what each is worth right now:")
        st.markdown(" · ".join(f"{c['label']} +{c['unit_pct']:.3g}% each" for c in P["cats"]))

        st.markdown("**Quickest things to do, best % per hour first** (at most 3 of each kind)")
        rows = [{"Do": g["what"], "How": g["how"], "Counts for": g["category"],
                 "Adds": f"+{g['pct']:.3g}%", "Takes": _hrs(g["hrs"])} for g in P["gains"]]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("Pets show the time for a 50% chance, so they count as half a pet. Times use your best "
                   "rate for each, from your save.")

        # Shop buys: instant, just GP
        buys = [r for r in P["items"] if not r["found"] and r["kind"] == "shop"]
        if buys:
            with st.expander(f"🛒 {len(buys)} items you've never had that you can buy now "
                             f"(+{len(buys) * cats['items']['unit_pct']:.2f}% overall)"):
                st.caption("Buying counts: the Completion Log counts anything that's ever been in your bank.")
                st.dataframe(pd.DataFrame([{"Item": r["name"], "Shop": r["how"]} for r in buys]),
                             hide_index=True, width="stretch")
        # Quests you can do now: the biggest single jumps
        can = [q for q in P["quests"] if P["q_status"][q["id"]][0] in ("Can start", "In progress",
                                                                          "Rewards waiting")]
        if can:
            st.markdown(f"**Quests ready to work on**: each is worth **+{cats['quests']['unit_pct']:.2f}%**, "
                        "the biggest single jump on the list.")
            for q in can:
                stt, detail, _ = P["q_status"][q["id"]]
                st.markdown(f"- {q['name']}: {stt}{' (' + detail + ')' if detail else ''}")
            if st.button("Open Quests", key="pg_go_quests"):
                st.switch_page("views/9_Quests.py")

    # ---------------- Skill Levels ----------------
    elif pick == "levels":
        c = cats["levels"]
        st.subheader(f"Skill Levels: {c['have']:,} / {c['total']:,}")
        cards = []
        for s in P["levels"]:
            sub = "Maxed" if s["level"] >= 99 else (
                f"Next level in {_hrs(s['hrs'])} · {s['how']}" if s["hrs"] else "No rate yet")
            cards.append(card(f"{SKILL_EMOJI.get(s['skill'], '')} {s['skill']}", f"{s['level']} / 99",
                              s["level"] / 99, sub, done=s["level"] >= 99))
        grid(cards)
        sk = st.selectbox("Open a skill page", [s["skill"] for s in P["levels"]], index=None,
                          placeholder="Pick a skill", key="pg_open_skill")
        if sk:
            st.session_state.pop("pg_open_skill", None)
            open_skill(sk)

    # ---------------- Mastery Guilds ----------------
    elif pick == "guilds":
        c = cats["guilds"]
        st.subheader(f"Mastery Guilds: {c['have']:,} / {c['total']:,} points")
        st.caption("The game counts guild **points**, not tasks: Novice tasks are worth 1, Easy 2, Adept 3, "
                   "Intermediate 5, Hard 8 and Expert 12.")
        cards = [card(f"{SKILL_EMOJI.get(g['skill'], '')} {g['skill']}", f"{g['points']} / {g['total']}",
                      g["points"] / (g["total"] or 1),
                      g["rank"] + (f" · {g['unknown']} tasks we can't check" if g["unknown"] else ""),
                      done=g["points"] >= g["total"]) for g in P["guilds"]]
        grid(cards)
        unknown = sum(g["unknown"] for g in P["guilds"])
        if unknown:
            st.caption(f"{unknown} tasks aren't in the save in a way we can read yet, so your real count may "
                       "be a little higher.")
        st.markdown("**Closest unfinished tasks** (cheapest points to pick up)")
        st.dataframe(pd.DataFrame([{"Skill": g["skill"], "Task": g["task"], "Tier": g["tier"],
                                    "Points": g["points"], "Done": g["done"] * 100} for g in P["closest"]]),
                     hide_index=True, width="stretch",
                     column_config={"Done": st.column_config.ProgressColumn(format="%.0f%%", min_value=0,
                                                                            max_value=100)})

    # ---------------- Items ----------------
    elif pick == "items":
        c = cats["items"]
        st.subheader(f"Items: {c['have']:,} / {c['total']:,}")
        st.caption("An item counts once it's ever been in your bank, however you got it (buying included).")
        groups = {}
        for r in P["items"]:
            groups.setdefault(r["group"], []).append(r)
        order = sorted(groups, key=lambda g: (g == "No source yet", -sum(not r["found"] for r in groups[g])))
        grid([card(g, f"{sum(r['found'] for r in groups[g])} / {len(groups[g])}",
                   sum(r["found"] for r in groups[g]) / len(groups[g]),
                   f"{sum(not r['found'] for r in groups[g])} missing",
                   done=all(r["found"] for r in groups[g])) for g in order])

        st.markdown("**Still missing**")
        f1, f2 = st.columns([1, 1])
        grp = f1.selectbox("Where from", ["All"] + order, key="pg_item_grp")
        only_now = f2.toggle("Only ones I can get now", value=True, key="pg_item_now")
        miss = [r for r in P["items"] if not r["found"] and (grp == "All" or r["group"] == grp)
                and (not only_now or r["hrs"] is not None)]
        miss.sort(key=lambda r: (r["hrs"] is None, r["hrs"] or 0))
        df = pd.DataFrame([{"Item": r["name"], "From": r["group"], "Quickest way": r["how"],
                            "First one in (hrs)": round(r["hrs"], 2) if r["hrs"] is not None else None,
                            "Needs": r["locked"]} for r in miss])
        st.caption(f"{len(miss):,} items. Click a row to open it in the Item finder. Times include making "
                   "any inputs you don't have in the bank.")
        ev = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key="pg_items_df")
        if ev and ev.selection and ev.selection.rows:
            st.session_state["source_item"] = miss[ev.selection.rows[0]]["id"]
            st.switch_page("views/3_Item_finder.py")

    # ---------------- Monsters ----------------
    elif pick == "monsters":
        c = cats["monsters"]
        st.subheader(f"Monsters: {c['have']:,} / {c['total']:,}")
        st.caption("A monster counts after one kill.")
        areas = {}
        for r in P["monsters"]:
            areas.setdefault(r["where"], []).append(r)
        order = sorted(areas, key=lambda a: (a == "Quest or event only", a.startswith("Dungeon"), a))
        grid([card(a, f"{sum(r['kills'] > 0 for r in areas[a])} / {len(areas[a])}",
                   sum(r["kills"] > 0 for r in areas[a]) / len(areas[a]),
                   ", ".join(r["name"] for r in areas[a] if not r["kills"])[:90] or "All killed",
                   done=all(r["kills"] for r in areas[a])) for a in order])
        st.markdown("**Not killed yet**")
        miss = [r for r in P["monsters"] if not r["kills"]]
        miss.sort(key=lambda r: (not r["reachable"], r["hrs"] is None, r["hrs"] or 0))
        st.dataframe(pd.DataFrame([{
            "Monster": r["name"], "Where": r["where"],
            "Can reach": "Yes" if r["reachable"] else ("No" if r["reachable"] is False else "-"),
            "Danger": r["danger"], "First kill in": _hrs(r["hrs"]) if r["hrs"] else "-"} for r in miss]),
            hide_index=True, width="stretch")
        st.caption("Danger and kill times use your current gear (see Combat). " + (combat_note or ""))

    # ---------------- Quests ----------------
    elif pick == "quests":
        c = cats["quests"]
        st.subheader(f"Quests: {c['have']} / {c['total']}")
        cards = []
        for q in P["quests"]:
            stt, detail, _ = P["q_status"][q["id"]]
            steps = len(q["raw"].get("Steps") or []) or 1
            prog = ((prof.get("quest_progress") or {}).get(q["id"]) or {}).get("steps") or {}
            n = steps if stt == "Done" else sum(1 for s in prog.values() if (s or {}).get("state") == "Complete")
            cards.append(card(q["name"], f"{n} / {steps}", n / steps,
                              f"{q['category_name']} · {stt}{' · ' + detail if detail else ''}", done=stt == "Done"))
        grid(cards, cols=3)
        if st.button("Open Quests", key="pg_go_quests2"):
            st.switch_page("views/9_Quests.py")

    # ---------------- Pets ----------------
    elif pick == "pets":
        c = cats["pets"]
        st.subheader(f"Pets: {c['have']} / {c['total']}")
        cards = [card(f"{SKILL_EMOJI.get(p['skill'], '')} {p['name']}", "Found" if p["found"] else f"{p['odds']:.0%}",
                      1.0 if p["found"] else p["odds"],
                      p["skill"] + ("" if p["found"] else
                                    f" · 50% chance in {_hrs(p['hrs50'])}" if p.get("hrs50") else " · no rate yet"),
                      done=bool(p["found"])) for p in P["pets"]]
        grid(cards)
        st.caption("The % is your chance of having it by now from your XP so far. Each pet is worth "
                   f"+{c['unit_pct']:.2f}% overall.")
        if st.button("Open Pets", key="pg_go_pets"):
            st.switch_page("views/16_Pets.py")

sidebar_status()
