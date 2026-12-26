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
import re
from collections import defaultdict

from planner import mechanics as m
from planner.mechanics import Mods, strip, clamp01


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

    return condition_met(task["check_type"], check, profile)


def quest_step_active(profile, check):
    """Is this quest step (and goal, for QuestTaskGoalActive) active right now?
    Uses the full quest progress from the save. Older parsed saves without
    it: in progress counts as "maybe" (None); not started or finished = no."""
    qid = strip(check.get("Quest"))
    state = profile.get("quests", {}).get(qid, "Unstarted")
    if state != "InProgress":
        return False
    prog = (profile.get("quest_progress") or {}).get(qid)
    if not prog or not prog.get("steps"):
        return None
    step = (prog["steps"] or {}).get(str(check.get("Step", 0)))
    if not step or step.get("state") != "Active":
        return False
    goal_id = check.get("GoalId")
    if goal_id is None or check.get("Task") is None:
        return True
    task = (step.get("tasks") or {}).get(str(check["Task"])) or {}
    goal = (task.get("goals") or {}).get(str(goal_id))
    return bool(goal and not goal["complete"])


def condition_met(t, check, profile, gd=None, rank_overrides=None):
    """Check one game condition against a save: True, False, or None if we
    can't tell from the save. Used for Mastery Guild tasks AND for the extra
    unlock requirements on actions (e.g. 'complete Ashen Lands Trail 50 times').
    Each case mirrors the game's own condition class of the same name."""
    if t == "Level":
        target = strip(check["Component"]["Entity"])
        return profile["skills"].get(target, {}).get("level", 1) >= check["Level"]
    if t == "QuestStepActive" or t == "QuestTaskGoalActive":
        return quest_step_active(profile, check)
    if t == "QuestComplete":
        # Completed (rewards not claimed yet) counts: the game checks the quest is finished
        return profile.get("quests", {}).get(strip(check.get("Quest")), "Unstarted") in ("Completed", "Claimed")
    if t == "EquipmentItemEquipped":
        item = strip(check.get("Item"))
        return any(v.get("item") == item for v in profile.get("equipment", {}).values())
    if t == "PetUnlocked":
        target = strip(check["Component"]["Entity"])
        return bool(profile["pets"].get(target, {}).get(strip(check["Pet"])))
    if t == "ShopPurchase":
        return profile["shop"].get(strip(check["ShopPurchase"]), 0) >= check.get("Amount", 1)
    if t == "ToolbeltItemEquipped":
        skill = strip(check["Component"]["Entity"])
        item = strip(check["Item"])
        return any(slot["item"] == item for slot in profile["toolbelt"].get(skill, {}).values())
    if t in ("AstrologyMajorNodeUnlocked", "AstrologyMinorNodeUnlocked"):
        node = strip(check.get("MajorNode") or check.get("MinorNode") or check.get("Node"))
        key = "major_nodes" if "Major" in t else "minor_nodes"
        return any(node in c[key] for c in profile["astrology"].values())
    if t == "MasteryGuildRank" and gd is not None:
        skill = strip(check["Component"]["Entity"])
        ranks = gd.guild_ranks.get(skill, [])
        need = next((r["rank_order"] for r in ranks if r["rank_id"] == strip(check["Rank"])), None)
        if need is None:
            return None
        if rank_overrides and skill in rank_overrides:
            have = next((r["rank_order"] for r in ranks if r["rank_id"] == rank_overrides[skill]), 0)
        else:
            rank, *_ = guild_rank(gd, profile, skill)
            have = rank["rank_order"] if rank else 0
        return have >= need
    if t in ("AstrologyMinorNodeUnlockCount", "AstrologyMajorNodeUnlockCount"):
        key = "minor_nodes" if "Minor" in t else "major_nodes"
        if check.get("Constellation"):
            c = profile["astrology"].get(strip(check["Constellation"]), {})
            have = len(c.get(key, []))
        else:                                   # "unlock N nodes in Astrology" (any constellation)
            have = sum(len(c[key]) for c in profile["astrology"].values())
        return have >= check.get("Count", 1)
    if t == "ValueStatistic":
        return _value_stat(profile, strip(check["Statistic"])) >= check.get("Value", 1)
    if check.get("Statistic"):
        # Every other "...Statistic" check looks up one entry in a dictionary
        # statistic: ItemStatistic -> Item, AstrologyEventStatistic -> Event,
        # AgilityCourseStatistic -> Course, SlayerMasterStatistic -> Master...
        stat = profile["item_stats"].get(strip(check["Statistic"]))
        key = next((strip(v) for k, v in check.items()
                    if k not in ("Statistic", "Component") and isinstance(v, str) and v.startswith("MelvorBase:")), None)
        if key is None:
            return None
        return (stat or {}).get(key, 0) >= check.get("Value", 1)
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
        # ---- Hunting targets
        elif key == "Animal":
            have = raw.get("AnimalId") or action["game_id"]
        elif key == "Tool" or key == "TrapType":
            have = strip(raw.get(key))
        elif key == "Location" and action["skill_id"] == "Hunting":
            have = raw.get("LocationId")
        # ---- Agility targets
        elif key == "Location" and action["skill_id"] == "Agility":
            have = strip(raw.get("Category"))
        elif key == "Course":
            have = raw.get("CourseId")
        elif key == "Path":
            have = action["game_id"]
        elif key in ("Obstacle", "Technique"):
            # Aimed at single obstacles: applies if the path has one, and
            # mechanics.py applies it only to those obstacles (see mods_for_action)
            field = "Id" if key == "Obstacle" else "Technique"
            if any(strip(o.get(field)) == want for o in raw.get("Obstacles", [])):
                continue
            return False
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
        elif "Obstacle" in b["ctx_json"]:
            key = f"{stat}@{b['ctx_json']['Obstacle']}"           # one Agility obstacle
        elif "Technique" in b["ctx_json"]:
            key = f"{stat}@tech:{b['ctx_json']['Technique']}"     # obstacles of one technique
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


def _describe(t, check):
    """Plain-English version of a requirement, for the website."""
    name = lambda v: re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", strip(v) or "")  # noqa: E731
    if t == "Level":
        return f"{strip(check['Component']['Entity'])} level {check['Level']}"
    if t == "ShopPurchase":
        return f"Buy {name(check['ShopPurchase'])} from the shop"
    if t == "ToolbeltItemEquipped":
        return f"{name(check['Item'])} in your {strip(check['Component']['Entity'])} toolbelt"
    if t.startswith("AstrologyMajorNode") or t.startswith("AstrologyMinorNode"):
        node = check.get("MajorNode") or check.get("MinorNode") or check.get("Node")
        return f"Unlock Astrology node {name(node)}"
    if t == "MasteryGuildRank":
        return f"Reach {name(check['Rank'])} in the Mastery Guild"
    if t == "AgilityCourseStatistic":
        return f"Complete {name(check.get('Course'))} {check.get('Value', 1)} times in Agility"
    if t == "AstrologyEventStatistic":
        return f"Observe the {name(check.get('Event'))} Astrology event"
    if t == "HuntingAnimalSpecies":
        return f"Trap {check.get('Value', 1):,} {name(check.get('Species'))} in Hunting"
    if t == "SlayerMasterStatistic":
        return f"Complete {check.get('Value', 1):,} Slayer tasks from {name(check.get('Master'))}"
    if t == "EquipmentItemEquipped":
        return f"Wear a {name(check.get('Item'))}"
    if t in ("QuestStepActive", "QuestTaskGoalActive"):
        return f"Only during quest {strip(check.get('Quest'))} (step {(check.get('Step') or 0) + 1})"
    if t == "QuestComplete":
        return f"Complete the quest {strip(check.get('Quest'))}"
    if t == "EnemyStatistic":
        stat = strip(check.get("Statistic"))
        what = "Slayer task(s) on" if stat == "EnemyTasksCompleted" else "kill(s) of"
        if stat == "EnemyKilled":
            what = "kill(s) of"
        return f"Complete {check.get('Value', 1):,} {what} {name(check.get('Enemy'))}"
    if t == "ItemStatistic":
        if strip(check.get("Statistic")) == "BankItemFound" and check.get("Value", 1) == 1:
            return f"Find a {name(check.get('Item'))}"
        stat = name(check.get("Statistic")).replace("Item Gained", "").strip()
        return f"Get {check.get('Value', 1):,} {name(check.get('Item'))} from {stat}"
    return name(t)


def _short(t, check, in_bank=False):
    """A few-word version of _describe, so it fits in a table cell.
    The full sentence is shown under the table and on the Action detail page."""
    name = lambda v: re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", strip(v) or "")  # noqa: E731
    if t == "Level":
        return f"{strip(check['Component']['Entity'])} {check['Level']}"
    if t == "ShopPurchase":
        return f"Shop: {name(check['ShopPurchase'])}"
    if t == "ToolbeltItemEquipped":
        return f"Equip {name(check['Item'])} (bank)" if in_bank else f"Toolbelt: {name(check['Item'])}"
    if t.startswith("AstrologyMajorNode") or t.startswith("AstrologyMinorNode"):
        return f"Node: {name(check.get('MajorNode') or check.get('MinorNode') or check.get('Node'))}"
    if t == "MasteryGuildRank":
        return f"Guild: {name(check['Rank'])}"
    if t == "AgilityCourseStatistic":
        return f"Agility: {name(check.get('Course'))} x{check.get('Value', 1)}"
    if t == "AstrologyEventStatistic":
        return f"Event: {name(check.get('Event'))}"
    if t == "HuntingAnimalSpecies":
        return f"Trap: {name(check.get('Species'))}"
    if t == "SlayerMasterStatistic":
        return f"{check.get('Value', 1)} tasks: {name(check.get('Master'))}"
    if t == "EquipmentItemEquipped":
        return f"Wear: {name(check.get('Item'))}"
    if t in ("QuestStepActive", "QuestTaskGoalActive"):
        return f"Quest only: {strip(check.get('Quest'))}"
    if t == "QuestComplete":
        return f"Quest: {strip(check.get('Quest'))}"
    if t == "EnemyStatistic":
        stat = strip(check.get("Statistic"))
        return f"{'Slayer task' if stat == 'EnemyTasksCompleted' else 'Kill'}: {name(check.get('Enemy'))}"
    if t == "ItemStatistic":
        if strip(check.get("Statistic")) == "BankItemFound" and check.get("Value", 1) == 1:
            return f"Find: {name(check.get('Item'))}"
        return f"{check.get('Value', 1):,}x {name(check.get('Item'))}"
    return name(t)


def _course_time(check, profile, course_laps):
    """For 'complete course X N times': how many you still need and how long
    that takes at your best lap rate on that course. Returns text or ''."""
    if course_laps is None:
        return ""
    course = strip(check.get("Course"))
    done = (profile["item_stats"].get(strip(check.get("Statistic"))) or {}).get(course, 0)
    left = max(0, check.get("Value", 1) - done)
    laps = course_laps.get(course)
    if not isinstance(laps, (int, float)) or not laps:
        why = "; ".join(laps) if isinstance(laps, list) and laps else "locked"
        return f"{done:,.0f}/{check.get('Value', 1):,}, course needs {why}"
    hrs = left / laps
    when = f"{hrs * 60:.0f} min" if hrs < 1 else f"{hrs:.1f} hrs"
    return f"{done:,.0f}/{check.get('Value', 1):,}, ~{when}"


def check_requirements(action, profile, gd, rank_overrides=None, short=False, course_laps=None):
    """Can this player do this action? Checks the action's own requirements
    and its category's. Returns (status, [problems]):
      'ok'      everything met
      'equip'   only a toolbelt item is missing, and it's in your bank
      'locked'  something else is missing (or a level)
    short=True gives the few-word versions (for table cells) instead.
    course_laps = {Agility course: laps per hour} adds 'how long to unlock'
    to Agility course requirements.
    A requirement marked IsOr passes if it OR the one before it is met."""
    reqs = list(action["raw"].get("Requirements") or [])
    reqs += gd.category_reqs.get(strip(action["raw"].get("Category")) or "", None) or []
    status, problems = "ok", []
    # Quest-only actions: the game only shows them during certain quest steps
    # (DisplayRequirements). With the full quest progress from the save we
    # can tell exactly which step you're on; quest_step_active returns None
    # (= "maybe") only for saves read without it.
    steps = [q["Data"] for q in action["raw"].get("DisplayRequirements") or []
             if strip(q["Type"]) in ("QuestStepActive", "QuestTaskGoalActive")]
    if steps and not any(quest_step_active(profile, d) is not False for d in steps):
        qid = strip(steps[0]["Quest"])
        qname = gd.quest_names.get(qid, qid)
        qstate = profile["quests"].get(qid, "Unstarted")
        done = qstate in ("Completed", "Claimed")
        if short:
            problems.append(f"Quest only: {qname}" + (" (done)" if done else ""))
        elif done:
            problems.append(f"Only available during the quest {qname}, which you've finished")
        elif qstate == "InProgress":
            problems.append(f"Only available during step {steps[0].get('Step', 0) + 1} of the quest {qname}")
        else:
            problems.append(f"Only available during the quest {qname}, which you haven't started")
        status = "locked"
    prev_met = True
    for q in reqs:
        t, check = strip(q["Type"]), q.get("Data") or {}
        met = condition_met(t, check, profile, gd, rank_overrides)
        if check.get("IsOr") and prev_met:
            continue                                   # the alternative before it already passed
        prev_met = met is not False
        if met is not False:
            continue                                   # met, or something we can't check
        in_bank = t == "ToolbeltItemEquipped" and profile["bank"].get(strip(check["Item"]), 0) > 0
        if short:
            text = _short(t, check, in_bank)
        else:
            text = _describe(t, check)
            text = f"Equip {text} (it's in your bank)" if in_bank else text
        if t == "QuestComplete" and gd is not None:      # quest name instead of 'MQ8'
            qid = strip(check.get("Quest"))
            text = text.replace(qid, gd.quest_names.get(qid, qid))
        if t == "AgilityCourseStatistic":
            extra = _course_time(check, profile, course_laps)
            text += f" ({extra})" if extra else ""
        if in_bank:
            problems.append(text)
            status = "equip" if status == "ok" else status
        else:
            problems.append(text)
            status = "locked"
    return status, _tidy(problems)


def _tidy(problems):
    """Drop repeats, and when one skill's level is listed more than once
    (course + area, or animal + trapless) keep only the highest."""
    best = {}
    for p in problems:
        m_ = re.fullmatch(r"(\w+) (?:level )?(\d+)", p)
        if m_:
            best[m_.group(1)] = max(best.get(m_.group(1), 0), int(m_.group(2)))
    out = []
    for p in problems:
        m_ = re.fullmatch(r"(\w+) (?:level )?(\d+)", p)
        if m_ and int(m_.group(2)) != best[m_.group(1)]:
            continue
        if p not in out:
            out.append(p)
    return out


def limited_items(gd):
    """Items no skill can make (boss drops, quest items...). Recipes that need
    them look great on paper but can't be repeated for an hour."""
    made = set()
    for a in gd.actions:
        handler = m.HANDLERS[a["source_type"]][1]
        made.update(i for i, *_ in handler(a["raw"])["outputs"])
    return {i for i in gd.items if i not in made}


def player_context(action, profile):
    """What the maths needs to know about YOU for this action.
    Most skills only need your level. Agility needs your technique levels
    and shortcuts; Hunting needs this animal's journal level, your trap and
    bait. None = base rates (no save loaded)."""
    if not profile:
        return None
    level = profile["skills"].get(action["skill_id"], {}).get("level", 1)
    if action["skill_id"] == "Agility":
        return {"level": level,
                "techniques": {t: v["level"] for t, v in profile.get("techniques", {}).items()},
                "shortcuts": profile.get("agility_shortcuts", set())}
    if action["skill_id"] == "Hunting":
        raw = action["raw"]
        animal = raw.get("AnimalId") or action["game_id"]
        j = profile.get("hunting_journal", {}).get(animal, {})
        bank = profile.get("bank", {})
        # Best trap you own (the game also auto-picks from the end of the list)
        owned = [t["Id"] for t in raw.get("Traps", []) if bank.get(t["Id"], 0) > 0]
        bait = raw.get("PreferredBait")
        return {"level": level,
                "journal": j.get("level", 1), "discovered": j.get("discovered", True),
                "trap": owned[-1] if owned else None,
                "bait": bool(bait) and bank.get(strip(bait), 0) > 0}
    if action["skill_id"] == "Ranching":
        return ranch_habits(action["raw"], profile)
    return level


def ranch_habits(raw, profile, settings=None):
    """The ranch habits the maths assumes, unless the Ranch planner page
    overrides them (settings): treats you have in the bank are given, animals
    are petted, and the enclosure is the biggest one you can build, full."""
    settings = settings or {}
    bank = profile.get("bank", {}) if profile else {}
    treats = {strip(t["Item"]) for t in raw.get("Treats") or []}
    choice = settings.get("treats", "bank")
    if choice == "all":
        given = treats
    elif choice == "bank":
        given = {t for t in treats if bank.get(t, 0) > 0}
    else:
        given = set()
    # Biggest enclosure you meet the requirements for (any, for base rates)
    limits = []
    for e in raw.get("Enclosures", []):
        ok = profile is None or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, None) is not False
                                    for q in e["Requirements"])
        if ok:
            limits.append(e["Limit"])
    # None buildable yet: assume the first tier, so locked animals still compare fairly
    full = max(limits) if limits else min((e["Limit"] for e in raw.get("Enclosures", [])), default=1)
    pack = settings.get("pack")
    return {"treats": given, "petted": settings.get("petted", True),
            "pack": full if pack is None else min(pack, full), "enclosure_limit": full}


def enclosure_block(raw, profile, gd, short=False):
    """Ranching: you can only keep an animal if you can build at least one
    enclosure for it. If you can't, return what the first (easiest) one still
    needs, e.g. 'Trap 1 Tame Elk in Hunting' for the Elk Enclosure."""
    encs = raw.get("Enclosures") or []
    if not encs:
        return []
    for e in encs:
        if all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is not False
               for q in e["Requirements"]):
            return []
    first = encs[0]
    out = []
    for q in first["Requirements"]:
        t = strip(q["Type"])
        if condition_met(t, q.get("Data") or {}, profile, gd) is False:
            text = _short(t, q.get("Data") or {}) if short else _describe(t, q.get("Data") or {})
            out.append(f"{first['Name']}: {text}" if not short else f"Pen: {text}")
    return out


def _merge_pen(missing, block):
    """Add the enclosure's needs to an animal's list, skipping anything the
    animal already lists (same text, or a level in the same skill)."""
    out = list(missing)
    for b in block:
        core = b.split(": ", 1)[1] if ": " in b else b
        m_ = re.fullmatch(r"(\w+) (?:level )?(\d+)", core)
        if core in out or any(x.endswith(core) for x in out):
            continue
        if m_ and any(re.fullmatch(rf"{m_.group(1)} (?:level )?\d+", x) for x in out):
            continue                                   # animal already needs a level in that skill
        out.append(b)
    return out


def course_laps(gd, profile, rank_overrides=None):
    """Your best laps per hour on each Agility course you can run now
    (used to say how long an Agility-locked unlock will take)."""
    best, blocked = {}, {}
    for r in personal_rates(gd, profile, rank_overrides, "Agility", _laps={}):
        course = r["raw_course"]
        if r["unlock"] == "ok":
            best[course] = max(best.get(course, 0), r["extra"].get("laps_per_hr", 0))
        else:
            blocked[course] = r["missing_short"]
    # A course you can't run yet: remember what's stopping it instead
    return {c: best.get(c) or blocked.get(c, []) for c in set(best) | set(blocked)}


def farm_extras(gd, raw, setup):
    """Bonuses from your Farming setup (plot things the save can't tell us
    reliably, because they change with what you plant):
      watered  the category's watering bonus (+15 disease protection)
      compost  the compost's bonus while it's in the plot (Fertiliser +30% harvest)
      flowers  each fully grown flower's bonus to every plot (Sunflower +20 disease...)
    Returns [(stat, value, label)]."""
    if not setup:
        return []
    data = (gd.combat.get("FarmingSetup") or {}).get("all") or {}
    out = []
    if setup.get("watered") and raw.get("_CanWater"):
        out += [(st, v, "Watered plot") for st, v in raw.get("_Watering") or []]
    comp = (data.get("Compost") or {}).get(setup.get("compost") or "")
    if comp and raw.get("_CanCompost"):
        out += [(st, v, f"Compost: {comp['name']}") for st, v in comp["bonuses"]]
    for fid in setup.get("flowers") or []:
        f = (data.get("Flowers") or {}).get(fid)
        if f:
            out += [(st, v, f"Flower grown: {f['name']}") for st, v in f["bonuses"]]
    return out


# Kept on each rates row (row["chances"]) for the "How it works" pictures
CHANCE_STATS = ("DoublingChance", "PreservationChance", "FoodPreservationChance",
                "FlatProductQuantity", "PercentProductQuantity")

# FishingLocation.PriorityRequirements in the game data (the same for every zone)
PRIORITY_RANK = {"Component": {"Entity": "MelvorBase:Fishing", "Component": "MasteryGuild"},
                 "Rank": "MelvorBase:SkilledAngler"}


def _priority_unlocked(gd, profile, rank_overrides=None):
    """True if you can set a priority fish (Fishing guild rank Skilled Angler or higher)."""
    return bool(condition_met("MasteryGuildRank", PRIORITY_RANK, profile, gd, rank_overrides))


def personal_rates(gd, profile=None, rank_overrides=None, only_skill=None, limited=None, _laps=None,
                   farm_setup=None):
    """One row per action: base and YOUR rates, plus what changed them.
    profile=None gives plain base rates (for visitors without a save).
    farm_setup: {"watered", "compost", "flowers"} from the Farming setup box."""
    active = active_bonuses(gd, profile, rank_overrides) if profile else []
    limited = limited if limited is not None else set()
    # Lap rates are only worked out if something on this list needs them
    if profile and _laps is None:
        needs = any(strip(q["Type"]) == "AgilityCourseStatistic"
                    for a in gd.actions if not only_skill or a["skill_id"] == only_skill
                    for q in a["raw"].get("Requirements") or [])
        _laps = course_laps(gd, profile, rank_overrides) if needs else {}
    rows = []
    for a in gd.actions:
        if only_skill and a["skill_id"] != only_skill:
            continue
        handler = m.HANDLERS[a["source_type"]][1]
        level = player_context(a, profile)
        if profile:
            unlock, missing = check_requirements(a, profile, gd, rank_overrides, course_laps=_laps)
            _, missing_short = check_requirements(a, profile, gd, rank_overrides, short=True, course_laps=_laps)
            # Hunting with a trap: you need one of the right traps in your bank
            raw = a["raw"]
            if a["skill_id"] == "Hunting" and not raw.get("IsTrapless") and raw.get("Traps") \
                    and isinstance(level, dict) and level.get("trap") is None:
                first = raw["Traps"][0]["Name"]
                kind = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", strip(raw.get("TrapType"))).lower()
                better = f" (or a better {kind})" if len(raw["Traps"]) > 1 else ""
                missing.append(f"Get a {first}{better} into your bank")
                missing_short.append(f"Need trap: {first}")
                unlock = "locked"
            if a["skill_id"] == "Ranching":
                block = enclosure_block(raw, profile, gd)
                if block:
                    missing = _merge_pen(missing, block)
                    missing_short = _merge_pen(missing_short, enclosure_block(raw, profile, gd, short=True))
                    unlock = "locked"
        else:
            unlock, missing, missing_short = "ok", [], []
        base = handler(a["raw"])
        mods, used, skipped = mods_for_action(a, active)
        # Fishing: with the Skilled Angler rank you can set a priority fish (every zone
        # asks for it). Assume you'd pick the most valuable fish in that zone.
        if a["skill_id"] == "Fishing" and profile and _priority_unlocked(gd, profile, rank_overrides):
            fish_ids = {strip(p_["Item"]) for p_ in a["raw"].get("RandomProducts") or []}
            if len(fish_ids) >= 1:
                mods["_PriorityItem"] = max(fish_ids, key=lambda i: (gd.items.get(i) or {}).get("sell_gp", 0))
        if a["source_type"] == "FarmingRecipe":
            for stat, v, label in farm_extras(gd, a["raw"], farm_setup):
                mods[stat] += v
                used.append((stat, v, label))
        mine = handler(a["raw"], mods, level)
        if not mine["cycle_ms"]:
            continue
        per_hr = 3_600_000 / mine["cycle_ms"]
        base_per_hr = 3_600_000 / base["cycle_ms"]
        gp_cycle = _value(gd, mine)
        rows.append({
            "action_id": a["action_id"], "skill": a["skill_id"], "name": a["name"],
            "raw_course": a["raw"].get("CourseId"),
            "game_id": a["game_id"], "category": a["category"], "icon_path": a["icon_path"],
            "level_req": a["level_req"],
            # can_do = every requirement met (level, quests, shop, toolbelt items...)
            "can_do": unlock == "ok", "unlock": unlock, "missing": missing, "missing_short": missing_short,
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
            # The chance bonuses on this action, for the "How it works" pictures
            "chances": {k: round(float(mods[k]), 4) for k in CHANCE_STATS if mods[k]},
            "bonuses_used": used, "bonuses_skipped": skipped,
        })
        if a["skill_id"] == "Thieving":
            # Kept for the same-area pickpocket pass below
            sell = lambda i: (gd.items.get(i) or {}).get("sell_gp", 0)  # noqa: E731
            per_success = mine["successes_per_cycle"] or 1
            loot = [(i, k, c, q) for i, k, c, q in mine["outputs"] if k != "completion"]
            rows[-1]["_thief"] = {
                "spc": clamp01(mods["SameAreaPickpocketChance"]),
                "group": (a["category"], strip(a["raw"].get("RecipeType") or "")),
                "successes": per_success,
                # Loot of ONE successful pickpocket (no completion table, no XP)
                "loot": [(i, k, c, q / per_success) for i, k, c, q in loot],
                "value": (sum(q * sell(i) for i, _, _, q in loot) + mine["gp"]) / per_success,
            }
    _same_area_pickpocket(rows)
    return rows


def _same_area_pickpocket(rows):
    """ThievingActionComponent.cs: after a successful pickpocket,
    SameAreaPickpocketChance rolls; if it hits, every OTHER target in the
    same location with the same recipe type that you've unlocked is also
    pickpocketed, each with its own success chance (loot and coins only,
    no XP). Adds that extra loot to each Thieving row."""
    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        if "_thief" in r:
            groups[r["_thief"]["group"]].append(r)
    for members in groups.values():
        for r in members:
            t = r["_thief"]
            if not t["spc"]:
                continue
            others = [o for o in members if o is not r and o["can_do"]]
            if not others:
                continue
            per_cycle = t["spc"] * t["successes"]          # extra rolls per cycle of this target
            value = 0.0
            for o in others:
                s = o["success_chance"] or 1.0
                for i, k, c, q in o["_thief"]["loot"]:
                    r["outputs"].append((i, "same_area", c * s, q * s * per_cycle))
                value += s * o["_thief"]["value"] * per_cycle
            r["gp_hr"] = round(r["gp_hr"] + value * 3_600_000 / r["cycle_ms"])
            r["note"] += f", +{t['spc']:.0%} same-area steals"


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


# ---------------------------------------------------------------------
# 6. Agility technique targets
# ---------------------------------------------------------------------

def technique_targets(gd, profile, rows):
    """For each Agility technique: your level, the best place to train it,
    and the next levels that matter, i.e. the level where some path's
    obstacles of this technique reach 100% success.

    Success is 100% once level >= difficulty + 1 (ActiveAgilityObstacle.cs:
    gap = difficulty - level + 1, and any gap above 0 costs success).
    Technique levels cap at 40, so a difficulty of 40+ can never be 100%."""
    from planner.save_reader import technique_xp_for_level
    techs = profile.get("techniques", {}) if profile else {}
    by_id = {r["action_id"]: r for r in rows}
    out = []
    for tech in ("Climbing", "Jumping", "Evading", "Balancing", "Rappelling"):
        level = techs.get(tech, {}).get("level", 1)
        xp_now = techs.get(tech, {}).get("xp", 0.0)
        # Best place to train it that you can run now
        key = f"{tech}_xp_per_hr"
        trainers = [r for r in rows if r["skill"] == "Agility" and r["unlock"] == "ok" and r["extra"].get(key)]
        best = max(trainers, key=lambda r: r["extra"][key], default=None)
        # Level needed for each path's obstacles of this technique to hit 100%
        needs = {}
        for a in gd.actions:
            if a["skill_id"] != "Agility":
                continue
            diffs = [o["Difficulty"] for o in a["raw"]["Obstacles"] if strip(o.get("Technique")) == tech]
            if not diffs:
                continue
            need = max(diffs) + 1
            if need > level and need <= 40:
                r = by_id.get(a["action_id"])
                needs.setdefault(need, []).append(a["name"] + ("" if r and r["unlock"] == "ok" else " (locked)"))
        steps = []
        for need in sorted(needs)[:4]:
            xp_left = max(0.0, technique_xp_for_level(need) - xp_now)
            hrs = xp_left / best["extra"][key] if best else None
            steps.append({"level": need, "opens": needs[need], "xp_left": xp_left, "hours": hrs})
        out.append({"technique": tech, "level": level, "xp": xp_now,
                    "best_name": best["name"] if best else None,
                    "best_xp_hr": best["extra"][key] if best else 0,
                    "steps": steps})
    return out


# What each technique's own bonus does once your level reaches an obstacle's
# difficulty (AgilityTechnique.DifficultyMetBonuses in the game data)
TECHNIQUES = ("Climbing", "Jumping", "Evading", "Balancing", "Rappelling")
TECHNIQUE_CAP = 40


def technique_bonus_text(gd, tech):
    """'20% chance to retry a failed obstacle instead of restarting' etc."""
    words = {"RepeatFailedObstacleChance": "{:.0%} chance to retry a failed obstacle instead of restarting",
             "FlatObstacleRewardQuantity": "+{:g} obstacle reward",
             "PercentInterval": "{:.0%} faster obstacles",
             "FlatTrapSuccessChance": "+{:.0%} trap success",
             "SkipObstacleChance": "{:.0%} chance to skip an obstacle"}
    for a in gd.actions:
        if a["skill_id"] != "Agility":
            continue
        for st_, v in (a["raw"].get("TechniqueBonuses") or {}).get(tech, []):
            w = words.get(st_)
            return w.format(abs(v)) if w else f"{st_} {v:g}"
    return ""


def _technique_courses(gd, profile, rank_overrides, tech):
    """Training-ground paths that give this technique XP, with your bonuses.
    Each: (action, mods, context, open now?, Agility level that would open it or None)."""
    active = active_bonuses(gd, profile, rank_overrides) if profile else []
    out = []
    for a in gd.actions:
        raw = a["raw"]
        if a["skill_id"] != "Agility" or not (raw.get("Course") or {}).get("GivesTechniqueXP", True):
            continue
        if not any(strip(o.get("Technique")) == tech for o in raw.get("Obstacles") or []):
            continue
        mods = mods_for_action(a, active)[0]
        ctx = player_context(a, profile) if profile else {"techniques": {}, "shortcuts": set()}
        if profile:
            unlock, missing = check_requirements(a, profile, gd, rank_overrides)
        else:
            unlock, missing = "ok", []
        # Locked only by your Agility level? Then say which level opens it
        need = None
        if unlock != "ok" and missing and all(re.fullmatch(r"Agility level \d+", x) for x in missing):
            need = max(int(re.search(r"\d+", x).group()) for x in missing)
        out.append((a, mods, ctx, unlock == "ok", need))
    return out


def technique_route(gd, profile, tech, target=TECHNIQUE_CAP, rank_overrides=None, agility_level=None,
                    _courses=None):
    """Fastest way to take one technique from your level to `target`.
    Level by level: rerun every course that gives this technique XP at that
    technique level (your success chance goes up as you level, so harder
    courses get better), take the one with the most technique XP per hour.
    Your other techniques stay where they are.
    agility_level: pretend your Agility level is this (to see what a locked
    course would save). Returns {hours, steps: [{from, to, name, action_id,
    xp_hr, hours}], start, xp_now} or None when nothing gives XP yet."""
    from planner.save_reader import technique_xp_for_level
    courses = _courses if _courses is not None else _technique_courses(gd, profile, rank_overrides, tech)
    techs = (profile or {}).get("techniques", {})
    start = techs.get(tech, {}).get("level", 1)
    xp_now = techs.get(tech, {}).get("xp", 0.0)
    target = min(TECHNIQUE_CAP, target)
    usable = [c for c in courses if c[3] or (agility_level and c[4] and c[4] <= agility_level)]
    steps, total = [], 0.0
    key = f"{tech}_xp_per_hr"
    for lvl in range(start, target):
        best = None
        for a, mods, ctx, _, _ in usable:
            c = dict(ctx)
            c["techniques"] = {**ctx.get("techniques", {}), tech: lvl}
            r = m.HANDLERS[a["source_type"]][1](a["raw"], mods, c)
            v = (r.get("extra") or {}).get(key, 0)
            if v and (best is None or v > best[1]):
                best = (a, v)
        if not best:
            return None if not steps else {"hours": None, "steps": steps, "start": start, "xp_now": xp_now}
        need = max(0.0, technique_xp_for_level(lvl + 1) - max(xp_now, technique_xp_for_level(lvl)))
        h = need / best[1]
        total += h
        a, v = best
        if steps and steps[-1]["action_id"] == a["action_id"]:
            steps[-1].update(to=lvl + 1, hours=steps[-1]["hours"] + h, xp_hr_end=round(v))
        else:
            steps.append({"from": lvl, "to": lvl + 1, "name": a["name"], "action_id": a["action_id"],
                          "xp_hr": round(v), "xp_hr_end": round(v), "hours": h})
    return {"hours": total, "steps": steps, "start": start, "xp_now": xp_now}


def technique_overview(gd, profile, rank_overrides=None, target=TECHNIQUE_CAP):
    """One row per technique: level, route to target, what its bonus does, how
    many obstacles on courses you can run already get that bonus, and the
    Agility level whose course would cut the time most (if any)."""
    out = []
    for tech in TECHNIQUES:
        courses = _technique_courses(gd, profile, rank_overrides, tech)
        route = technique_route(gd, profile, tech, target, rank_overrides, _courses=courses)
        # Bonus coverage: obstacles of this technique on every course you can run
        level = ((profile or {}).get("techniques", {}).get(tech) or {}).get("level", 1)
        diffs = []
        for a in gd.actions:
            if a["skill_id"] != "Agility":
                continue
            if profile and check_requirements(a, profile, gd, rank_overrides)[0] != "ok":
                continue
            diffs += [o["Difficulty"] for o in a["raw"].get("Obstacles") or [] if strip(o.get("Technique")) == tech]
        # A locked course worth unlocking: try each Agility level that opens one
        hint = None
        now_hrs = route["hours"] if route and route["hours"] else None
        if profile:
            for need in sorted({c[4] for c in courses if c[4]}):
                alt = technique_route(gd, profile, tech, target, rank_overrides, agility_level=need, _courses=courses)
                # worth it: 10%+ faster, or the first course that trains it at all
                if alt and alt["hours"] and (now_hrs is None or alt["hours"] < now_hrs * 0.9):
                    names = sorted({c[0]["name"] for c in courses if c[4] == need})
                    hint = {"agility": need, "hours": alt["hours"], "courses": names}
                    break
        out.append({"technique": tech, "level": level, "route": route, "bonus": technique_bonus_text(gd, tech),
                    "bonus_on": sum(level >= d for d in diffs), "obstacles": len(diffs), "hint": hint})
    return out


# ---------------------------------------------------------------------
# 7. Ranching: animal comparison and your ranch
# ---------------------------------------------------------------------

def ranch_animals(gd, profile, rank_overrides=None, settings=None):
    """Every Ranching animal with the habits in `settings` (treats: 'all' /
    'bank' / 'none', petted: bool, pack: None = full enclosure or a number).
    Rates are per animal per hour, averaged over its life, plus what a full
    enclosure of them gives."""
    active = active_bonuses(gd, profile, rank_overrides) if profile else []
    out = []
    for a in gd.actions:
        if a["skill_id"] != "Ranching":
            continue
        habits = ranch_habits(a["raw"], profile, settings)
        mods, used, skipped = mods_for_action(a, active)
        r = m.ranching(a["raw"], mods, habits)
        if profile:
            unlock, missing = check_requirements(a, profile, gd, rank_overrides, short=True)
            block = enclosure_block(a["raw"], profile, gd, short=True)
            if block:
                unlock, missing = "locked", _merge_pen(missing, block)
        else:
            unlock, missing = "ok", []
        limit = habits["enclosure_limit"]
        out.append({"action_id": a["action_id"], "animal": a["game_id"], "name": a["name"],
                    "level_req": a["level_req"], "unlock": unlock, "missing": missing,
                    "xp_hr": r["xp"], "gp_hr": _value(gd, r), "inputs": r["inputs"], "outputs": r["outputs"],
                    "happiness": r["extra"]["happiness"], "lifespan_hrs": r["extra"]["lifespan_hrs"],
                    "child_hrs": r["extra"]["child_hrs"], "enclosure_limit": limit,
                    "full_xp_hr": r["xp"] * habits["pack"], "full_gp_hr": _value(gd, r) * habits["pack"],
                    "pack": habits["pack"], "bonuses_used": used})
    return out


def my_ranch(gd, profile, rank_overrides=None):
    """Your ranch right now, from the save: per enclosure what it makes each
    hour, how happy the animals are, food and upkeep warnings."""
    if not profile or not profile.get("ranch"):
        return None
    active = active_bonuses(gd, profile, rank_overrides)
    actions = {a["game_id"]: a for a in gd.actions if a["skill_id"] == "Ranching"}
    mods_cache = {}
    enclosure_names, enclosure_limits = {}, {}
    for a in actions.values():
        for e in a["raw"].get("Enclosures", []):
            enclosure_names[e["Id"]] = e["Name"]
            enclosure_limits[e["Id"]] = e["Limit"]

    def mods_of(animal):
        if animal not in mods_cache:
            mods_cache[animal] = mods_for_action(actions[animal], active)[0]
        return mods_cache[animal]

    any_mods = mods_of(next(iter(actions))) if actions else Mods()
    # Upkeep: each enclosure loses 1% every maintenance interval (base 1 hr),
    # unless EnclosureMaintenanceSkipChance skips it. Below 75% happiness drops.
    upkeep_ms = math.floor((3_600_000 + any_mods["FlatMaintenanceInterval"]) * (1 + any_mods["PercentMaintenanceInterval"]))
    loss_per_hr = 0.01 * 3_600_000 / upkeep_ms * (1 - min(1.0, any_mods["EnclosureMaintenanceSkipChance"]))

    lands, food_total, totals = [], {}, {"xp_hr": 0.0, "gp_hr": 0.0}
    for land in profile["ranch"]:
        if not land["bought"] or not land["enclosure"]:
            lands.append({"land": land["land"], "bought": land["bought"], "enclosure": None})
            continue
        groups = {}
        for an in land["animals"]:
            if an["animal"] not in actions:
                continue
            raw = actions[an["animal"]]["raw"]
            now = m.ranch_animal_now(raw, mods_of(an["animal"]), an)
            g = groups.setdefault(an["animal"], {"animal": actions[an["animal"]]["name"], "count": 0, "xp_hr": 0.0,
                                                 "products": {}, "food": {}, "happiness": [], "children": 0,
                                                 "life_hrs": [], "treats_given": False, "wants_pets": 0})
            g["count"] += 1
            g["xp_hr"] += now["xp_hr"]
            g["happiness"].append(now["happiness"])
            g["children"] += an["variant"] == strip(raw.get("BaseVariant"))
            g["life_hrs"].append(an["life_min_left"] / 60)
            g["treats_given"] |= any(an["treats"].values())
            g["wants_pets"] += an["wants_pets"]
            for item, q in now["products"]:
                g["products"][item] = g["products"].get(item, 0) + q
            for item, q in now["food"]:
                g["food"][item] = g["food"].get(item, 0) + q
                food_total[item] = food_total.get(item, 0) + q
        gp = 0.0
        for g in groups.values():
            g["happiness"] = sum(g["happiness"]) / len(g["happiness"])
            g["soonest_death_hrs"] = min(g["life_hrs"])
            sell = lambda i: (gd.items.get(i) or {}).get("sell_gp", 0)  # noqa: E731
            g["gp_hr"] = sum(q * sell(i) for i, q in g["products"].items()) - sum(q * sell(i) for i, q in g["food"].items())
            gp += g["gp_hr"]
            totals["xp_hr"] += g["xp_hr"]
        totals["gp_hr"] += gp
        maint = land["maintenance"] or 0
        hrs_to_75 = max(0.0, (maint - 0.75) / loss_per_hr) if loss_per_hr else None
        lands.append({"land": land["land"], "bought": True, "enclosure": enclosure_names.get(land["enclosure"], land["enclosure"]),
                      "limit": enclosure_limits.get(land["enclosure"]), "maintenance": maint,
                      "hrs_to_75": hrs_to_75, "groups": list(groups.values()),
                      "animals": sum(g["count"] for g in groups.values())})
    bank = profile.get("bank", {})
    food = [{"item": i, "per_hr": q, "have": bank.get(i, 0),
             "hours_left": bank.get(i, 0) / q if q else None} for i, q in food_total.items()]
    return {"lands": lands, "food": food, "totals": totals, "loss_per_hr": loss_per_hr}
