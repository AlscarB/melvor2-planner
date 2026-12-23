"""
dashboard.py - the Home page dashboard, once a save is loaded.

  activity()     what you were doing when you saved (save_reader.parse_current_activity)
                 turned into rates: XP/hr, GP/hr, next level, how long inputs / food
                 last, Slayer task progress
  next_levels()  the skills closest to their next level, at your best rate
  shop_counts()  shop upgrades bought / total / you can buy right now (a quick check,
                 not the full rating the Shop upgrades page does)
  closest_rank() the Mastery Guild rank you're closest to

Everything works from the parsed profile and the planner's existing rate maths.
"""
import math

from planner import bonus_engine as be
from planner.progress import xp_for, MAX_LEVEL
from planner.quests import strip


# ---------------------------------------------------------------------
# Doing right now
# ---------------------------------------------------------------------

def _hours_to_next(profile, skill, xp_hr):
    sk = (profile.get("skills") or {}).get(skill) or {}
    lvl = sk.get("level", 1)
    if lvl >= MAX_LEVEL or not xp_hr:
        return lvl, None
    return lvl, max(0.0, xp_for(lvl + 1) - sk.get("xp", 0)) / xp_hr


def activity(gd, profile, rates, enemy_rows=None, food=None):
    """Returns None if idle, else a dict:
      kind "skill": skill, name, action_id, xp_hr, gp_hr, level, next_hrs,
                    inputs_last_hrs (None if it uses nothing), short_input
      kind "combat": enemy, name, area, row (the Combat page's enemy row or None),
                     food_lasts_hrs, food_per_hr, slayer {master, progress, length,
                     left, hrs_left} or None
      kind "unknown": skill (running, but we couldn't match what it's doing)"""
    act = (profile or {}).get("activity") or {}
    if not act:
        return None
    if act["skill"] == "Combat":
        eid = act.get("enemy")
        row = next((r for r in enemy_rows or [] if r["enemy"] == eid), None)
        raw = (gd.combat.get("Enemy") or {}).get(eid) or {}
        name = (raw.get("DisplayName") or {}).get("Singular") if isinstance(raw.get("DisplayName"), dict) \
            else raw.get("DisplayName")
        out = {"kind": "combat", "enemy": eid, "name": name or eid, "row": row,
               "area": act.get("area"), "food_lasts_hrs": None, "food_per_hr": None, "slayer": None}
        if row and food and row.get("taken_hr"):
            out["food_per_hr"] = row["taken_hr"] / food["heal"]
            out["food_lasts_hrs"] = food["have"] / out["food_per_hr"] if out["food_per_hr"] else None
        for master, t in ((profile or {}).get("slayer") or {}).items():
            if t.get("task") == eid and t.get("length"):
                left = max(0, t["length"] - t.get("progress", 0))
                out["slayer"] = {"master": master, "progress": t.get("progress", 0), "length": t["length"],
                                 "left": left,
                                 "hrs_left": left / row["kills_hr"] if row and row.get("kills_hr") else None}
                break
        return out

    # Skilling: the first id (in save order) that names an action of this skill
    skill = act["skill"]
    mine = [r for r in rates if r["skill"] == skill]
    by_game = {}
    for r in mine:
        by_game.setdefault(r["game_id"], r)
    row = next((by_game[i] for i in act.get("ids") or [] if i in by_game), None)
    if not row:
        return {"kind": "unknown", "skill": skill}
    lvl, nxt = _hours_to_next(profile, skill, row["xp_hr"])
    lasts, short = None, None
    if row.get("inputs") and row.get("cycle_ms"):
        cph = 3_600_000 / row["cycle_ms"]
        bank = (profile or {}).get("bank") or {}
        for item, q in row["inputs"]:
            per_hr = q * cph
            if per_hr <= 0:
                continue
            hrs = bank.get(item, 0) / per_hr
            if lasts is None or hrs < lasts:
                lasts, short = hrs, item
    return {"kind": "skill", "skill": skill, "name": row["name"], "action_id": row["action_id"],
            "xp_hr": row["xp_hr"], "gp_hr": row["gp_hr"], "level": lvl, "next_hrs": nxt,
            "inputs_last_hrs": lasts, "short_input": short}


# ---------------------------------------------------------------------
# Next level-ups
# ---------------------------------------------------------------------

def best_xp(rates, enemy_rows=None, limited=lambda r: False):
    """{skill: (xp/hr, how)}: your best unlocked rate per skill (combat skills
    from your best safe enemy)."""
    best = {}
    for r in rates:
        if r["unlock"] in ("ok", "equip") and not limited(r) and r["xp_hr"] > best.get(r["skill"], (0, ""))[0]:
            best[r["skill"]] = (r["xp_hr"], r["name"])
    for e in enemy_rows or []:
        if e["unlocked"] and e["danger"] in ("Safe", "Needs food"):
            for sk, x in e["xp_hr"].items():
                if x > best.get(sk, (0, ""))[0]:
                    best[sk] = (x, e["name"])
    return best


def next_levels(profile, best, limit=8):
    """[{skill, level, hrs, how}] quickest next level first."""
    out = []
    for skill, sk in ((profile or {}).get("skills") or {}).items():
        rate, how = best.get(skill, (0, ""))
        lvl, hrs = _hours_to_next(profile, skill, rate)
        if hrs is not None:
            out.append({"skill": skill, "level": lvl, "hrs": hrs, "how": how})
    out.sort(key=lambda x: x["hrs"])
    return out[:limit]


# ---------------------------------------------------------------------
# Shop and Mastery Guild tiles
# ---------------------------------------------------------------------

def shop_counts(gd, profile, purchases, provides, costs, rank_overrides=None):
    """(bought, total, can buy now) for shop upgrades: purchases with a buy
    limit that aren't item packs (the same set as the Shop upgrades page).
    purchases = rows of shop_purchase (purchase_id, buy_limit)."""
    gives_items = {p["purchase_id"] for p in provides}
    shop_q = (profile or {}).get("shop") or {}
    bank = (profile or {}).get("bank") or {}
    wallet = (profile or {}).get("wallet") or {}
    reqs_all = gd.combat.get("ShopReqs") or {}
    cost_of = {}
    for c in costs:
        cost_of.setdefault(c["purchase_id"], []).append(c)
    bought = total = can = 0
    for p in purchases:
        pid, limit = p["purchase_id"], p["buy_limit"]
        if pid in gives_items or not limit:
            continue
        total += 1
        if shop_q.get(pid, 0) >= limit:
            bought += 1
            continue
        if reqs_all.get(pid):
            ok, _ = be.check_requirements({"raw": {"Requirements": reqs_all[pid]}}, profile, gd, rank_overrides,
                                          short=True)
            if ok != "ok":
                continue
        afford = True
        for c in cost_of.get(pid, []):
            have = wallet.get(c["cost_id"], 0) if c["is_currency"] else bank.get(c["cost_id"], 0)
            if have < c["qty"]:
                afford = False
                break
        can += afford
    return bought, total, can


def closest_rank(gd, profile):
    """{skill, points_to_go, rank} for the next Mastery Guild rank you're
    closest to (fewest points away), or None."""
    best = None
    for skill in gd.guild_tasks:
        _, pts, total, _ = be.guild_rank(gd, profile, skill)
        for r in gd.guild_ranks.get(skill, []):
            need = math.ceil(total * r["pct_required"])
            if pts < need:
                cand = {"skill": skill, "points_to_go": need - pts, "rank": r.get("name") or r.get("rank_id")}
                if best is None or cand["points_to_go"] < best["points_to_go"]:
                    best = cand
                break                                    # the next rank only
    return best
