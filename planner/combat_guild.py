"""
combat_guild.py - how fast a fight moves your unfinished combat Mastery Guild
tasks (Attack, Strength, Defence, Ranged, Magic, Hitpoints, Prayer, Slayer).

Most combat guild tasks are progress goals like:
    "Kill 800 enemies level 1-9, using Melee, in Stab stance"   (Attack)
    "Deal 30,000 damage to enemies level 1-9 in Crush stance"    (Strength)
    "Evade 100 attacks from Ranged enemies level 1-24"           (Defence)
    "Spend 20,000 Prayer points against enemies level 10+"       (Prayer)
    "Deal 10,000 damage on Slayer tasks, enemies level 1-24"     (Slayer)

For one enemy fought with one setup, the fight maths (planner/combat.py)
already gives kills, damage, your hits and its attacks per hour. Here each
unfinished task is checked against the fight (enemy level, styles, your
stance, on task...) and turned into progress per hour.

Guild POINTS only arrive when a task finishes, so the steady rate is:
    points per hour = sum over matching tasks of  points x progress/hr / task size
That's what "Guild pts/hr" ranks by. Each row also says which task it
finishes first and how long that takes (from your saved progress).

Tasks we can't model (one-off triggers, damage from bleed, ward, lifesteal,
applying stuns) are left out, so real progress can only be a bit better.
"""
from planner import bonus_engine as be
from planner.quests import strip

COMBAT_GUILDS = ("Attack", "Strength", "Defence", "Ranged", "Magic", "Hitpoints", "Prayer", "Slayer")

# Goal types this module can put a rate on
MODELLED = {"CombatKillEnemy", "CombatKillEnemyTime", "CombatDamageEnemy", "CombatEvadeAttacks",
            "CombatSingleHitDamage", "CombatHealFromAutoEat", "SpendPrayerCurrency"}


# ---------------------------------------------------------------------
# Enemy facts the conditions need
# ---------------------------------------------------------------------

def enemy_combat_level(cd, eid):
    """The game's combat level for an enemy: for each style it fights with,
    sum(level x ratio) from that style's CombatLevelRatios, floored; the
    highest wins (Entities/Combat/Enemy.cs + CombatStyle.ComputeCombatLevel)."""
    raw = cd.enemies[eid]
    levels = {strip(x["Key"]): x["Value"] for x in raw.get("Levels") or []}
    best = 1
    for style in enemy_styles(cd, eid):
        ratios = (cd.styles.get(style) or {}).get("CombatLevelRatios") or []
        lvl = sum(levels.get(strip(r["Level"]), 1) * r["Ratio"] for r in ratios)
        best = max(best, int(lvl))
    return best


def enemy_styles(cd, eid):
    """{'Melee', 'Ranged', ...} from the enemy's attack stances."""
    out = set()
    for s in cd.enemies[eid].get("Stances") or []:
        st = cd.stances.get(strip(s["Stance"])) or {}
        if st.get("CombatStyle"):
            out.add(strip(st["CombatStyle"]))
    return out


# ---------------------------------------------------------------------
# Which tasks are still open
# ---------------------------------------------------------------------

def open_tasks(gd, profile):
    """[(skill, task, progress so far)] for unfinished combat guild goals we can model."""
    out = []
    for skill in COMBAT_GUILDS:
        for t in gd.guild_tasks.get(skill, []):
            if t["kind"] != "goal" or t["check_type"] not in MODELLED:
                continue
            if be._task_done(t, skill, profile) is True:
                continue
            saved = ((profile or {}).get("mastery_guild") or {}).get(skill, {}).get(t["task_id"], {})
            out.append((skill, t, saved.get("progress") or 0))
    return out


# ---------------------------------------------------------------------
# Does this fight count for a task, and how fast?
# ---------------------------------------------------------------------

def _cond_ok(cond, ctx):
    """One task condition against the fight. Unknown types count as not met,
    so we never claim progress the game wouldn't give."""
    t = strip(cond.get("Type"))
    d = cond.get("Data") or {}
    who = (d.get("Component") or {}).get("Component")
    if t == "EnemyCombatLevelCondition":
        lo, hi = d.get("MinCombatLevel") or 1, d.get("MaxCombatLevel")
        return ctx["enemy_level"] >= lo and (hi is None or ctx["enemy_level"] <= hi)
    if t == "CharacterUsingCombatStyle":
        style = strip(d.get("Style"))
        return style in ctx["enemy_styles"] if who == "Enemy" else style == ctx["style"]
    if t == "CharacterUsingStance":
        return strip(d.get("Stance")) == ctx["stance"]
    if t == "FightingSlayerTask":
        return bool(ctx["on_task"])
    if t == "CharacterHasArmour":
        lo, hi = d.get("MinArmour") or 0, d.get("MaxArmour")
        return ctx["enemy_armour"] >= lo and (hi is None or ctx["enemy_armour"] <= hi)
    if t == "CharacterHasWard":
        lo, hi = d.get("MinWard") or 0, d.get("MaxWard")
        return ctx["enemy_ward"] >= lo and (hi is None or ctx["enemy_ward"] <= hi)
    if t == "TotalPrayerCostActive":
        return ctx["prayer_cost"] >= (d.get("MinBaseTotalCost") or 0)
    return False


def task_rate(task, ctx, r):
    """Progress per hour this fight gives one task (0 if it doesn't count).
    r = the fight result from combat.fight (plus enemy_attacks_hr)."""
    d = task["check_json"] or {}
    if d.get("Enemy") and strip(d["Enemy"]) != ctx["enemy"]:
        return 0.0
    if d.get("PlayerCombatStyle") and strip(d["PlayerCombatStyle"]) != ctx["style"]:
        return 0.0
    if d.get("PlayerStance") and strip(d["PlayerStance"]) != ctx["stance"]:
        return 0.0
    if not all(_cond_ok(c, ctx) for c in d.get("Conditions") or []):
        return 0.0
    t = task["check_type"]
    if t == "CombatKillEnemy":
        return r["kills_hr"]
    if t == "CombatKillEnemyTime":
        # one kill under the time limit finishes it
        return r["kills_hr"] if r["kill_s"] * 1000 <= (d.get("TimeMS") or 0) else 0.0
    if t == "CombatDamageEnemy":
        return ctx["enemy_hp"] * r["kills_hr"]           # damage that counts = its HP each kill
    if t == "CombatEvadeAttacks":
        return r.get("enemy_attacks_hr", 0) * (1 - r["enemy_hit_chance"])
    if t == "CombatSingleHitDamage":
        need = d.get("MinDamage") or 0
        mn, mx = r["min_hit"], r["max_hit"]
        scale = r["avg_hit"] / ((mn + mx) / 2) if mn + mx else 1     # damage bonuses / resistance
        lo, hi = mn * scale, mx * scale
        share = 1.0 if lo >= need else 0.0 if hi < need else (hi - need) / (hi - lo)
        return r["attacks_hr"] * r["hit_chance"] * share
    if t == "CombatHealFromAutoEat":
        return r["taken_hr"] if ctx["has_food"] else 0.0     # you heal back what you take
    if t == "SpendPrayerCurrency":
        return ctx["prayer_points_hr"]
    return 0.0


def fight_context(cd, eid, style, stance, on_task, enemy, prayers=(), attacks_hr=0.0, has_food=True):
    """The facts _cond_ok / task_rate need. enemy = the built enemy Fighter."""
    cost = sum((cd.prayers[p].get("Cost") or {}).get("Quantity", 0) for p in prayers)
    return {"enemy": eid, "enemy_level": enemy_combat_level(cd, eid), "enemy_styles": enemy_styles(cd, eid),
            "style": style, "stance": stance, "on_task": on_task, "enemy_armour": enemy.armour,
            "enemy_ward": enemy.ward, "enemy_hp": enemy.max_hp, "prayer_cost": cost,
            "prayer_points_hr": cost * attacks_hr, "has_food": has_food}


def guild_progress(tasks, ctx, r):
    """For one fight: {points_hr, by_skill {skill: points/hr}, next (the task
    it finishes soonest: skill, task, hours, points), count (tasks it moves)}."""
    pts, by_skill, nxt, moved = 0.0, {}, None, []
    for skill, task, done in tasks:
        rate = task_rate(task, ctx, r)
        if rate <= 0:
            continue
        size = (task["check_json"] or {}).get("MaxProgress") or 1
        p = task["points"] * rate / size
        pts += p
        by_skill[skill] = by_skill.get(skill, 0) + p
        hrs = max(0, size - done) / rate
        row = {"skill": skill, "task": task, "hrs": hrs, "points": task["points"], "done": done / size,
               "rate": rate, "pts_hr": p}
        moved.append(row)
        if nxt is None or hrs < nxt["hrs"]:
            nxt = row
    moved.sort(key=lambda x: x["hrs"])
    return {"points_hr": pts, "by_skill": by_skill, "next": nxt, "count": len(moved), "tasks": moved}


def closest_tasks(rows, limit=25):
    """Across every enemy row (each with r["guild"]["tasks"]): for each task,
    the enemy that finishes it soonest. Sorted quickest first."""
    best = {}
    for r in rows:
        for t in (r.get("guild") or {}).get("tasks") or []:
            key = (t["skill"], t["task"]["task_id"])
            if key not in best or t["hrs"] < best[key]["hrs"]:
                best[key] = {**t, "enemy": r["name"], "area": r["area"], "danger": r["danger"]}
    return sorted(best.values(), key=lambda x: x["hrs"])[:limit]
