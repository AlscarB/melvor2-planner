"""
levelling.py - the "most efficient levelling path": the order to train
skills in to get the most levels for your time.

How it decides (greedy with a look-ahead):
  Each step asks "which skill gives me levels the quickest right now?"
  - Low levels are cheap (each level needs ~10% more XP than the last), so
    low skills get pulled to the front.
  - Reaching a level can unlock a much faster action, so for every skill it
    looks ahead up to LOOKAHEAD levels and takes the best AVERAGE time per
    level over that stretch. That stops it skipping a skill that's 2 levels
    from a big speed jump.
  It trains the winning skill for that stretch (one "block"), then asks again.

Ingredients
  Processing actions (Fletching, Smithing...) need materials. In "gather"
  mode the time to gather them counts too (worked out with the Item finder's
  chain maths) and the gathering skills get their XP: one block can level
  two skills. In "bank" mode your bank is used first, then you gather.

Everything uses your bonuses as they are today, so it's a guide: mastery,
new gear and Astrology will make later levels a bit quicker.
"""
import re

from planner.save_reader import _XP_TABLE      # _XP_TABLE[n] = total XP for level n+1
from planner.sources import build_chain

MS_HR = 3_600_000
LOOKAHEAD = 10                                  # levels to look ahead for unlocks
STICKY = 1.2                                    # stay on the current skill unless another is 20% faster
LEVEL_RE = re.compile(r"(.+) level (\d+)")
PASSIVE = {"Farming", "Ranching"}               # run in the background instead
COMBAT_STYLE_SKILLS = ["Attack", "Strength", "Defence", "Ranged", "Magic"]


def xp_for(level):
    return _XP_TABLE[max(0, min(level, 99) - 1)]


def level_of(xp):
    for lvl in range(1, 99):
        if xp_for(lvl + 1) > xp:
            return lvl
    return 99


# ---------------------------------------------------------------------
# Candidate actions per skill
# ---------------------------------------------------------------------

def _level_needs(r):
    """{skill: level} this action still needs, if ONLY skill levels block it
    (so the plan can open it by levelling). None if anything else blocks it
    (a quest, an item, an area)."""
    if r["unlock"] in ("ok", "equip"):
        return {}
    needs = {}
    for m in r["missing"]:
        hit = LEVEL_RE.fullmatch(m)
        if not hit:
            return None
        needs[hit.group(1)] = int(hit.group(2))
    return needs


class InputCost:
    """Hours to gather one of an item (and the XP that gives), cached.
    Uses the Item finder's chain maths with shop buying allowed, so cheap
    shop items cost GP rather than time."""

    def __init__(self, gd, sources):
        self.gd, self.sources, self.cache = gd, sources, {}

    def get(self, item):
        if item not in self.cache:
            ch = build_chain(self.gd, self.sources, item, 100, None, None, use_bank=False, prefer_shop=True)
            unknown = any(s["need"] > 1e-9 and (s["source"] is None or s["note"].startswith("No rate"))
                          for s in ch["steps"])
            t = ch["totals"]
            # Farming growing time isn't active time: keep it as a note (harvests per item)
            grow = {}
            for crop, g in (t.get("harvests") or {}).items():
                grow[crop] = (g["harvests"] / 100, g["hours_each"])
            self.cache[item] = None if unknown else {
                "hours": t["hours"] / 100, "xp": {k: v / 100 for k, v in t["xp"].items()},
                "coins": -min(0.0, t["coins"]) / 100, "grow": grow}
        return self.cache[item]


def candidates(rates, gd, sources, include, gather=True):
    """{skill: [action dicts]} usable now or once levels allow.
    Each: name, needs {skill: level}, own_xp per action, hours per action,
    inputs [(item, qty, cost)], gather_hrs per action, other_xp per action."""
    cost = InputCost(gd, sources)
    out = {}
    for r in rates:
        sk = r["skill"]
        if sk not in include or sk in PASSIVE or r["has_limited_input"] or r.get("_used_up"):
            continue
        if not r["cycle_ms"] or r["xp_hr"] <= 0:
            continue
        needs = _level_needs(r)
        if needs is None:
            continue
        hrs = r["cycle_ms"] / MS_HR
        inputs, ok = [], True
        for item, qty in r["inputs"]:
            c = cost.get(item)
            if c is None:
                ok = False
                break
            inputs.append((item, qty, c))
        if not ok:
            continue
        out.setdefault(sk, []).append({
            "name": r["name"], "action_id": r["action_id"], "needs": needs,
            "own_xp": r["xp_hr"] * hrs, "hours": hrs, "inputs": inputs,
            "gather_hrs": sum(q * c["hours"] for _, q, c in inputs) if gather else 0.0,
            "other_xp": _merge([{k: v * q for k, v in c["xp"].items()} for _, q, c in inputs]) if gather else {},
            "coins": sum(q * c["coins"] for _, q, c in inputs),
            "grow": _merge([{k: v[0] * q for k, v in c["grow"].items()} for _, q, c in inputs]) if gather else {},
            "grow_hrs": max([v[1] for _, q, c in inputs for v in c["grow"].values()] or [0]),
        })
    return out, cost


def _merge(dicts):
    out = {}
    for d in dicts:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return out


def combat_candidates(cd, gd, profile, setup, risk=("Safe", "Needs food")):
    """Combat style skills: for each stance of your weapon, the best enemy
    (by XP in the skill that stance trains). Hitpoints XP comes along.
    Uses your gear as it is today. Returns {skill: [action dicts]}."""
    from planner import combat as cb
    out = {}
    for stance in cd.weapon_stances(setup["loadout"]["Weapon"]):
        rows = cb.enemy_table(cd, gd, profile, setup["loadout"], stance, setup["spell"], (), setup["mods"],
                              setup["xp_mods"], only_open=True)
        for r in rows:
            if r["danger"] not in risk or not r["unlocked"]:
                continue
            for sk, xp_hr in r["xp_hr"].items():
                if sk == "Hitpoints" or xp_hr <= 0:
                    continue
                best = out.get(sk)
                if best and best[0]["own_xp"] >= xp_hr:
                    continue
                # Express combat as a 1-hour "action" so the same maths works
                out[sk] = [{"name": f"{r['name']} ({cb.display(cd.stances[stance]) if stance in cd.stances else stance})",
                            "action_id": f"enemy:{r['enemy']}", "needs": {}, "own_xp": xp_hr, "hours": 1.0,
                            "inputs": [], "gather_hrs": 0.0,
                            "other_xp": {"Hitpoints": r["xp_hr"].get("Hitpoints", 0)}, "coins": 0.0,
                            "grow": {}, "grow_hrs": 0}]
    return out


# ---------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------

def _usable(a, levels):
    return all(levels.get(s, 1) >= l for s, l in a["needs"].items())


def _level_time(acts, skill, levels, xp_now, bank, use_bank):
    """Fastest way to get from xp_now to the next level in this skill.
    Returns (hours, action, actions done, other_xp) or None."""
    lvl = level_of(xp_now)
    need = xp_for(lvl + 1) - xp_now
    best = None
    for a in acts:
        if not _usable(a, levels):
            continue
        n = need / a["own_xp"]                     # actions to do
        gather = 0.0
        other = {}
        for item, qty, c in a["inputs"]:
            want = n * qty
            have = bank.get(item, 0) if use_bank else 0
            short = max(0.0, want - have) / want if want else 0
            gather += want * short * c["hours"]
            for k, v in c["xp"].items():
                other[k] = other.get(k, 0) + v * want * short
        for k, v in a["other_xp"].items():         # combat: Hitpoints XP per "action"
            if not a["inputs"]:
                other[k] = other.get(k, 0) + v * n
        hours = n * a["hours"] + gather
        if best is None or hours < best[0]:
            best = (hours, a, n, other)
    return best


def _best_avg(acts, sk, xp, levels, bank, use_bank, goal):
    """(best average hours per level over the look-ahead, how many levels) for one skill."""
    if levels.get(sk, 1) >= 99 or (goal[0] == "floor" and levels.get(sk, 1) >= goal[1]):
        return None
    sim_xp, sim_levels, t, best = xp.get(sk, 0), dict(levels), 0.0, None
    for k in range(1, LOOKAHEAD + 1):
        step = _level_time(acts, sk, sim_levels, sim_xp, bank, use_bank)
        if step is None:
            break
        t += step[0]
        sim_xp = xp_for(level_of(sim_xp) + 1)
        sim_levels[sk] = level_of(sim_xp)
        if best is None or t / k < best[0]:
            best = (t / k, k)
        if sim_levels[sk] >= 99 or (goal[0] == "floor" and sim_levels[sk] >= goal[1]):
            break
    return best


def plan(cands, start_xp, goal, bank=None, use_bank=False, max_blocks=400):
    """Build the levelling path.
    cands: {skill: [actions]}; start_xp: {skill: xp}
    goal: ("hours", H) | ("total", total level) | ("floor", N)
    Returns {"blocks": [...], "timeline": [(hours, total level)], "end_xp": {...}}."""
    xp = dict(start_xp)
    bank = dict(bank or {})
    levels = {s: level_of(v) for s, v in xp.items()}
    hours = 0.0
    total = lambda: sum(levels.values())                       # noqa: E731
    timeline = [(0.0, total())]
    blocks = []

    def done():
        kind, val = goal
        if kind == "hours":
            return hours >= val
        if kind == "total":
            return total() >= val
        return all(levels.get(s, 1) >= val for s in cands)

    while not done() and len(blocks) < max_blocks:
        pick = None
        for sk, acts in cands.items():
            b = _best_avg(acts, sk, xp, levels, bank, use_bank, goal)
            if b and (pick is None or b[0] < pick[0]):
                pick = (b[0], sk, b[1])
        if pick is None:
            break
        # Don't hop skills every level: stay on the last one unless the best
        # alternative is clearly (STICKY) faster
        if blocks and pick[1] != blocks[-1]["skill"]:
            last = blocks[-1]["skill"]
            mine = _best_avg(cands[last], last, xp, levels, bank, use_bank, goal)
            if mine and mine[0] <= pick[0] * STICKY:
                pick = (mine[0], last, mine[1])
        _, sk, k = pick
        # Commit the block, level by level (stopping early if the goal is hit)
        start_level, block_hrs, names, other, coins, grow = levels[sk], 0.0, {}, {}, 0.0, {}
        for _ in range(k):
            step = _level_time(cands[sk], sk, levels, xp.get(sk, 0), bank, use_bank)
            if step is None:
                break
            h, a, n, o = step
            if goal[0] == "hours" and hours + h > goal[1]:
                # Part of a level: train until the time runs out
                frac = (goal[1] - hours) / h
                xp[sk] = xp.get(sk, 0) + (xp_for(levels[sk] + 1) - xp.get(sk, 0)) * frac
                block_hrs += goal[1] - hours
                hours = goal[1]
                names[a["name"]] = names.get(a["name"], 0) + h * frac
                break
            for item, qty, _c in a["inputs"]:
                if use_bank:
                    bank[item] = max(0, bank.get(item, 0) - n * qty)
            xp[sk] = xp_for(levels[sk] + 1)
            levels[sk] = level_of(xp[sk])
            hours += h
            block_hrs += h
            coins += n * a["coins"]
            for crop, hv in a["grow"].items():
                grow[crop] = grow.get(crop, 0) + hv * n
            names[a["name"]] = names.get(a["name"], 0) + h
            for s2, v in o.items():                     # gathering / Hitpoints XP
                if s2 in xp or s2 in levels or s2 == "Hitpoints":
                    xp[s2] = xp.get(s2, 0) + v
                    levels[s2] = level_of(xp[s2])
                other[s2] = other.get(s2, 0) + v
            timeline.append((hours, total()))
            if done():
                break
        if block_hrs <= 0:
            break
        # Merge into the previous block if it's the same skill again
        # (the action can change inside a block as better ones unlock)
        main = max(names, key=names.get)
        row = {"skill": sk, "from": start_level, "to": levels[sk], "hours": block_hrs, "action": main,
               "actions": names, "other_xp": other, "coins": coins, "start_hr": hours - block_hrs, "grow": grow}
        if blocks and blocks[-1]["skill"] == sk:
            prev = blocks[-1]
            prev["to"], prev["hours"] = row["to"], prev["hours"] + block_hrs
            prev["actions"] = _merge([prev["actions"], names])
            prev["action"] = max(prev["actions"], key=prev["actions"].get)
            prev["coins"] += coins
            prev["other_xp"] = _merge([prev["other_xp"], other])
            prev["grow"] = _merge([prev["grow"], grow])
        else:
            blocks.append(row)
    timeline.append((hours, total()))
    return {"blocks": blocks, "timeline": timeline, "end_xp": xp, "end_levels": levels, "hours": hours}


def passive_levels(start_xp, xp_hr, hours):
    """Levels a background skill (Farming plots, Ranch) adds over the plan."""
    now = start_xp
    return level_of(now), level_of(now + xp_hr * hours)


def key_unlocks(rates, start_levels, end_levels, cands):
    """What the plan opens up along the way:
    - actions in ANOTHER skill that need a level the plan reaches
    - big speed-ups inside a skill (best action jumps 25%+)"""
    cross = []
    for r in rates:
        needs = _level_needs(r)
        if not needs:
            continue
        for s, l in needs.items():
            if s != r["skill"] and start_levels.get(s, 1) < l <= end_levels.get(s, 1):
                cross.append({"when": f"{s} {l}", "unlocks": f"{r['name']} ({r['skill']})"})
    jumps = []
    for sk, acts in cands.items():
        a0, a1 = start_levels.get(sk, 1), end_levels.get(sk, 1)
        prev = None
        for lvl in range(a0, a1 + 1):
            lv = dict(end_levels)
            lv[sk] = lvl
            rate = max((a["own_xp"] / (a["hours"] + a["gather_hrs"]) for a in acts if _usable(a, lv)), default=0)
            if prev and rate > prev * 1.25:
                best = max((a for a in acts if _usable(a, lv)), key=lambda a: a["own_xp"] / (a["hours"] + a["gather_hrs"]))
                jumps.append({"when": f"{sk} {lvl}", "unlocks": f"{best['name']}: +{rate / prev - 1:.0%} XP/hr"})
            prev = rate if rate else prev
    return cross, jumps
