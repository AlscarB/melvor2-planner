"""
quests.py - everything behind the Quests page.

Game data (Objects/Quest in MelvorBase.json):
  Quest -> Steps (done in order) -> TasksInOrder -> each task has
      Goals           things to do: kill X, gain items, cut a tree...
                      each with MaxProgress (how many)
      Costs           items / currency to hand over
      ConditionGoals  things to reach: a technique level, Astrology nodes
  plus Requirements (to start it), VisualOnlyRecommendedRequirements
  (recommended levels), VisualOnlyRequiredRequirements (custom text like
  "must be able to beat a level 1 enemy with Ranged") and Rewards.

The save (parse_quest_progress in save_reader.py) has, per quest, the
state and every step / task / goal: progress, complete, costs handed in.

This file turns both into plain rows for the page:
  quest_list()     one row per quest with its status
  quest_detail()   requirements, steps, tasks with progress and a "how to"
                   for each, time left, rewards and what it unlocks
"""
import json

from planner.bonus_engine import check_requirements, condition_met
from planner.mechanics import strip

DONE = ("Completed", "Claimed")
# Goal types that are "do this skill action N times" -> the skill to look in
ACTION_GOALS = {
    "WoodcuttingCutTree": "Woodcutting", "MiningMineRock": "Mining",
    "FiremakingBurnRecipe": "Firemaking", "ThievingPickpocketTarget": "Thieving",
    "HuntingTrapAnimal": "Hunting", "FarmingPlantRecipe": "Farming",
}


def _name(gd, ref):
    """Display name for any game reference (item, enemy, action, quest...)."""
    i = strip(ref) if ref else ""
    if i in gd.items:
        return gd.items[i]["name"]
    for kind in ("Enemy", "Dungeon", "CombatArea", "Quest"):
        raw = gd.combat.get(kind, {}).get(i)
        if raw:
            d = raw.get("DisplayName")
            return d if isinstance(d, str) else (d or {}).get("Text", i) if isinstance(d, dict) else i
    for a in gd.actions:
        if a["game_id"] == i:
            return a["name"]
    return i


def quests(gd):
    """All quests in game order, with their category's display name."""
    cats = {cid: raw.get("DisplayName") or cid for cid, raw in gd.combat.get("QuestCategory", {}).items()}
    out = []
    for qid, raw in gd.combat.get("Quest", {}).items():
        out.append({"id": qid, "name": raw.get("DisplayName") or qid, "raw": raw,
                    "category": strip(raw.get("Category")),
                    "category_name": cats.get(strip(raw.get("Category")), strip(raw.get("Category"))),
                    "hidden": bool(raw.get("IgnoreCompletion")) or _placeholder(raw)})
    return out


def _placeholder(raw):
    """True for quests that are only filler in this game version. In
    0.11.9 every side quest is 'hand in 1 Normal Log and 1 Oak Log' for
    69 GP: no real goals, only those two logs, and exactly 69 GP. Once a
    patch gives them real content this stops matching and they show up."""
    rw = raw.get("Rewards") or {}
    cur = (rw.get("Currencies") or []) + (rw.get("Currency") or [])
    if rw.get("Items") or len(cur) != 1 or cur[0]["Quantity"] != 69:
        return False
    for st in raw.get("Steps", []):
        for t in st.get("TasksInOrder", []):
            if t.get("Goals") or t.get("ConditionGoals"):
                return False
            items = {strip(c["Item"]) for c in (t.get("Costs") or {}).get("Items") or []}
            if not items <= {"NormalLog", "OakLog"}:
                return False
    return True


# ---------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------

def _progress(profile, qid):
    return ((profile or {}).get("quest_progress") or {}).get(qid) or {"state": "Unstarted", "steps": {}}


def status(q, profile, gd, rank_overrides=None):
    """('Done' | 'Rewards waiting' | 'In progress' | 'Can start' | 'Locked' | 'Coming soon',
        detail text, list of blockers)."""
    if q["hidden"]:
        return "Coming soon", "Not in the game yet", []
    if not profile:
        return "Unknown", "", []
    state = profile.get("quests", {}).get(q["id"], "Unstarted")
    if state == "Claimed":
        return "Done", "", []
    if state == "Completed":
        return "Rewards waiting", "Finished: claim the rewards in game", []
    if state == "InProgress":
        steps = q["raw"].get("Steps", [])
        prog = _progress(profile, q["id"])["steps"]
        done = sum(1 for s in steps if (prog.get(s["Id"]) or {}).get("state") == "Complete")
        return "In progress", f"Step {min(done + 1, len(steps))} of {len(steps)}", []
    ok, problems = check_requirements({"raw": q["raw"]}, profile, gd, rank_overrides, short=True)
    if ok == "ok":
        return "Can start", "", []
    return "Locked", ", ".join(problems), problems


# ---------------------------------------------------------------------
# Tasks: what to do, how far along, how to do it, how long
# ---------------------------------------------------------------------

def _find_rate(rates, skill, game_id):
    return next((r for r in rates if r["skill"] == skill and r["game_id"] == game_id), None)


def describe_goal(gd, g):
    """'Kill 3 Archery Target (using Ranged)' etc. Returns (text, total)."""
    t, d = strip(g["Type"]), g["Data"]
    n = d.get("MaxProgress") or d.get("Count") or d.get("Level") or 1
    rec = lambda key: _name(gd, d.get(key))  # noqa: E731
    if t == "CombatKillEnemy":
        extra = []
        if d.get("PlayerCombatStyle"):
            extra.append(f"using {strip(d['PlayerCombatStyle'])}")
        if d.get("PlayerStance"):
            extra.append(f"in {strip(d['PlayerStance'])} stance")
        return f"Kill {n:,} {rec('Enemy')}" + (f" ({', '.join(extra)})" if extra else ""), n
    if t == "ActionGainItem":
        return f"Gain {n:,} {rec('Item')}", n
    if t == "WoodcuttingCutTree":
        return f"Cut {rec('Recipe')} {n:,} time{'s' if n != 1 else ''}", n
    if t == "MiningMineRock":
        return f"Mine {rec('Recipe')} {n:,} time{'s' if n != 1 else ''}", n
    if t == "ArtisanCreateRecipe":
        return f"Make {n:,} {rec('Recipe')}", n
    if t == "FiremakingBurnRecipe":
        return f"Burn {n:,} {rec('Recipe')}", n
    if t == "HuntingTrapAnimal":
        return f"Trap {rec('Animal')} {n:,} time{'s' if n != 1 else ''}" + \
            (" without failing" if d.get("WithoutFail") else "") + (" using bait" if d.get("UsingBait") else ""), n
    if t == "ThievingPickpocketTarget":
        return f"Pickpocket {rec('Target')} {n:,} time{'s' if n != 1 else ''}", n
    if t == "CompleteDungeon":
        return f"Complete {rec('Dungeon')}" + (f" {n:,} times" if n > 1 else ""), n
    if t == "AgilityCompleteCourse":
        return f"Complete the {rec('Course')} Agility course" + (f" {n:,} times" if n > 1 else ""), n
    if t == "AstrologyObserveEvent":
        return f"Observe the {strip(d.get('Event'))} event in Astrology", n
    if t == "FarmingPlantRecipe":
        return f"Plant {rec('Recipe')}" + (f" {n:,} times" if n > 1 else ""), n
    if t == "AgilityTechniqueLevel":
        return f"Reach {strip(d.get('Technique'))} technique level {d['Level']}", d["Level"]
    if t == "AstrologyMajorNodeUnlockCount":
        return f"Unlock {d['Count']} major nodes in {strip(d.get('Constellation'))}", d["Count"]
    return t, n


def how_to(gd, g, left, ctx):
    """How to do a goal and roughly how long the rest takes at your rates.
    ctx = {"rates", "sources", "enemies" (by id), "dungeons" (by id), "style"}.
    Returns (how text, hours or None, waiting text or '')."""
    if left <= 0:
        return "", 0.0, ""
    t, d = strip(g["Type"]), g["Data"]
    rates = ctx["rates"]
    if t == "ActionGainItem":
        from planner.sources import best_source, real_rate, KIND_LABEL
        item = strip(d.get("Item"))
        s = best_source(ctx["sources"].get(item, []), prefer_shop=False)
        if not s:
            return "No known source", None, ""
        if s["kind"] == "shop":
            return f"Bought items don't count: it has to be gained ({s['name']} is only sold)", None, ""
        rate = real_rate(s)
        how = f"{s.get('skill') or KIND_LABEL[s['kind']]}: {s['name']}" + _lock_note(s)
        if s["timer"]:
            harvests = -(-left // max(1, s["per_cycle"]))
            return how, 0.0, f"{harvests:,.0f} × {_hrs(s['cycle_ms'] / 3_600_000)} growing"
        return how, (left / rate) if rate else None, ""
    if t == "CombatKillEnemy":
        eid = strip(d.get("Enemy"))
        row = ctx["enemies"].get(eid)
        want = strip(d.get("PlayerCombatStyle")) if d.get("PlayerCombatStyle") else None
        note = f" Must use {want}." if want and ctx.get("style") and want != ctx["style"] else ""
        if not row:
            if ctx["enemies"]:
                return "Only appears during the quest (no rate)" + note, None, ""
            return "Rates need your save and a weapon" + note, None, ""
        how = f"{row['area']} · {row['danger']}" + ("" if row["unlocked"] else " · area locked") + note
        return how, left / row["kills_hr"] if row["kills_hr"] else None, ""
    if t == "CompleteDungeon":
        row = ctx["dungeons"].get(strip(d.get("Dungeon")))
        if not row or not row["runs_hr"]:
            return "Dungeon", None, ""
        return f"{row['run_min']:.1f} min a run · {row['worst']}", left / row["runs_hr"], ""
    if t == "AgilityCompleteCourse":
        course = strip(d.get("Course"))
        paths = [r for r in rates if r["skill"] == "Agility" and r.get("raw_course") == course and r["cycle_ms"]]
        if not paths:
            return "Agility", None, ""
        best = min(paths, key=lambda r: r["cycle_ms"])
        return f"Agility: {best['name']} ({best['cycle_ms'] / 1000:.0f} s a lap)", left * best["cycle_ms"] / 3_600_000, ""
    if t == "ArtisanCreateRecipe":
        rid = strip(d.get("Recipe"))
        r = next((x for x in rates if x["game_id"] == rid and x["action_id"].startswith("ArtisanRecipe")), None)
        if not r:
            return "", None, ""
        per = 1.0
        if d.get("UseOutputQuantity"):
            per = sum(q for i, k, c, q in r["outputs"] if k in ("primary", "product")) or 1.0
        return f"{r['skill']}: {r['name']}" + _row_lock(r), \
            left / per * r["cycle_ms"] / 3_600_000, ""
    if t in ACTION_GOALS:
        key = {"WoodcuttingCutTree": "Recipe", "MiningMineRock": "Recipe", "FiremakingBurnRecipe": "Recipe",
               "ThievingPickpocketTarget": "Target", "HuntingTrapAnimal": "Animal",
               "FarmingPlantRecipe": "Recipe"}[t]
        r = _find_rate(rates, ACTION_GOALS[t], strip(d.get(key)))
        if not r:
            return ACTION_GOALS[t], None, ""
        how = f"{r['skill']}: {r['name']}" + _row_lock(r)
        if t == "FarmingPlantRecipe":
            return how, 0.0, ""          # planting is instant
        return how, left * r["cycle_ms"] / 3_600_000, ""
    if t == "AstrologyObserveEvent":
        return "Astrology event (appears during this quest)", None, ""
    return "", None, ""


def _row_lock(r):
    """Lock note for a skill-rates row."""
    if r["can_do"]:
        return ""
    if any("Quest only" in m for m in r["missing_short"]):
        return " (opens during this quest)"
    return f" (needs {', '.join(r['missing_short'])})"


def _lock_note(s):
    """Why a source can't be used, in a few words."""
    if s["can_do"]:
        return ""
    return " (opens during this quest)" if "Quest only" in (s.get("needs") or "") else " (you can't yet)"


def _get_items(item, short, ctx):
    """How to get `short` more of an item for a hand-in, and how long that
    takes including everything it's made from (the Item finder's chain,
    using your bank). Buying counts here (unlike 'gain' goals), so cheap
    GP-only shop items are picked first."""
    from planner.sources import best_source, build_chain, shop_gp_each, KIND_LABEL
    s = best_source(ctx["sources"].get(item, []), prefer_shop=True)
    if not s:
        return f"Short {short:,}, no known source", None, ""
    lead = f"Short {short:,}: "
    if s["kind"] == "shop":
        each = shop_gp_each(s)
        return lead + f"buy from {s['name']}" + (f" ({each * short:,.0f} GP)" if each else f" ({s['detail']})"), 0.0, ""
    how = lead + f"{s.get('skill') or KIND_LABEL[s['kind']]}: {s['name']}" + _lock_note(s)
    chain = build_chain(ctx["gd"], ctx["sources"], item, short, ctx["bank"])
    tot = chain["totals"]
    if len(chain["steps"]) > 1:
        how += " (time includes making its ingredients)"
    waits = [g["harvests"] * g["hours_each"] for g in tot["harvests"].values()]
    no_rate = any(st["source"] and st["note"].startswith("No rate") for st in chain["steps"])
    return how, (None if no_rate else tot["hours"]), (f"up to {_hrs(max(waits))} growing" if waits else "")


def _hrs(h):
    """0.083 -> '5 min', 4 -> '4 hrs'."""
    return f"{h * 60:.0f} min" if h < 1 else f"{h:g} hrs"


def _condition_progress(t, d, profile, gd):
    """(have, need, met) for a condition goal."""
    if t == "AgilityTechniqueLevel":
        lvl = (profile.get("techniques", {}).get(strip(d.get("Technique"))) or {}).get("level", 0)
        return lvl, d["Level"], lvl >= d["Level"]
    if t == "AstrologyMajorNodeUnlockCount":
        nodes = (profile.get("astrology", {}).get(strip(d.get("Constellation"))) or {}).get("major_nodes", [])
        return len(nodes), d["Count"], len(nodes) >= d["Count"]
    met = condition_met(t, d, profile, gd)
    return None, None, met


def quest_detail(q, profile, gd, ctx):
    """Steps -> tasks -> lines, with progress and time left.
    Each line: kind ('goal' | 'hand in' | 'condition'), text, have, need,
    done, how, hours (None = unknown), wait."""
    prog = _progress(profile, q["id"]) if profile else {"state": "Unstarted", "steps": {}}
    qstate = (profile or {}).get("quests", {}).get(q["id"], "Unstarted")
    finished = qstate in DONE
    bank = (profile or {}).get("bank", {})
    wallet = (profile or {}).get("wallet", {})
    steps_out = []
    for n, step in enumerate(q["raw"].get("Steps", []), start=1):
        sp = prog["steps"].get(step["Id"]) or {}
        step_done = finished or sp.get("state") == "Complete"
        lines = []
        for task in step.get("TasksInOrder", []):
            tp = (sp.get("tasks") or {}).get(task["Id"]) or {}
            task_done = step_done or tp.get("state") == "Complete"
            for g in task.get("Goals") or []:
                text, need = describe_goal(gd, g)
                gp = (tp.get("goals") or {}).get(str(g["Data"].get("Id"))) or {}
                have = need if (task_done or gp.get("complete")) else min(need, gp.get("progress", 0))
                done = have >= need
                how, hrs, wait = how_to(gd, g, need - have, ctx) if not done else ("", 0.0, "")
                lines.append({"kind": "goal", "text": text, "have": have, "need": need, "done": done,
                              "how": how, "hours": hrs, "wait": wait})
            costs = task.get("Costs") or {}
            for c in costs.get("Items") or []:
                item = strip(c["Item"])
                handed = task_done or tp.get("costs_met", False)
                short = 0 if handed else max(0, c["Quantity"] - bank.get(item, 0))
                how, hrs, wait = ("In your bank" if not handed else "", 0.0, "")
                if short:
                    how, hrs, wait = _get_items(item, short, ctx)
                lines.append({"kind": "hand in", "text": f"Hand in {c['Quantity']:,} {_name(gd, item)}",
                              "have": bank.get(item, 0), "need": c["Quantity"], "done": handed,
                              "how": how, "hours": hrs, "wait": wait, "item": item, "short": short})
            for c in costs.get("Currencies") or []:
                cur = strip(c["Currency"])
                handed = task_done or tp.get("costs_met", False)
                label = {"GoldPieces": "GP", "SlayerCoins": "Slayer coins"}.get(cur, cur)
                lines.append({"kind": "hand in", "text": f"Pay {c['Quantity']:,} {label}",
                              "have": wallet.get(cur, 0), "need": c["Quantity"], "done": handed,
                              "how": "", "hours": 0.0, "wait": ""})
            for g in task.get("ConditionGoals") or []:
                t = strip(g["Type"])
                text, _ = describe_goal(gd, g)
                have, need, met = _condition_progress(t, g["Data"], profile or {}, gd) if profile else (None, None, None)
                done = task_done or tp.get("conditions_confirmed") or met is True
                lines.append({"kind": "condition", "text": text, "have": have, "need": need, "done": bool(done),
                              "how": "", "hours": 0.0 if done else None, "wait": ""})
        state = "Done" if step_done else ("Current" if sp.get("state") == "Active" else "Not yet")
        steps_out.append({"no": n, "description": step.get("Description") or "", "state": state, "lines": lines})
    # Time left: known hours + how many lines had no estimate
    open_lines = [ln for s in steps_out for ln in s["lines"] if not ln["done"]]
    hours = sum(ln["hours"] for ln in open_lines if ln["hours"] is not None)
    unknown = sum(1 for ln in open_lines if ln["hours"] is None)
    return {"steps": steps_out, "hours_left": hours, "unknown": unknown, "open": len(open_lines)}


# ---------------------------------------------------------------------
# Requirements, rewards and what it unlocks
# ---------------------------------------------------------------------

def requirement_lines(q, profile, gd, rank_overrides=None):
    """[(text, met)] for the real requirements, then recommended levels and
    custom notes (met = None when the save can't tell)."""
    from planner.bonus_engine import _describe
    out = []
    for r in q["raw"].get("Requirements") or []:
        t = strip(r["Type"])
        met = condition_met(t, r.get("Data") or {}, profile, gd, rank_overrides) if profile else None
        text = _describe(t, r.get("Data") or {})
        if t == "QuestComplete":
            other = strip(r["Data"].get("Quest"))
            text = text.replace(other, gd.quest_names.get(other, other))
        out.append(("Required", text, met))
    for key, label in (("VisualOnlyRecommendedRequirements", "Recommended"),
                       ("VisualOnlyRequiredRequirements", "Required")):
        block = q["raw"].get(key) or {}
        for r in block.get("Conditions") or []:
            t = strip(r["Type"])
            met = condition_met(t, r.get("Data") or {}, profile, gd, rank_overrides) if profile else None
            out.append((label, _describe(t, r.get("Data") or {}), met))
        for text in block.get("CustomConditions") or []:
            out.append((label, _clean(text), None))
    return out


def _clean(text):
    """Strip the game's [color=...] tags from custom text."""
    import re
    return re.sub(r"\[/?(?:color|b|u|i)[^\]]*\]", "", text or "").strip()


def rewards(q, gd):
    """[(text, item id or None)] plus custom reward text."""
    rw = q["raw"].get("Rewards") or {}
    out = []
    for x in rw.get("Items") or []:
        out.append((f"{x['Quantity']:,} {_name(gd, x['Item'])}", strip(x["Item"])))
    for x in (rw.get("Currencies") or []) + (rw.get("Currency") or []):
        cur = strip(x["Currency"])
        out.append((f"{x['Quantity']:,} " + {"GoldPieces": "GP", "SlayerCoins": "Slayer coins"}.get(cur, cur), None))
    for text in (rw.get("CustomRewards") or "").split("\n") if isinstance(rw.get("CustomRewards"), str) else []:
        if text.strip():
            out.append((_clean(text), None))
    return out


def _mentions(obj, qid, types):
    """Does this raw JSON contain a requirement of one of `types` on quest qid?"""
    s = json.dumps(obj)
    if f'"MelvorBase:{qid}"' not in s:
        return False
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if strip(o.get("Type") or "") in types and strip((o.get("Data") or {}).get("Quest") or "") == qid:
                return True
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return False


def unlocks(q, gd, shop_reqs):
    """What finishing this quest opens up, grouped:
    {'Actions': [...], 'Combat': [...], 'Quests': [...], 'Shop': [...], 'During the quest': [...]}.
    shop_reqs: [{owner_id, name, target_id}] shop purchases that need a quest."""
    qid = q["id"]
    done_types = {"QuestComplete"}
    during = {"QuestStepActive", "QuestTaskGoalActive"}
    out = {"Actions": [], "Combat": [], "Quests": [], "Shop": [], "During the quest": []}
    cat_unlocked = {cid for cid, reqs in gd.category_reqs.items() if _mentions(reqs, qid, done_types)}
    for a in gd.actions:
        label = f"{a['skill_id']}: {a['name']}"
        if _mentions(a["raw"].get("Requirements") or [], qid, done_types) or \
                strip(a["raw"].get("Category") or "") in cat_unlocked:
            out["Actions"].append(label)
        elif _mentions(a["raw"].get("DisplayRequirements") or [], qid, during):
            out["During the quest"].append(label)
    for kind in ("CombatArea", "Dungeon", "SlayerMaster"):
        for oid, raw in gd.combat.get(kind, {}).items():
            req = {k: v for k, v in raw.items() if "Requirement" in k}
            if _mentions(req, qid, done_types):
                out["Combat"].append(_name(gd, oid) if kind != "SlayerMaster" else f"Slayer master {oid}")
            elif _mentions(req, qid, during):
                out["During the quest"].append(_name(gd, oid))
    for other in quests(gd):
        if other["id"] != qid and _mentions(other["raw"].get("Requirements") or [], qid, done_types):
            out["Quests"].append(other["name"])
    for s in shop_reqs:
        if s["target_id"] == qid:
            out["Shop"].append(s["name"])
    return {k: sorted(set(v)) for k, v in out.items() if v}
