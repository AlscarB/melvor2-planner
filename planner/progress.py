"""
progress.py - the game's Completion Log, worked out from your save, plus what
would raise it fastest.

How the game scores it (checked against a real save: 25.43% overall):

    overall % = plain average of the six category percentages

    Skill Levels    sum of your levels (max 99 each)      / 25 x 99 = 2,475
    Mastery Guilds  guild points you've earned            / 10,908 points
    Items           items you've ever had in the bank     / 1,794
    Monsters        monsters you've killed at least once  / 179
    Quests          quests finished                       / 17
    Pets            normal pets found (not Master pets)   / 25

Items, monsters and quests marked IgnoreCompletion in the game data are left
out, which is why the totals are smaller than the full lists (the loader
saves those lists as combat["Completion"]["ignore"]).

Because every category counts the same (one sixth), one unit is worth very
different amounts: one pet is 1/25/6 = 0.67% of the overall score, but one
Mastery Guild point is only 1/10,908/6 = 0.0015%. fastest_gains() uses that
plus your rates to say which next step raises the overall % most per hour.

Nothing here reads the save file directly: it works from the parsed profile
(planner/save_reader.py), so the same code runs on the website.
"""
import json
import re

from planner import bonus_engine as be
from planner.save_reader import _XP_TABLE
from planner.sources import real_rate, KIND_LABEL
from planner.quests import describe_goal, strip

MAX_LEVEL = 99
# The normal pet chance (one level 99's worth of XP). Master pets use a much
# bigger number and the Completion Log doesn't count them.
NORMAL_PET_SCALE = 13_034_431

# Category keys in the game's order, with the label the game uses
CATEGORIES = [
    ("levels", "Skill Levels"),
    ("guilds", "Mastery Guilds"),
    ("items", "Items"),
    ("monsters", "Monsters"),
    ("quests", "Quests"),
    ("pets", "Pets"),
]


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------

def _ignored(gd, kind):
    """Ids the game leaves out of the Completion Log for Item / Enemy / Quest."""
    return set(((gd.combat.get("Completion") or {}).get("ignore") or {}).get(kind, []))


def xp_for(level):
    """Total XP to reach a level (level 1 = 0 XP). Same curve as the game."""
    return _XP_TABLE[max(0, min(level, MAX_LEVEL) - 1)]


def skills(gd):
    """The 25 skills, taken from the Mastery Guild list (every skill has one)."""
    return sorted(gd.guild_tasks)


def eligible_items(gd):
    ig = _ignored(gd, "Item")
    return [i for i in gd.items if i not in ig]


def eligible_enemies(gd):
    ig = _ignored(gd, "Enemy")
    return [e for e in gd.combat.get("Enemy", {}) if e not in ig]


def normal_pets(gd):
    """{pet id: skill} for the 25 pets the Completion Log counts."""
    return {pid: raw["Skill"] for pid, raw in gd.combat.get("Pet", {}).items()
            if raw.get("ScaleFactor") == NORMAL_PET_SCALE}


def _found_items(profile):
    return set(((profile or {}).get("item_stats") or {}).get("BankItemFound") or {})


def _kills(profile):
    return ((profile or {}).get("item_stats") or {}).get("CombatEnemyKilled") or {}


def _pets_found(profile):
    found = {}
    for pets in ((profile or {}).get("pets") or {}).values():
        found.update(pets)
    return found


# ---------------------------------------------------------------------
# 1. The summary: the six bars and the overall %
# ---------------------------------------------------------------------

def summary(gd, profile, quests_done, quests_total):
    """Returns (overall %, [category dicts]). Each category:
    {key, label, have, total, pct, unit_pct (overall % one more unit is worth)}.
    quests_done / quests_total come from planner/quests.py (the page passes
    them in, so the quest rules live in one place)."""
    have, total = {}, {}

    # Skill Levels: each skill counts up to 99
    sk = (profile or {}).get("skills") or {}
    have["levels"] = sum(min(sk.get(s, {}).get("level", 1), MAX_LEVEL) for s in skills(gd))
    total["levels"] = MAX_LEVEL * len(skills(gd))

    # Mastery Guilds: points, not tasks (a task is worth 1 to 12 points by tier)
    have["guilds"] = total["guilds"] = 0
    for s in skills(gd):
        _, pts, tot, _ = be.guild_rank(gd, profile, s)
        have["guilds"] += pts
        total["guilds"] += tot

    items = eligible_items(gd)
    have["items"], total["items"] = len(_found_items(profile) & set(items)), len(items)

    enemies = eligible_enemies(gd)
    kills = _kills(profile)
    have["monsters"] = sum(1 for e in enemies if kills.get(e, 0) > 0)
    total["monsters"] = len(enemies)

    have["quests"], total["quests"] = quests_done, quests_total

    pets = normal_pets(gd)
    found = _pets_found(profile)
    have["pets"], total["pets"] = sum(1 for p in pets if found.get(p)), len(pets)

    cats = []
    for key, label in CATEGORIES:
        t = total[key] or 1
        cats.append({"key": key, "label": label, "have": have[key], "total": total[key],
                     "pct": 100 * have[key] / t,
                     # one more unit = 1/total of this category, and the category is 1/6 of the score
                     "unit_pct": 100 / t / len(CATEGORIES)})
    overall = sum(c["pct"] for c in cats) / len(cats)
    return overall, cats


# ---------------------------------------------------------------------
# 2. Skill Levels
# ---------------------------------------------------------------------

def skill_cards(gd, profile, best_xp_hr):
    """One card per skill: level, % of the way to the next level, hours to
    the next level at your best rate. best_xp_hr = {skill: (xp/hr, how)}."""
    out = []
    sk = (profile or {}).get("skills") or {}
    for s in skills(gd):
        lvl = min(sk.get(s, {}).get("level", 1), MAX_LEVEL)
        xp = sk.get(s, {}).get("xp", 0)
        if lvl >= MAX_LEVEL:
            out.append({"skill": s, "level": lvl, "to_next": 1.0, "hrs": None, "how": "Maxed"})
            continue
        lo, hi = xp_for(lvl), xp_for(lvl + 1)
        rate, how = best_xp_hr.get(s, (0, ""))
        out.append({"skill": s, "level": lvl,
                    "to_next": max(0.0, min(1.0, (xp - lo) / (hi - lo))) if hi > lo else 0.0,
                    "xp_left": max(0, hi - xp),
                    "hrs": (hi - xp) / rate if rate else None, "how": how})
    return out


# ---------------------------------------------------------------------
# 3. Mastery Guilds
# ---------------------------------------------------------------------

def guild_cards(gd, profile):
    """One card per skill: points, total, current rank, tasks we can't check."""
    out = []
    for s in skills(gd):
        rank, pts, tot, unknown = be.guild_rank(gd, profile, s)
        out.append({"skill": s, "points": pts, "total": tot, "unknown": unknown,
                    "rank": (rank or {}).get("name") or (rank or {}).get("rank_id") or ""})
    return out


def _camel(s):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s or "")


def _nm(gd, ref):
    """Display name for a game reference, or the id split into words."""
    from planner.quests import _name
    if not ref:
        return ""
    n = _name(gd, ref)
    return _camel(n) if n == strip(ref) else n


def _cond(d):
    """' (enemies level 1-9)' / ' (using Melee)' from a goal's Conditions."""
    bits = []
    for c in d.get("Conditions") or []:
        t, cd = strip(c.get("Type")), c.get("Data") or {}
        if t == "EnemyCombatLevelCondition":
            lo, hi = cd.get("MinCombatLevel"), cd.get("MaxCombatLevel")
            bits.append(f"enemies level {lo}+" if not hi else f"enemies level {lo}-{hi}")
        elif t == "CharacterUsingStance":
            bits.append(f"in {strip(cd.get('Stance'))} stance")
        elif t == "FightingSlayerTask":
            bits.append("on a Slayer task")
        elif t == "CharacterUsingCombatStyle":
            # the condition sits on the enemy or the player
            who = (cd.get("Component") or {}).get("Component")
            bits.append(f"enemies using {strip(cd.get('Style'))}" if who == "Enemy"
                        else f"using {strip(cd.get('Style'))}")
    if d.get("PlayerStance"):
        bits.insert(0, f"in {strip(d['PlayerStance'])} stance")
    if d.get("PlayerCombatStyle"):
        bits.insert(0, f"as {strip(d['PlayerCombatStyle'])}")
    return f" ({', '.join(bits)})" if bits else ""


def _sub(gd, ref, skill):
    """'CraftingTopazJewellery' -> 'Topaz Jewellery'."""
    return _camel(strip(ref).replace(skill, "", 1)).strip() if ref else ""


def goal_text(gd, t, d, skill):
    """A readable line for a Mastery Guild progress goal."""
    n = d.get("MaxProgress") or 1
    rec = _nm(gd, d.get("Recipe")) or _sub(gd, d.get("Subcategory") or d.get("Category")
                                            or d.get("GoalCategory"), skill)
    c = _cond(d)
    simple = {
        "CombatKillEnemy": lambda: f"Kill {n:,} {_nm(gd, d.get('Enemy')) or 'enemies'}{c}",
        "CombatKillEnemyTime": lambda: f"Kill {_nm(gd, d.get('Enemy'))} in under {d.get('TimeMS', 0) / 1000:.0f}s",
        "ActionGainItemValue": lambda: f"Gain {n:,} GP worth of items",
        "ArtisanCompleteStep": lambda: f"Complete {n:,} steps making {rec}",
        "CookRecipe": lambda: f"Cook {n:,} {rec}",
        "PreserveCookingItem": lambda: f"Save {n:,} ingredients",
        "ArtisanCreateRecipe": lambda: f"Make {n:,} {rec}",
        "ArtisanCreateRecipeGoalCategory": lambda: f"Make {n:,} {rec}",
        "CombatEvadeAttacks": lambda: f"Evade {n:,} attacks{c}",
        "FarmingHarvestRecipe": lambda: f"Harvest {rec} {n:,} time{'s' if n != 1 else ''}",
        "FiremakingBurnRecipe": lambda: f"Burn {n:,} {rec}",
        "FishingFishRecipe": lambda: f"Fish at {rec} {n:,} times",
        "HerbloreBrewPotionGroup": lambda: f"Brew {n:,} {_nm(gd, d.get('PotionGroup'))} ({_nm(gd, d.get('Potency'))})",
        "HerbloreBrewPotionCategory": lambda: f"Brew {n:,} {_nm(gd, d.get('Category'))} ({_nm(gd, d.get('Potency'))})",
        "PreserveHerbloreItem": lambda: f"Save {n:,} {_nm(gd, d.get('Item')) or 'ingredients'}",
        "ArtisanPreserveItem": lambda: f"Save {n:,} {_nm(gd, d.get('Item')) or 'ingredients'}",
        "CombatDamageEnemy": lambda: f"Deal {n:,} damage{c}",
        "CombatHealFromAutoEat": lambda: f"Heal {n:,} HP from auto-eat{c}",
        "CombatDamageNegatedByWard": lambda: f"Block {n:,} damage with Ward",
        "CombatStealHitpoints": lambda: f"Steal {n:,} HP{c}",
        "CombatDamageDealtByEffect": lambda: f"Deal {n:,} damage with effects{c}",
        "HuntingTrapAnimalLocation": lambda: f"Trap {n:,} animals in {_nm(gd, d.get('Location'))}",
        "MiningEarlyBreak": lambda: f"Break rocks early {n:,} times",
        "SpendPrayerCurrency": lambda: f"Spend {n:,} Prayer points{c}",
        "RanchingPetAnimal": lambda: f"Pet animals {n:,} times",
        "ArtisanSkipStep": lambda: f"Skip {n:,} steps",
        "CombatSingleHitDamage": lambda: f"Hit {d.get('MinDamage', 0):,}+ damage {n:,} times{c}",
        "CombatApplyEffect": lambda: f"Apply {_nm(gd, d.get('Effect'))} {n:,} times{c}",
        "ThievingPickpocketTargetType": lambda: f"Pickpocket {n:,} {_nm(gd, d.get('TargetType'))}s"
                                                + (f" in {_nm(gd, d.get('Location'))}" if d.get("Location") else ""),
        "WoodcuttingInstantCut": lambda: f"Instantly cut trees {n:,} times",
        "WoodcuttingDamageTree": lambda: f"Deal {n:,} damage to trees",
    }
    if t in simple:
        return simple[t]()
    text, _ = describe_goal(gd, {"Type": t, "Data": d})
    return text if text != t else f"{_camel(t)} ({n:,})"


# Statistic name endings -> verb, for condition tasks like "gain 7,000 Wool"
_STAT_VERB = [("ItemGained", "Gain"), ("ItemFound", "Find"), ("Completed", "Complete"),
              ("Created", "Make"), ("Caught", "Catch"), ("Killed", "Kill"), ("Harvested", "Harvest")]


def task_text(gd, task):
    """A readable line for any Mastery Guild task."""
    t, d, skill = task["check_type"], task["check_json"] or {}, task["skill_id"]
    if task["kind"] == "goal":
        return goal_text(gd, t, d, skill)
    if t == "Level":
        return f"Reach level {d.get('Level')}"
    if t == "PetUnlocked":
        return f"Find the pet {strip(d.get('Pet'))}"
    if task["kind"] == "trigger":
        if t == "EquipmentItemEquipped" or t == "ToolbeltItemEquipped":
            return f"Equip {_nm(gd, d.get('Item'))}"
        return f"{_camel(t)} (one-off)"
    if d.get("Statistic"):
        # e.g. Statistic AgilityItemGained + Item ArenaRewardToken + Value 2500
        stat = strip(d["Statistic"]).replace(skill, "", 1)
        key = next((v for k, v in d.items() if k not in ("Statistic", "Component")
                    and isinstance(v, str) and v.startswith("MelvorBase:")), None)
        target, v = _nm(gd, key), d.get("Value", 1)
        for end, verb in _STAT_VERB:
            if stat.endswith(end) and target:
                return f"{verb} {v:,} {target}" if verb != "Complete" else f"Complete {target} {v:,} times"
        return f"{_camel(stat).strip()}{' ' + target if target else ''}: {v:,}"
    if t == "AgilityNumTechniquesLevel":
        return f"Get {d.get('NumTechniques')} techniques to level {d.get('Level')}"
    text, _ = describe_goal(gd, {"Type": t, "Data": d})     # AgilityTechniqueLevel, node counts...
    if text != t:
        return text
    if "Count" in d:
        return f"{_camel(t)}: {d['Count']}"
    return _camel(t)


def _task_fraction(task, profile):
    """How far along an unfinished task is, 0..1, or None if we can't tell.
    Goals keep their progress in the save; conditions are compared with
    your current level or statistic."""
    d = task["check_json"] or {}
    skill = task["skill_id"]
    if task["kind"] == "goal":
        saved = profile["mastery_guild"].get(skill, {}).get(task["task_id"], {})
        need = d.get("MaxProgress") or 0
        return min(1.0, (saved.get("progress") or 0) / need) if need else None
    if task["kind"] != "condition":
        return None                     # one-off triggers: done or not, no progress
    t = task["check_type"]
    if t == "Level":
        comp = strip((d.get("Component") or {}).get("Entity")) or skill
        xp = profile["skills"].get(comp, {}).get("xp", 0)
        return min(1.0, xp / max(1, xp_for(d.get("Level", 1))))
    if t == "ValueStatistic":
        return min(1.0, be._value_stat(profile, strip(d["Statistic"])) / max(1, d.get("Value", 1)))
    if d.get("Statistic"):
        stat = profile["item_stats"].get(strip(d["Statistic"])) or {}
        key = next((strip(v) for k, v in d.items() if k not in ("Statistic", "Component")
                    and isinstance(v, str) and v.startswith("MelvorBase:")), None)
        if key is None:
            return None
        return min(1.0, stat.get(key, 0) / max(1, d.get("Value", 1)))
    return None


def guild_closest(gd, profile, limit=20):
    """Unfinished tasks you're furthest along with, across every skill.
    These are the cheapest guild points to pick up."""
    out = []
    for s in skills(gd):
        for task in gd.guild_tasks[s]:
            if be._task_done(task, s, profile) is not False:
                continue                # done, or something we can't check
            frac = _task_fraction(task, profile)
            if frac is None or frac <= 0:
                continue
            out.append({"skill": s, "task": task_text(gd, task), "tier": task["category"],
                        "points": task["points"], "done": frac})
    out.sort(key=lambda r: -r["done"])
    return out[:limit]


# ---------------------------------------------------------------------
# 4. Items
# ---------------------------------------------------------------------

def _group(s):
    """Where an item mainly comes from, for grouping the list."""
    if s is None:
        return "No source yet"
    if s["kind"] == "skill":
        return s.get("skill") or "Skilling"
    return {"enemy": "Combat", "open": "Chests", "shop": "Shop",
            "quest": "Quest rewards", "dungeon": "Dungeons"}.get(s["kind"], KIND_LABEL.get(s["kind"], s["kind"]))


def hours_to_first(s):
    """Roughly how long until you get one of this item from this source.
    Shop = straight away (if you have the GP). Growing = one harvest."""
    if s["kind"] == "shop":
        return 0.0
    if s.get("timer"):
        return (s.get("cycle_ms") or 0) / 3_600_000
    rate = real_rate(s)
    return 1 / rate if rate else None


def item_rows(gd, profile, sources):
    """Every item the Completion Log counts: found?, how many, its quickest
    source you can do now (or the reason you can't), hours to the first one.
    For things you make, the time includes making the inputs you don't have
    in the bank (planner/sources.build_chain for one item)."""
    from planner.sources import build_chain
    found_counts = ((profile or {}).get("item_stats") or {}).get("BankItemFound") or {}
    bank = (profile or {}).get("bank") or {}
    out = []
    for i in eligible_items(gd):
        srcs = sources.get(i, [])
        can = [(hours_to_first(s), s) for s in srcs if s.get("can_do")]
        if i not in found_counts:
            # recipes need their inputs: time the whole chain instead
            for k, (h, s) in enumerate(can):
                if s["kind"] == "skill" and s.get("inputs") and h is not None:
                    try:
                        chain = build_chain(gd, sources, i, 1, bank)
                        if chain["steps"] and chain["steps"][0]["source"] is s:
                            can[k] = (h + max(0.0, chain["totals"]["hours"] - h), s)
                        else:
                            can[k] = (max(h, chain["totals"]["hours"]), s)
                    except Exception:   # an odd chain shouldn't break the page
                        pass
        can = [(h, s) for h, s in can if h is not None]
        if can:
            hrs, best = min(can, key=lambda x: x[0])
            locked = ""
        else:
            best = srcs[0] if srcs else None
            hrs = None
            locked = (best or {}).get("needs") or ("Locked" if best else "")
        out.append({"id": i, "name": gd.items[i]["name"], "found": i in found_counts,
                    "count": int(found_counts.get(i, 0)), "group": _group(best),
                    "how": (f"{best['name']}" + (f" ({best['detail']})" if best.get("detail") else "")) if best else "",
                    "kind": (best or {}).get("kind") if can else None,
                    "hrs": hrs, "locked": locked})
    return out


# ---------------------------------------------------------------------
# 5. Monsters
# ---------------------------------------------------------------------

def _dungeon_of(gd):
    """{enemy id: dungeon name} by looking for enemy ids inside each dungeon."""
    out = {}
    for did, raw in gd.combat.get("Dungeon", {}).items():
        text = json.dumps(raw)
        for eid in re.findall(r'"MelvorBase:([A-Za-z0-9_]+)"', text):
            if eid in gd.combat.get("Enemy", {}):
                out.setdefault(eid, raw.get("DisplayName") or did)
    return out


def monster_rows(gd, profile, enemy_rows):
    """Every monster the Completion Log counts: kills, where it lives, can you
    reach it, hours to the first kill. enemy_rows = the combat table rows."""
    kills = _kills(profile)
    by_id = {r["enemy"]: r for r in (enemy_rows or [])}
    areas = {}
    for raw in gd.combat.get("CombatArea", {}).values():
        for e in raw.get("Enemies", []):
            areas.setdefault(strip(e), raw.get("DisplayName"))
    dungeons = _dungeon_of(gd)
    out = []
    for eid in eligible_enemies(gd):
        raw = gd.combat["Enemy"][eid]
        row = by_id.get(eid)
        if row:
            where, reach = row["area"], bool(row["unlocked"])
        elif eid in areas:
            where, reach = areas[eid], None
        elif eid in dungeons:
            where, reach = f"Dungeon: {dungeons[eid]}", None
        else:
            where, reach = "Quest or event only", None
        out.append({"id": eid, "name": raw.get("DisplayName") or eid, "kills": int(kills.get(eid, 0)),
                    "where": where, "reachable": reach,
                    "danger": (row or {}).get("danger", ""),
                    "hrs": (1 / row["kills_hr"]) if row and row.get("kills_hr") else None})
    return out


# ---------------------------------------------------------------------
# 6. Fastest % gains
# ---------------------------------------------------------------------

def fastest_gains(cats, levels, guild_tasks, items, monsters, quests, pets, limit=10):
    """The next steps that raise the overall % most per hour.

    Every candidate gets: overall % it adds, rough hours, and % per hour.
    Things with no time estimate (quests, guild tasks) are shown separately
    by the page, so here we only rank what we can time."""
    unit = {c["key"]: c["unit_pct"] for c in cats}
    cand = []
    for c in levels:
        if c["hrs"]:
            cand.append({"category": "Skill Levels", "what": f"{c['skill']} level {c['level'] + 1}",
                         "how": c["how"], "pct": unit["levels"], "hrs": c["hrs"]})
    for r in items:
        # shop buys are listed on their own by the page (they cost GP, not time)
        if not r["found"] and r["hrs"] is not None and r["kind"] != "shop":
            cand.append({"category": "Items", "what": r["name"], "how": r["how"],
                         "pct": unit["items"], "hrs": r["hrs"]})
    for r in monsters:
        if not r["kills"] and r["reachable"] and r["hrs"] and r["danger"] in ("Safe", "Needs food"):
            cand.append({"category": "Monsters", "what": f"Kill a {r['name']}", "how": r["where"],
                         "pct": unit["monsters"], "hrs": r["hrs"]})
    for r in pets:
        if not r["found"] and r.get("hrs50"):
            cand.append({"category": "Pets", "what": f"{r['name']} (50% chance)", "how": r.get("how", ""),
                         # a 50% chance is worth half a pet on average
                         "pct": unit["pets"] / 2, "hrs": r["hrs50"]})
    for c in cand:
        # anything under a minute counts as a minute, so instant buys don't divide by zero
        c["per_hr"] = c["pct"] / max(c["hrs"], 1 / 60)
    cand.sort(key=lambda c: -c["per_hr"])
    out, per_cat = [], {}
    for c in cand:                      # at most 3 per category, so the list isn't all one thing
        if per_cat.get(c["category"], 0) < 3:
            out.append(c)
            per_cat[c["category"]] = per_cat.get(c["category"], 0) + 1
    return out[:limit]
