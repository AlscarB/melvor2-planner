"""
skill_page.py - the page for ONE skill (Woodcutting, Fishing, Thieving...).

Home.py registers one page per skill that calls render("Fishing") etc, so
every skill has its own address (e.g. /fishing) but they all share this code:
fix something once and every skill gets it, and a new skill added in a game
update gets a page automatically.

What's on it:
  - a header like the game's: level, XP bar, XP to next level and how long
    that takes at your best rate
  - "Level to": hours to reach a target level, using the best action at each
    level as better ones unlock
  - the game's own areas / categories as tabs, then the ranked table
  - skill extras: Farming setup, Agility training grounds and technique targets
"""
import re

import pandas as pd
import streamlit as st

from common import (setup_page, sidebar_status, game_data, rates, profile, icon, need_save_note,
                    farm_setup_box, SKILL_EMOJI, art_on, unlock_link)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner.bonus_engine import technique_targets, technique_overview, technique_route, TECHNIQUE_CAP
from planner.drop_time import fmt_hours
from planner.save_reader import _XP_TABLE      # _XP_TABLE[n] = total XP needed for level n+1


def mark_used_up(gd, all_rates):
    """Flag actions that need a toolbelt item they use up (Golden Fallen Star
    eats a Sightings Log per hit, chests eat Lockpicks). The shop doesn't sell
    those items, so like boss-drop recipes they can't be kept up for an hour:
    limited() treats them like boss-drop recipes. The flag is a separate
    key, so other pages reading the same cached rows aren't affected."""
    from planner.money import used_up_tools
    raws = {a["action_id"]: a["raw"] for a in gd.actions}
    for r in all_rates:
        if "_used_up" not in r:
            r["_used_up"] = bool(used_up_tools(gd, raws.get(r["action_id"]) or {}, r))
    return all_rates


def limited(r):
    """Can't be kept up for an hour: needs a boss drop / one-off item, or uses up a tool."""
    return r["has_limited_input"] or r.get("_used_up", False)


def xp_for(level):
    """Total XP needed to reach a level (level 1 = 0 XP)."""
    return _XP_TABLE[max(0, min(level, 99) - 1)]


def _level_only(r, skill):
    """True if this action is only blocked by your level in this skill
    (so it'll open up as you level), not by a quest, item or another skill."""
    if r["unlock"] in ("ok", "equip"):
        return True
    return all(re.fullmatch(rf"{skill} level \d+", m) for m in r["missing"])


def _technique_section(gd):
    """Techniques overview + the fastest route to a target level for one of them.
    Maths: planner/bonus_engine.py technique_route / technique_overview."""
    from common import rank_overrides
    prof = profile()
    st.subheader("Techniques")
    st.caption("Techniques are mini-skills that cap at level 40. Only the five training grounds give technique "
               "XP: each lap gives the path's main technique (the one most of its obstacles use) the full amount "
               "and any other technique on it a quarter. Higher levels mean fewer fails, so the fastest course "
               "changes as you level. Times use your bonuses and your Agility level now.")
    key = ("_tech_ov", id(prof), tuple(sorted(rank_overrides().items())))
    if st.session_state.get("_tech_ov_key") != key:
        st.session_state["_tech_ov"] = technique_overview(gd, prof, rank_overrides())
        st.session_state["_tech_ov_key"] = key
    ov = st.session_state["_tech_ov"]

    def hint_text(o):
        h = o["hint"]
        if not h:
            return ""
        names = " / ".join(sorted({n.split(" (")[0] for n in h["courses"]}))
        return f"Agility {h['agility']}: {fmt_hours(h['hours'])} ({names})"

    rows = []
    for o in ov:
        r = o["route"]
        if o["level"] >= TECHNIQUE_CAP:
            time_to = "Maxed"
        elif r and r["hours"]:
            time_to = fmt_hours(r["hours"])
        else:
            time_to = "No course yet"
        rows.append({"Technique": o["technique"], "Level": o["level"], f"Time to {TECHNIQUE_CAP}": time_to,
                     "Its bonus": o["bonus"].replace(" instead of restarting", ""),
                     "Bonus on": f"{o['bonus_on']} / {o['obstacles']}" if o["obstacles"] else "-",
                     "Faster once you reach": hint_text(o)})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Its bonus": st.column_config.TextColumn(width="medium", help="Turns on for an obstacle once your technique "
                                                 "level is at least that obstacle's difficulty."),
        "Bonus on": st.column_config.TextColumn(help="Obstacles of this technique (on courses you can run) "
                                                "that already get its bonus."),
        "Faster once you reach": st.column_config.TextColumn(width="large", help="The first Agility level that "
                                                             "opens a course which would cut this time by 10% or more."),
    })

    # ---- Route for one technique
    st.markdown("**Fastest route**")
    names = [o["technique"] for o in ov]
    c1, c2 = st.columns([3, 2])
    tech = c1.pills("Technique", names, default=names[0], key="tech_route_pick") or names[0]
    o = next(x for x in ov if x["technique"] == tech)
    if o["level"] >= TECHNIQUE_CAP:
        st.success(f"{tech} is maxed at {TECHNIQUE_CAP}.")
        return
    target = c2.slider("To level", o["level"] + 1, TECHNIQUE_CAP, TECHNIQUE_CAP, key=f"tech_route_to_{tech}")
    route = (o["route"] if target == TECHNIQUE_CAP else
             technique_route(gd, prof, tech, target, rank_overrides()))
    if not route or not route["steps"]:
        h = o["hint"]
        st.info(f"No course you can run gives {tech} XP yet."
                + (f" {', '.join(h['courses'])} opens at Agility {h['agility']}." if h else ""))
        return
    steps = route["steps"]
    table = pd.DataFrame([{
        "Levels": f"{s_['from']} → {s_['to']}", "Course": s_["name"],
        "Technique XP/hr": (f"{s_['xp_hr']:,}" if s_["xp_hr"] == s_["xp_hr_end"]
                            else f"{s_['xp_hr']:,} → {s_['xp_hr_end']:,}"),
        "Time": fmt_hours(s_["hours"]),
    } for s_ in steps])
    ev = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      key=f"tech_route_tbl_{tech}", column_config={
                          "Technique XP/hr": st.column_config.TextColumn(
                              help="Goes up within a stage as fewer obstacles fail."),
                      })
    total = route["hours"]
    msg = (f"**{tech} {route['start']} → {target}: {fmt_hours(total)}** of training."
           if total else f"Only part of the way: no course you can run gets {tech} past level {steps[-1]['to']}.")
    h = o["hint"] if target == TECHNIQUE_CAP else None
    if h and total:
        msg += (f" At Agility {h['agility']}, {' / '.join(h['courses'])} would make it {fmt_hours(h['hours'])}"
                f" ({1 - h['hours'] / total:.0%} less).")
    st.markdown(msg)
    st.caption("Click a row to open that course on Action detail. Your other techniques are kept where they are, "
               "though they also get a little XP from the quarter share.")
    picked = ev.selection.rows if ev and ev.selection else []
    memo = f"_tech_route_last_{tech}"
    if picked and st.session_state.get(memo) != picked[0]:
        st.session_state[memo] = picked[0]
        st.session_state["detail_action"] = steps[picked[0]]["action_id"]
        st.switch_page("views/2_Action_detail.py")
    elif not picked:
        st.session_state.pop(memo, None)


def level_plan(skill_rows, skill, xp_now, target, gathering_only=False):
    """Hours from your XP now to a target level, training the fastest action
    open at each level (new ones unlock as you go). Uses today's bonuses, so
    it's a guide, not exact. Returns (hours, [(from level, to level, action, xp/hr)])."""
    usable = [r for r in skill_rows if _level_only(r, skill) and not limited(r)
              and r["xp_hr"] > 0 and not (gathering_only and r["inputs"])]
    hours, steps, xp = 0.0, [], xp_now
    goal = xp_for(target)
    while xp < goal:
        level = next(l for l in range(1, 100) if xp_for(l + 1) > xp) if xp < xp_for(99) else 99
        best = max((r for r in usable if (r["level_req"] or 1) <= level), key=lambda r: r["xp_hr"], default=None)
        if best is None:
            return None, steps
        # Train it until the next action that beats it unlocks (or the goal)
        better = sorted({r["level_req"] for r in usable if (r["level_req"] or 1) > level and r["xp_hr"] > best["xp_hr"]})
        stop_xp = min(goal, xp_for(better[0])) if better else goal
        hours += (stop_xp - xp) / best["xp_hr"]
        to_level = next((l for l in range(level, 100) if xp_for(l + 1) > stop_xp), 99) if stop_xp < xp_for(99) else 99
        if steps and steps[-1][2] == best["name"]:
            steps[-1] = (steps[-1][0], to_level, best["name"], best["xp_hr"])
        else:
            steps.append((level, to_level, best["name"], best["xp_hr"]))
        xp = stop_xp
    return hours, steps


def _hrs(h):
    if h is None:
        return "-"
    if h < 1 / 60:
        return "under 1 min"
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:.1f} hrs" if h < 48 else f"{h / 24:.1f} days")


def header(skill, skill_rows):
    """Level, XP bar, XP to next level and time at your best rate."""
    prof = profile()
    if art_on():                      # the game's skill icon instead of the emoji
        st.markdown(f'<h1 style="display:flex;align-items:center;gap:12px"><img src="{icon(skill, skill)}" '
                    f'height="48">{skill}</h1>', unsafe_allow_html=True)
    else:
        st.title(f"{SKILL_EMOJI.get(skill, '')} {skill}")
    unlock_link(skill)
    need_save_note()
    me = (prof or {}).get("skills", {}).get(skill)
    best = max((r for r in skill_rows if r["unlock"] in ("ok", "equip") and not limited(r)),
               key=lambda r: r["xp_hr"], default=None)
    if not me:
        return None, best
    lvl, xp = me["level"], me["xp"]
    c = st.columns(4)
    c[0].metric("Level", f"{lvl} / 99")
    if lvl < 99:
        lo, hi = xp_for(lvl), xp_for(lvl + 1)
        c[1].metric("XP to next level", f"{hi - xp:,.0f}")
        c[2].metric("Time to next level", _hrs((hi - xp) / best["xp_hr"]) if best else "-",
                    help="At your best repeatable action right now" + (f": {best['name']}" if best else ""))
        st.progress(max(0.0, min(1.0, (xp - lo) / (hi - lo))), text=f"{xp:,.0f} / {hi:,.0f} XP")
    else:
        c[1].metric("XP", f"{xp:,.0f}")
    c[3].metric("Best XP/hr now", f"{best['xp_hr']:,.0f}" if best else "-", help=best["name"] if best else None)
    return me, best


def level_to(skill, skill_rows, me):
    """The "Level to" box."""
    if not me or me["level"] >= 99 or skill == "Farming":
        if skill == "Farming" and me:
            st.caption("Farming XP depends on how many plots you run, so there's no Level to box here. "
                       "Rates below are per plot.")
        return
    with st.expander("⏱️ Level to...", expanded=False):
        a, b = st.columns([1, 2])
        target = a.number_input("Target level", me["level"] + 1, 99, 99, key=f"target_{skill}")
        gather = b.toggle("Only actions with no ingredients", value=False, key=f"gather_{skill}",
                          help="On: only things you can do without buying or making materials first.")
        hours, steps = level_plan(skill_rows, skill, me["xp"], target, gather)
        if hours is None:
            st.info("There isn't a repeatable action to get you all the way there yet "
                    "(something besides your level is blocking the next ones).")
        else:
            st.metric(f"Level {me['level']} → {target}", _hrs(hours))
        from pins_ui import pin_button
        pin_button("level", skill, key=f"pin_lvl_{skill}", extra={"target": int(target)},
                   label=f"📌 Pin 'level {target}' to To-do")
        if steps:
            st.dataframe(pd.DataFrame([{"Levels": f"{a_} → {b_}", "Train": n, "XP/hr": round(x)}
                                       for a_, b_, n, x in steps]), hide_index=True, width="stretch")
        st.caption("Uses your bonuses today, so later levels may go a bit faster (mastery, new gear). "
                   "Only counts actions that just need levels, not quests or rare drops.")


def _panel_last(skill):
    """The floating Equipment Loadout panel (like the game's). Drawn LAST: it
    floats on the right through CSS, so where it's drawn doesn't change where it
    shows, and the rest of the page appears straight away while its "Trying every
    item..." search runs."""
    from loadout_ui import loadout_panel
    loadout_panel(skill)


def render(skill):
    setup_page(skill, SKILL_EMOJI.get(skill, "📈"), skill=skill)
    gd, _ = game_data()
    all_rates = mark_used_up(gd, rates())
    me, _best = header(skill, [r for r in all_rates if r["skill"] == skill])
    level_to(skill, [r for r in all_rates if r["skill"] == skill], me)
    if skill == "Farming":
        farm_setup_box()
    # "How it works" pictures for this skill's mechanics (app/visualisers.py)
    import visualisers as viz
    _hiw = viz.for_skill(skill)
    if _hiw:
        with st.expander("🔍 How it works: " + ", ".join(viz.VISUALISERS[k]["title"].split(" ", 1)[1] for k in _hiw)):
            viz.show(_hiw, key=f"hiw_{skill}", skill=skill)
    if skill == "Hunting":
        from hunt_ui import hunt_target_box
        hunt_target_box([r for r in all_rates if r["skill"] == skill])

    rank_options = ["Fastest XP", "Most GP", "Cheapest XP (XP per GP spent)"]
    if skill == "Agility":
        rank_options.append("Fastest technique XP")
    sort_by = st.radio(
        "Rank by", rank_options, horizontal=True,
        help="Cheapest XP only lists actions that cost money, ranked by how much XP each GP buys. "
             "Fastest technique XP (Agility) ranks by XP for the course's main technique.")

    # Agility only: which training ground each path belongs to (Climbing Grounds etc.)
    raw_by_id = {a["action_id"]: a["raw"] for a in gd.actions}


    def ground(r):
        raw = raw_by_id.get(r["action_id"], {})
        return raw.get("LocationName") or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", r["category"] or "")


    def tech_xp(r):
        """XP per hour for the course's main technique (0 if it gives none)."""
        main = r["extra"].get("main_technique")
        return r["extra"].get(f"{main}_xp_per_hr", 0) if main else 0


    def group_of(r):
        """The game's own grouping for a skill's actions: Fishing areas, Crafting
        categories, Thieving districts, Agility training grounds..."""
        if skill == "Agility":
            return ground(r)
        c = r["category"] or "Other"
        return gd.category_names.get(c) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", c)


    # ---- Sub-sections (the game's areas / categories) -----------------------
    skill_rows_all = [r for r in all_rates if r["skill"] == skill]
    groups = {}
    for r in skill_rows_all:
        groups.setdefault(group_of(r), []).append(r)
    # Same order as the game: lowest level first
    order = sorted(groups, key=lambda g: (min(r["level_req"] or 0 for r in groups[g]), g))
    ground_pick = "All"
    if len(order) > 1:
        has_save = profile() is not None

        def group_label(g):
            if g == "All":
                return "All"
            if not has_save:
                return g
            rows_g = groups[g]
            return f"{g} ({sum(r['unlock'] in ('ok', 'equip') for r in rows_g)}/{len(rows_g)})"
        ground_pick = st.segmented_control(
            "Area / category", ["All"] + order, default="All", format_func=group_label,
            key=f"group_{skill}", help="The game's own groups for this skill. The numbers are how many "
                                       "you've unlocked out of the total.") or "All"

    f1, f2 = st.columns(2)
    only_can_do = f1.toggle("Only what I can do now", value=profile() is not None, disabled=profile() is None,
                            help="Hides anything you haven't unlocked: level, Agility courses, shop upgrades, "
                                 "Astrology nodes, guild ranks... Actions that only need an item from your bank "
                                 "equipped to your toolbelt are kept (marked in Needs).")
    hide_limited = f2.toggle("Hide recipes needing boss drops / one-off items", value=True,
                             help="Some recipes need ingredients no skill can make (boss drops, quest items). "
                                  "They can look amazing on paper but you can't repeat them for an hour.")

    # ---- Build the table ---------------------------------------------------
    rows = list(skill_rows_all)
    if ground_pick != "All":
        rows = [r for r in rows if group_of(r) == ground_pick]
    if only_can_do:
        rows = [r for r in rows if r["unlock"] in ("ok", "equip")]
    if hide_limited:
        rows = [r for r in rows if not limited(r)]
    if sort_by.startswith("Fastest"):
        rows.sort(key=lambda r: -r["xp_hr"])
    elif sort_by.startswith("Most"):
        rows.sort(key=lambda r: -r["gp_hr"])
    elif sort_by.startswith("Fastest technique"):
        rows.sort(key=lambda r: -tech_xp(r))
    else:
        rows = [r for r in rows if r["xp_per_gp"]]
        rows.sort(key=lambda r: -r["xp_per_gp"])

    if not rows:
        st.warning("Nothing matches those filters.")
        sidebar_status()          # skill list first, then the panel (it can take a few seconds)
        _panel_last(skill)
        st.stop()

    table = pd.DataFrame([{
        "": icon(r["name"], r["skill"]),
        "Action": r["name"],
        "Level": r["level_req"],
        "XP/hr": r["xp_hr"],
        "Base XP/hr": r["base_xp_hr"],
        "GP/hr": r["gp_hr"],
        "Success": round(r["success_chance"] * 100),
        "Needs": ", ".join(r["missing_short"]),
        "Notes": r["note"] or "",
    } for r in rows])

    # Agility: training ground, main technique and its XP per hour
    if skill == "Agility":
        table.insert(3, "Grounds", [ground(r) for r in rows])
        table.insert(5, "Technique", [r["extra"].get("main_technique") or "-" for r in rows])
        table.insert(6, "Technique XP/hr", [tech_xp(r) for r in rows])

    # Farming: harvest per plot after pests/disease, and protection vs value
    # (the game shows these as e.g. "4 / 19" on each plot)
    if skill == "Farming":
        table.insert(3, "Harvest", [r["extra"].get("harvest") for r in rows])
        table.insert(4, "Lost", [round(r["extra"].get("loss", 0) * 100) for r in rows])
        table.insert(5, "Pests", [r["extra"].get("pest", "") for r in rows])
        table.insert(6, "Disease", [r["extra"].get("disease", "") for r in rows])

    # XP per GP only means something for actions that cost money, so only show it
    # when ranking by it (otherwise the column would be mostly empty)
    if sort_by.startswith("Cheapest"):
        table.insert(6, "XP per GP", [r["xp_per_gp"] for r in rows])

    st.caption(f"{len(rows)} actions. GP values use bank sell prices: items made minus items used, plus coins. "
               "Click a row for the full breakdown.")
    event = st.dataframe(
        table, hide_index=True, width="stretch", height=560,
        on_select="rerun", selection_mode="single-row",
        column_config={
            "": st.column_config.ImageColumn(width="small"),
            "XP/hr": st.column_config.NumberColumn(format="localized"),
            "Base XP/hr": st.column_config.NumberColumn(format="localized",
                                                        help="No bonuses and full success chance (Agility: technique levels maxed)"),
            "GP/hr": st.column_config.NumberColumn(format="localized"),
            "Technique XP/hr": st.column_config.NumberColumn(
                format="localized", help="XP for the course's main technique. Other techniques in the "
                                         "course get a quarter of this (see Action detail)."),
            "XP per GP": st.column_config.NumberColumn(format="%.3f"),
            "Harvest": st.column_config.NumberColumn(help="Per plot, after compost and other bonuses and "
                                                     "after pests/disease (before the doubling chance)."),
            "Lost": st.column_config.NumberColumn(format="%d%%", help="Harvest lost to pests and disease."),
            "Pests": st.column_config.TextColumn(help="Your protection / the crop's pest value, like the game shows."),
            "Disease": st.column_config.TextColumn(help="Your protection / the crop's disease value."),
            "Success": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100,
                                                      help="Cooking/Thieving: success at your level. Agility: laps "
                                                           "with no restart. Hunting: chance to trap on the first try."),
            "Needs": st.column_config.TextColumn(width="medium",
                                                 help="What you still need. Full wording is listed under the table."),
        },
    )

    # Streamlit tables can't show a tooltip on a single cell, so the full
    # sentences for anything blocked go in a list under the table instead
    blocked = [r for r in rows if r["missing"]]
    if blocked:
        with st.expander(f"What's blocking {len(blocked)} of these", expanded=False):
            for r in blocked:
                st.markdown(f"**{r['name']}**: " + "; ".join(r["missing"]))

    # ---- Agility: levelling your techniques ------------------------------------
    if skill == "Agility" and profile():
        _technique_section(gd)

    # ---- Agility: what each technique level opens up ---------------------------
    if skill == "Agility" and profile():
        st.subheader("Technique targets")
        st.caption("Obstacles hit 100% success once your technique level is 1 above their difficulty, "
                   "so these are the levels worth aiming for. Techniques cap at level 40. "
                   "Time = XP still needed / your best technique XP rate right now.")
        t_rows = []
        for t in technique_targets(gd, profile(), all_rates):
            nxt = t["steps"][0] if t["steps"] else None
            if nxt and nxt["hours"] is not None:
                when = f"{nxt['hours'] * 60:.0f} min" if nxt["hours"] < 1 else f"{nxt['hours']:.1f} hrs"
            else:
                when = "-" if not nxt else "no course to train it yet"
            # Short cell: paths you can run now, then a count of locked ones
            if nxt:
                open_now = [o for o in nxt["opens"] if not o.endswith("(locked)")]
                n_locked = len(nxt["opens"]) - len(open_now)
                cell = ", ".join(open_now) or "Only locked paths"
                if open_now and n_locked:
                    cell += f" +{n_locked} locked"
            t_rows.append({
                "Technique": t["technique"], "Level": t["level"],
                "Best place to train": f"{t['best_name']} ({t['best_xp_hr']:,}/hr)" if t["best_name"] else "Not unlocked",
                "Next target": f"Level {nxt['level']}" if nxt else "All 100% (or capped)",
                "Gets to 100%": cell if nxt else "",
                "Time": when,
            })
            t_rows[-1]["_steps"] = t["steps"]
        st.dataframe(pd.DataFrame(t_rows).drop(columns="_steps"), hide_index=True, width="stretch",
                     column_config={"Gets to 100%": st.column_config.TextColumn(width="large")})
        # Full list (table cells can't show long text on hover)
        with st.expander("Every target level, and the paths each one gets to 100%"):
            for t in t_rows:
                if not t["_steps"]:
                    continue
                st.markdown(f"**{t['Technique']}** (level {t['Level']})")
                for s_ in t["_steps"]:
                    hrs = s_["hours"]
                    when = "" if hrs is None else (f", ~{hrs * 60:.0f} min" if hrs < 1 else f", ~{hrs:.1f} hrs")
                    st.markdown(f"- Level {s_['level']} ({s_['xp_left']:,.0f} XP{when}): " + ", ".join(s_["opens"]))

    # Clicking a row opens that action on the detail page
    picked = event.selection.rows if event and event.selection else []
    if picked:
        st.session_state["detail_action"] = rows[picked[0]]["action_id"]
        st.switch_page("views/2_Action_detail.py")

    sidebar_status()              # skill list first, then the panel (it can take a few seconds)
    _panel_last(skill)
