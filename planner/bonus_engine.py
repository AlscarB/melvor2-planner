"""
bonus_engine.py - from a save file to YOUR rates.

Steps:
  1. guild_rank()        work out your Mastery Guild rank in each skill
  2. active_bonuses()    list every bonus you currently have, and where from
  3. mods_for_action()   add up the bonuses that apply to one action
  4. personal_rates()    re-run the rate maths for every action with those totals

HOW BONUSES STACK (Components/Experience/ExperienceStats.cs and every *Stats.cs):
  Bonuses of the same type are ADDED together first (two +2% XP = +4%),
  then used once in the formula, e.g. XP = (base + flat) * (1 + percent).

WHAT ISN'T COUNTED YET (reported, never silently dropped):
  - Bonuses with a condition ("while wearing X", "during an event")
  - Bonus types the rate maths doesn't use yet
  - Mastery Guild tasks the save can't confirm (e.g. combat kill counts)
"""
import math
from collections import defaultdict

from planner import mechanics as m
from planner.mechanics import Mods, strip


# ---------------------------------------------------------------------
# 1. Mastery Guild rank
# ---------------------------------------------------------------------

def _task_done(task, skill, profile):
    """True / False if we can tell from the save, None if we can't.
    Each case mirrors how the game checks that task type."""
    kind, check = task["kind"], task["check_json"]
    saved = profile["mastery_guild"].get(skill, {}).get(task["task_id"], {})

    if kind == "goal":                 # progress goal, e.g. "cut 200 Normal Trees"
        return bool(saved.get("goal_complete"))
    if kind == "trigger":              # one-off event, e.g. "find a rare item"
        return bool(saved.get("trigger_met"))

    t = task["check_type"]
    if t == "Level":
        target = strip(check["Component"]["Entity"])
        return profile["skills"].get(target, {}).get("level", 1) >= check["Level"]
    if t == "PetUnlocked":
        target = strip(check["Component"]["Entity"])
        return bool(profile["pets"].get(target, {}).get(strip(check["Pet"])))
    if t in ("AstrologyMinorNodeUnlockCount", "AstrologyMajorNodeUnlockCount"):
        key = "minor_nodes" if "Minor" in t else "major_nodes"
        if check.get("Constellation"):
            c = profile["astrology"].get(strip(check["Constellation"]), {})
            have = len(c.get(key, []))
        else:                                   # "unlock N nodes in Astrology" (any constellation)
            have = sum(len(c[key]) for c in profile["astrology"].values())
        return have >= check.get("Count", 1)
    if t == "ValueStatistic":
        stat = strip(check["Statistic"])
        return _value_stat(profile, stat) >= check.get("Value", 1)
    if t.endswith("Statistic") and check.get("Statistic"):
        # Every other "...Statistic" check looks up one entry in a dictionary
        # statistic: e.g. ItemStatistic -> Item, AstrologyEventStatistic -> Event,
        # SlayerMasterStatistic -> Master. The key is the other ID in the check.
        stat = profile["item_stats"].get(strip(check["Statistic"]))
        key = next((strip(v) for k, v in check.items()
                    if k not in ("Statistic", "Component") and isinstance(v, str) and v.startswith("MelvorBase:")), None)
        if stat is None or key is None:
            return False if key else None
        return stat.get(key, 0) >= check.get("Value", 1)
    return None


def _value_stat(profile, stat):
    """A single-number statistic. Most are saved; a few are worked out live
    by the game from other data (Entities/Astrology/Statistics/*.cs)."""
    if stat == "AstrologyTotalMajorNodesUnlocked":
        return sum(len(c["major_nodes"]) for c in profile["astrology"].values())
    if stat == "AstrologyTotalMinorNodesUnlocked":
        return sum(len(c["minor_nodes"]) for c in profile["astrology"].values())
    if stat == "AstrologyTotalKnowledge":
        return sum(c["knowledge"] for c in profile["astrology"].values())
    return profile["value_stats"].get(stat, 0)


def guild_rank(gd, profile, skill):
    """Returns (rank row, points, total points, tasks we couldn't check)."""
    tasks = gd.guild_tasks.get(skill, [])
    ranks = gd.guild_ranks.get(skill, [])
    if not ranks:
        return None, 0, 0, 0
    total = sum(t["points"] for t in tasks)
    points = unknown = 0
    for t in tasks:
        done = _task_done(t, skill, profile)
        if done:
            points += t["points"]
        elif done is None:
            unknown += 1
    # MasteryGuildComponent.GetRankForPoints: highest rank whose
    # ceil(total * percent) you've reached
    current = ranks[0]
    for r in ranks[1:]:
        if points >= math.ceil(total * r["pct_required"]):
            current = r
        else:
            break
    return current, points, total, unknown


# ---------------------------------------------------------------------
# 2. Every bonus you have
# ---------------------------------------------------------------------

def active_bonuses(gd, profile, rank_overrides=None):  # noqa: C901 - one section per source
    """Return [(bonus row, multiplier, 'where it came from')].
    rank_overrides lets the website user fix a guild rank we got wrong:
    {skill: rank_id}."""
    rank_overrides = rank_overrides or {}
    have = defaultdict(dict)          # source_type -> {source_id: (multiplier, label)}

    # Astrology: every unlocked node, plus the per-minor-node bonus
    for cid, c in profile["astrology"].items():
        for node in c["minor_nodes"] + c["major_nodes"]:
            have["astro_node"][node] = (1, f"Astrology node {node}")
        if c["minor_nodes"]:
            have["astro_minor"][cid] = (len(c["minor_nodes"]), f"{cid}: {len(c['minor_nodes'])} minor nodes")

    # Shop upgrades: each purchase counts (some can be bought more than once)
    for pid, times in profile["shop"].items():
        have["shop"][pid] = (times, f"Shop: {pid}" + (f" x{times}" if times > 1 else ""))

    # Pets
    for skill, pets in profile["pets"].items():
        for pet, unlocked in pets.items():
            if unlocked:
                have["pet"][pet] = (1, f"Pet: {pet}")

    # Toolbelt (skilling gear, tools, potions) and combat equipment
    for skill, slots in profile["toolbelt"].items():
        for slot in slots.values():
            if slot["item"]:
                have["toolbelt"][slot["item"]] = (1, f"{skill} toolbelt: {slot['item']}")
    for slot in profile["equipment"].values():
        if slot["item"]:
            have["equipment"][slot["item"]] = (1, f"Equipped: {slot['item']}")

    # Mastery Guild: every rank bonus at or below your rank
    your_rank_order = {}
    for skill, ranks in gd.guild_ranks.items():
        if skill in rank_overrides:
            order = next((r["rank_order"] for r in ranks if r["rank_id"] == rank_overrides[skill]), 0)
        else:
            rank, *_ = guild_rank(gd, profile, skill)
            order = rank["rank_order"] if rank else 0
        for r in ranks:
            your_rank_order[r["rank_id"]] = (skill, r["rank_order"] <= order)
    for gid, rank_id in gd.guild_bonus_rank.items():
        skill, unlocked = your_rank_order.get(rank_id, (None, False))
        if unlocked:
            have["guild"][gid] = (1, f"Mastery Guild: {gid}")

    out = []
    for b in gd.bonuses:
        hit = have[b["source_type"]].get(b["source_id"])
        if hit:
            out.append((b, hit[0], hit[1]))
    return out


# ---------------------------------------------------------------------
# 3. Which bonuses apply to one action
# ---------------------------------------------------------------------

# 'All skills' stat groups we know how to apply, and the stat they add to
STAT_GROUPS = {"GlobalPercentXpGained": "PercentXPGained"}


def _primary_item(action):
    raw = action["raw"]
    if raw.get("Product"):
        return strip(raw["Product"]["Item"])
    if raw.get("Products"):
        return strip(raw["Products"][0]["Item"])
    return None


# Bonus types that target one random drop (e.g. +chance of Bird Nests per hit).
# When these name an Item, it's the DROP they mean, not the action's main product.
ITEM_SCOPED = {"FlatOnHitItemChance", "PercentOnHitItemChance", "FlatOnHitItemQuantity",
               "FlatOnCutItemChance", "PercentOnCutItemChance", "FlatOnCutItemQuantity"}


def _random_items(action):
    raw = action["raw"]
    return {strip(p["Item"]) for key in ("RandomProductsPerHit", "RandomProductsPerCut")
            for p in raw.get(key, []) or []}


def _matches(bonus, action):
    """Does this bonus's target (LocalContext) cover this action?
    Every narrower target that's set must match, the same way the game's
    ModifierContext checks do. Targets we can't check yet = no match."""
    if bonus["ctx_skill"] and bonus["ctx_skill"] != action["skill_id"]:
        return False
    raw = action["raw"]
    for key, want in bonus["ctx_json"].items():
        if key == "Recipe" or key == "Constellation":
            have = action["game_id"]
        elif key == "Category":
            have = strip(raw.get("Category"))
        elif key == "Subcategory":
            have = strip(raw.get("Subcategory"))
        elif key == "RecipeType":
            have = strip(raw.get("RecipeType"))
        elif key == "Item":
            if bonus["stat_name"] in ITEM_SCOPED:
                if want in _random_items(action):
                    continue
                return False
            have = _primary_item(action)
        else:
            return False     # e.g. a farming plot or hunting location: not modelled yet
        if have != want:
            return False
    return True


def mods_for_action(action, active):
    """Add up every active bonus that applies to this action.
    Returns (Mods, [(stat, value, label)] used, [(stat, label, reason)] not applied)."""
    mods = Mods()
    used, skipped = [], []
    for b, mult, label in active:
        stat = b["stat_name"] or STAT_GROUPS.get(b["stat_group"])
        if stat is None:
            continue                                    # combat-only group etc.
        if b["stat_group"] and not b["stat_name"]:
            applies = True                              # 'all skills' bonus
        else:
            applies = _matches(b, action)
        if not applies:
            continue
        # Only report a skipped bonus if it's aimed at THIS skill. Bonuses
        # aimed at nothing in particular (e.g. combat healing) would
        # otherwise show up as noise on every action.
        targets_this_skill = b["ctx_skill"] == action["skill_id"]
        if b["condition_json"]:
            if targets_this_skill:
                skipped.append((stat, label, "only in certain situations"))
            continue
        if stat not in m.USED_STATS:
            if targets_this_skill:
                skipped.append((stat, label, "bonus type not in the maths yet"))
            continue
        key = stat
        if stat in ITEM_SCOPED and "Item" in b["ctx_json"]:
            # Stored per drop, e.g. 'FlatOnHitItemChance@BirdNest'; mechanics.py reads it
            key = f"{stat}@{b['ctx_json']['Item']}"
        mods[key] += b["value"] * mult
        used.append((stat, b["value"] * mult, label))
    return mods, used, skipped


# ---------------------------------------------------------------------
# 4. Your rates for every action
# ---------------------------------------------------------------------

def _value(gd, rates):
    """GP per cycle: items made minus items used (at bank sell prices) plus coins."""
    sell = lambda i: (gd.items.get(i) or {}).get("sell_gp", 0)  # noqa: E731
    made = sum(q * sell(i) for i, _, _, q in rates["outputs"])
    used = sum(q * sell(i) for i, q in rates["inputs"])
    return made - used + rates["gp"]


def limited_items(gd):
    """Items no skill can make (boss drops, quest items...). Recipes that need
    them look great on paper but can't be repeated for an hour."""
    made = set()
    for a in gd.actions:
        handler = m.HANDLERS[a["source_type"]][1]
        made.update(i for i, *_ in handler(a["raw"])["outputs"])
    return {i for i in gd.items if i not in made}


def personal_rates(gd, profile=None, rank_overrides=None, only_skill=None, limited=None):
    """One row per action: base and YOUR rates, plus what changed them.
    profile=None gives plain base rates (for visitors without a save)."""
    active = active_bonuses(gd, profile, rank_overrides) if profile else []
    limited = limited if limited is not None else set()
    rows = []
    for a in gd.actions:
        if only_skill and a["skill_id"] != only_skill:
            continue
        handler = m.HANDLERS[a["source_type"]][1]
        level = profile["skills"].get(a["skill_id"], {}).get("level", 1) if profile else None
        base = handler(a["raw"])
        mods, used, skipped = mods_for_action(a, active)
        mine = handler(a["raw"], mods, level)
        if not mine["cycle_ms"]:
            continue
        per_hr = 3_600_000 / mine["cycle_ms"]
        base_per_hr = 3_600_000 / base["cycle_ms"]
        gp_cycle = _value(gd, mine)
        rows.append({
            "action_id": a["action_id"], "skill": a["skill_id"], "name": a["name"],
            "game_id": a["game_id"], "category": a["category"], "icon_path": a["icon_path"],
            "level_req": a["level_req"], "can_do": level is None or level >= a["level_req"],
            "base_xp_hr": round(base["xp"] * base_per_hr),
            "xp_hr": round(mine["xp"] * per_hr),
            "base_gp_hr": round(_value(gd, base) * base_per_hr),
            "gp_hr": round(gp_cycle * per_hr),
            # XP for each GP you burn (only when the action costs money)
            "xp_per_gp": round(mine["xp"] / -gp_cycle, 3) if gp_cycle < 0 else None,
            "has_limited_input": any(i in limited for i, _ in mine["inputs"]),
            "success_chance": mine["success_chance"],
            "cycle_ms": mine["cycle_ms"], "xp_per_cycle": mine["xp"],
            "inputs": mine["inputs"], "outputs": mine["outputs"], "coins_per_cycle": mine["gp"],
            "extra": mine["extra"], "note": mine["note"],
            "bonuses_used": used, "bonuses_skipped": skipped,
        })
    return rows


# ---------------------------------------------------------------------
# 5. Astrology node advisor
# ---------------------------------------------------------------------

def _best(rows, key):
    """Best value of `key` among actions you can repeat right now."""
    vals = [r[key] for r in rows if r["can_do"] and not r["has_limited_input"]]
    return max(vals) if vals else 0


def node_options(gd, profile, rank_overrides=None, limited=None):
    """Every Astrology node you could unlock next, and what it would do for you.

    How unlocking works (Entities/Astrology/ActiveAstrologyConstellation.cs):
      - Minor nodes unlock by COUNT: your Nth minor node needs the Nth
        knowledge threshold, and you choose which node it is.
      - Major nodes: one per 4 minor nodes unlocked, again your choice.
    For each choice we re-run your rates with that node added and compare the
    best XP/hr and GP/hr in the skill it boosts."""
    import copy
    limited = limited if limited is not None else set()
    astro_level = profile["skills"].get("Astrology", {}).get("level", 1)
    by_node = defaultdict(list)
    for b in gd.bonuses:
        if b["source_type"] == "astro_node":
            by_node[b["source_id"]].append(b)

    # Knowledge per hour for each constellation at your current rates
    astro_rows = {r["game_id"]: r for r in personal_rates(gd, profile, rank_overrides, "Astrology", limited)}
    before_cache = {}

    def best_for(skill, prof):
        rows = personal_rates(gd, prof, rank_overrides, skill, limited)
        return _best(rows, "xp_hr"), _best(rows, "gp_hr")

    out = []
    for cid, c in gd.constellations.items():
        if c["astro_level_req"] > astro_level:
            continue
        state = profile["astrology"].get(cid, {"knowledge": 0, "minor_nodes": [], "major_nodes": []})
        nodes = [n for n in gd.nodes.values() if n["constellation_id"] == cid]
        minors_have, majors_have = len(state["minor_nodes"]), len(state["major_nodes"])

        # Knowledge needed for the next minor unlock (the (n+1)th threshold)
        thresholds = {n["unlock_order"]: n["unlock_knowledge"] for n in nodes if n["node_type"] == "Minor"}
        next_need = thresholds.get(minors_have + 1)
        kph = (astro_rows.get(cid) or {}).get("extra", {}).get("knowledge_per_hr", 0)

        candidates = []
        if next_need is not None:
            left = max(0.0, next_need - state["knowledge"])
            candidates += [(n, "Minor", left) for n in nodes
                           if n["node_type"] == "Minor" and n["node_id"] not in state["minor_nodes"]]
        if majors_have < 4 and minors_have >= 4 * (majors_have + 1):
            candidates += [(n, "Major", 0.0) for n in nodes
                           if n["node_type"] == "Major" and n["node_id"] not in state["major_nodes"]]

        for node, kind, knowledge_left in candidates:
            bonuses = by_node.get(node["node_id"], [])
            skills = sorted({b["ctx_skill"] for b in bonuses if b["ctx_skill"]})
            measured = [s for s in skills if gd.skills.get(s, {}).get("rates_supported")]
            trial = copy.deepcopy(profile)
            t_state = trial["astrology"].setdefault(cid, {"knowledge": 0, "minor_nodes": [], "major_nodes": []})
            t_state["minor_nodes" if kind == "Minor" else "major_nodes"].append(node["node_id"])

            xp_gain = gp_gain = None
            for s in measured:
                if s not in before_cache:
                    before_cache[s] = best_for(s, profile)
                bx, bg = before_cache[s]
                ax, ag = best_for(s, trial)
                xp_gain = max(xp_gain or 0, (ax / bx - 1) if bx else 0)
                gp_gain = max(gp_gain or 0, (ag / bg - 1) if bg > 0 else 0)
            out.append({
                "constellation": cid, "node": node["node_id"], "type": kind,
                "skills": ", ".join(skills) or "-",
                "bonus": "; ".join(f"{b['stat_name'] or b['stat_group']} {b['value']:+g}" for b in bonuses) or node["description"] or "-",
                "best_xp_gain": xp_gain, "best_gp_gain": gp_gain,
                "measured": bool(measured),
                "knowledge_left": knowledge_left,
                "hours": (knowledge_left / kph) if kph and knowledge_left else 0.0,
            })
    return out
