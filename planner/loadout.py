"""
loadout.py - the best toolbelt (skilling gear, tool, potion, utilities)
for one skill.

How it works: for each slot, it puts every item that fits into that slot
(one at a time, keeping the rest of your loadout as it is) and re-runs the
skill's real rate maths. That catches bonuses that only matter for some
actions, like Woodcutting double damage or Thieving stun avoidance.

Per slot it reports:
  now        what your save has in it
  owned      the best item you already have (bank, or another skill's toolbelt)
  get        the best item in the game you meet the requirements for
Items that get used up (potions, some utilities) also get a cost per hour
from their sell value, and in GP mode that cost comes off the gain.
"""
import copy
import re

from planner.bonus_engine import check_requirements, personal_rates

MS_HR = 3_600_000
PER_HIT = {"WoodcuttingDamageTree", "MiningMineRock"}     # these use one per hit, not per action


def skill_slots(gd, skill):
    """This skill's toolbelt slots: [(slot id, info)] in grid order."""
    slots = [(sid, s) for sid, s in (gd.combat.get("ToolbeltSlot") or {}).items() if sid.startswith(skill)]
    return sorted(slots, key=lambda kv: (kv[1]["Y"], kv[1]["X"]))


def _owned(profile):
    """{item: (qty, where)} for every toolbelt item you have: bank or any toolbelt."""
    out = {i: (q, "bank") for i, q in (profile.get("bank") or {}).items() if q > 0}
    for sk, slots in (profile.get("toolbelt") or {}).items():
        for v in slots.values():
            if v.get("item"):
                out.setdefault(v["item"], (max(1, v.get("qty", 1)), f"your {sk} toolbelt"))
    return out


def _with(profile, skill, slot_items):
    """A copy of the profile with this skill's toolbelt slots replaced."""
    p = copy.copy(profile)
    p["toolbelt"] = dict(profile.get("toolbelt") or {})
    tb = dict(p["toolbelt"].get(skill) or {})
    for sid, item in slot_items.items():
        tb[sid] = {"item": item, "qty": 1 if item else -1}
    p["toolbelt"][skill] = tb
    return p


def _uses_hr(item_info, row):
    """How many of a used-up item one hour of this action eats."""
    if not item_info["Consumes"] or not row["cycle_ms"]:
        return 0.0
    per_action = row["extra"].get("hits_per_ore", 1) if set(item_info["Consumes"]) & PER_HIT else 1
    return per_action * MS_HR / row["cycle_ms"]


def optimise(gd, profile, skill, metric="xp_hr", action_id=None, limited=None, farm_setup=None,
             rank_overrides=None):
    """The best loadout for one skill. metric: 'xp_hr' or 'gp_hr'.
    action_id: the action to optimise for (default: your best one now)."""
    items = gd.combat.get("ToolbeltItem") or {}
    sell = lambda i: (gd.items.get(i) or {}).get("sell_gp", 0)              # noqa: E731
    name = lambda i: (gd.items.get(i) or {}).get("name", i) if i else "Empty"  # noqa: E731
    current = {sid: (v.get("item") if v.get("qty", 0) != -1 else None)
               for sid, v in ((profile.get("toolbelt") or {}).get(skill) or {}).items()}
    owned = _owned(profile)

    def run(slot_items):
        """(value of the action, its row, GP/hr spent on used-up items) for a loadout."""
        p = _with(profile, skill, slot_items)
        rows = personal_rates(gd, p, rank_overrides, only_skill=skill, limited=limited, farm_setup=farm_setup)
        row = next((r for r in rows if r["action_id"] == action_id), None) if action_id else None
        if row is None:
            # Default: your best repeatable action (skip ones that use up Lockpicks / Sightings Logs)
            from planner.money import used_up_tools
            raws = {a["action_id"]: a["raw"] for a in gd.actions if a["skill_id"] == skill}
            ok = [r for r in rows if r["can_do"] and not r["has_limited_input"] and r[metric] > 0
                  and not used_up_tools(gd, raws.get(r["action_id"]) or {}, r)]
            row = max(ok, key=lambda r: r[metric], default=None)
        if row is None:
            return 0.0, None, 0.0
        cost = sum(_uses_hr(items[i], row) * sell(i) for i in
                   {**current, **slot_items}.values() if i and i in items)
        value = row[metric] - (cost if metric == "gp_hr" else 0.0)
        return value, row, cost

    base, base_row, base_cost = run({})
    if base_row is None:
        return None
    action_id = action_id or base_row["action_id"]

    slots = []
    best_combo = {}
    for sid, s in skill_slots(gd, skill):
        unlocked, unlock_text = True, ""
        if s["Unlock"]:
            status, why = check_requirements({"raw": {"Requirements": s["Unlock"]}}, profile, gd, rank_overrides,
                                             short=True)
            unlocked, unlock_text = status == "ok", ", ".join(why)
        fits = [i for i, info in items.items() if info["Type"] == s["Type"]]
        label = sid[len(skill):] or sid
        row = {"slot": sid, "label": label, "pretty": re.sub(r"(\D)(\d)", r"\1 \2", label), "x": s["X"], "y": s["Y"], "type": s["Type"],
               "unlocked": unlocked, "unlock_text": unlock_text, "now": current.get(sid),
               "now_name": name(current.get(sid)), "owned": None, "get": None, "options": []}
        if unlocked and fits:
            for i in fits:
                need_ok, why = True, []
                if items[i]["Requirements"]:
                    st_, why = check_requirements({"raw": {"Requirements": items[i]["Requirements"]}}, profile, gd,
                                                  rank_overrides, short=True)
                    need_ok = st_ == "ok"
                v, r, _ = run({sid: i})
                gain = v - base
                opt = {"item": i, "name": name(i), "value": v, "gain": gain,
                       "pct": gain / base if base else 0.0, "allowed": need_ok, "needs": ", ".join(why),
                       "own": i in owned, "where": owned.get(i, (0, ""))[1],
                       "used_up": bool(items[i]["Consumes"]),
                       "cost_hr": _uses_hr(items[i], r) * sell(i) if r else 0.0,
                       "uses_hr": _uses_hr(items[i], r) if r else 0.0}
                row["options"].append(opt)
            row["options"].sort(key=lambda o: -o["value"])
            have = [o for o in row["options"] if o["own"] and o["allowed"]]
            row["owned"] = have[0] if have and have[0]["gain"] > 1e-6 and have[0]["item"] != row["now"] else None
            can = [o for o in row["options"] if o["allowed"]]
            row["get"] = can[0] if can and can[0]["gain"] > 1e-6 and can[0]["item"] != row["now"] else None
            if row["owned"]:
                best_combo[sid] = row["owned"]["item"]
        slots.append(row)

    combo, combo_row, _ = run(best_combo) if best_combo else (base, base_row, base_cost)
    return {"skill": skill, "metric": metric, "action": base_row["name"], "action_id": action_id,
            "base": base, "combo": combo, "swaps": best_combo, "slots": slots}
