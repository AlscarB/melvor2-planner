"""
cooking.py - the maths behind the Cooking planner page.

Everything here follows the game's own code:
  Entities/Cooking/CookingActionStats.cs
      Proficiency  = max(0, Cooking level + FlatProficiency)
      Difficulty   = max(0, recipe difficulty + FlatDifficulty)
      Success      = clamp((69 + proficiency) / (69 + difficulty), 0, 1)
  Entities/Cooking/CookingActionComponent.cs
      Every attempt takes the full interval (3 s for every recipe right now).
      Ingredients are used up whether you burn it or not, UNLESS
          PreservationChance rolls, or
          you burn it AND PreservationChanceOnFail rolls.
      XP and food only on a success. DoublingChance can double the food.

What the page gets from here:
  recipes()        one prepared record per cooking recipe (your bonuses baked in)
  at_level()       success, XP and ingredients per attempt at any Cooking level
  unit_cost()      the full cost of making ONE of a cooked item yourself
                   (time, XP you'd earn, raw ingredients) - used for chains
                   like Bread -> Beef Sandwich
  recipe_table()   the main table: one row per recipe at a given level
  bank_plan()      cook everything in your bank: what order, how much XP,
                   what level it gets you to
  level_route()    best recipe for every level from A to B, grouped into stretches
"""
import math
import re

from planner import mechanics as m
from planner.bonus_engine import active_bonuses, mods_for_action, check_requirements
from planner.mechanics import strip, clamp01
from planner.save_reader import _XP_TABLE

# Subcategory names (RecipeSubcategory in the game data). They aren't in the
# database, so the few that don't read well from their id are spelled out here.
SUBCAT_NAMES = {
    "CookingFish": "Proteins", "CookingRecipeBase": "Recipe Base",
    "CookingFishingBait": "Fishing Bait", "CookingHunterBait": "Hunting Bait",
}
# The order the game shows categories in
CATEGORY_ORDER = ["RecipeBases", "BasicRecipes", "IntermediateRecipes", "AdvancedRecipes", "Bait", "Quests"]
MAX_LEVEL = 99


def subcat_name(sub_id):
    """'MelvorBase:CookingSandwiches' -> 'Sandwiches'."""
    if not sub_id:
        return "Other"
    sid = strip(sub_id)
    if sid in SUBCAT_NAMES:
        return SUBCAT_NAMES[sid]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", sid.replace("Cooking", "", 1)) or sid


def xp_at_level(level):
    """Total XP you need to BE this level (level 1 = 0 XP)."""
    return _XP_TABLE[level - 1] if level >= 1 else 0


def heals(gd, item_id):
    """How much one of this food heals in combat (base, before bonuses), or None."""
    raw = (gd.combat.get("Food") or {}).get(item_id)
    if not raw:
        return None
    return raw["Capabilities"]["MelvorBase:Food"]["BaseHealing"]


def _sell(gd, item_id):
    return (gd.items.get(item_id) or {}).get("sell_gp") or 0


# ---------------------------------------------------------------------
# 1. Prepare every recipe once (your bonuses + anything blocking it)
# ---------------------------------------------------------------------

def recipes(gd, profile=None, rank_overrides=None):
    """One record per cooking recipe with YOUR bonuses already added up.
    'blocked' lists anything other than Cooking level that stops you
    cooking it (quests, shop upgrades...). The level is handled separately
    because the route below changes your level as it goes."""
    active = active_bonuses(gd, profile, rank_overrides) if profile else []
    # A copy of your save with Cooking maxed, so the requirement check
    # only reports the NON-level blockers
    maxed = None
    if profile:
        maxed = dict(profile)
        maxed["skills"] = dict(profile["skills"])
        maxed["skills"]["Cooking"] = {"xp": xp_at_level(MAX_LEVEL), "level": 120}
    out = []
    for a in gd.actions:
        if a["skill_id"] != "Cooking":
            continue
        raw = a["raw"]
        mods, used, skipped = mods_for_action(a, active)
        blocked = []
        if maxed:
            _, blocked = check_requirements(a, maxed, gd, rank_overrides, short=True)
        product = raw["Products"][0]            # every cooking recipe has exactly one product
        out.append({
            "id": a["game_id"], "action_id": a["action_id"], "name": a["name"],
            "category": a["category"],
            "category_name": gd.category_names.get(a["category"], a["category"]),
            "subcat": subcat_name(raw.get("Subcategory")),
            "level_req": a["level_req"] or 1, "icon_path": a["icon_path"],
            "difficulty": max(0.0, (raw.get("Difficulty") or 0) + mods["FlatDifficulty"]),
            "base_difficulty": raw.get("Difficulty") or 0,
            "proficiency_bonus": mods["FlatProficiency"],
            "interval_ms": m.interval_style_b(raw["BaseInterval"], mods),
            "xp_success": m.xp(raw["BaseExperience"], mods),
            "keep": clamp01(mods["PreservationChance"]),
            "keep_on_fail": clamp01(mods["PreservationChanceOnFail"]),
            # Ingredients per attempt BEFORE preservation
            "ingredients": [(strip(i["Item"]), max(1, int(i["Quantity"] * (1 + mods["PercentIngredientCost"]))))
                            for i in (raw.get("Ingredients") or {}).get("Items", [])],
            "product": strip(product["Item"]),
            # Food per success (product quantity bonuses and doubling)
            "made_per_success": m.product_qty(product["Quantity"], mods) * m.doubling(mods),
            "blocked": blocked,
            "bonuses_used": used, "bonuses_skipped": skipped,
        })
    return out


def at_level(r, level):
    """Per ATTEMPT at this Cooking level:
    success chance, XP, how much of each ingredient is used up, food made."""
    s = clamp01((69 + max(0.0, level + r["proficiency_bonus"])) / (69 + r["difficulty"]))
    used_share = (1 - r["keep"]) * (1 - (1 - s) * r["keep_on_fail"])
    return {
        "success": s,
        "xp": r["xp_success"] * s,
        "used": [(i, q * used_share) for i, q in r["ingredients"]],
        "made": r["made_per_success"] * s,
    }


# ---------------------------------------------------------------------
# 2. Chains: what does one Bread really cost you?
# ---------------------------------------------------------------------

def producers(recs):
    """Cooked item -> the recipe that makes it (Bread -> Bread recipe)."""
    return {r["product"]: r for r in recs}


def unit_cost(item, level, makers, depth=0):
    """Cost of making ONE of `item` yourself at this level:
    {'ms': time, 'xp': XP you earn doing it, 'raw': {raw item: qty}}.
    Items nobody cooks (raw fish, milk...) cost nothing extra here: they're
    the raw ingredients. Goes up to 3 steps deep (more never happens)."""
    r = makers.get(item)
    if r is None or depth > 3:
        return {"ms": 0.0, "xp": 0.0, "raw": {item: 1.0}}
    a = at_level(r, level)
    if a["made"] <= 0:
        return {"ms": math.inf, "xp": 0.0, "raw": {}}
    attempts = 1 / a["made"]                      # attempts per item made
    cost = {"ms": attempts * r["interval_ms"], "xp": attempts * a["xp"], "raw": {}}
    for ing, q in a["used"]:
        sub = unit_cost(ing, level, makers, depth + 1)
        n = q * attempts
        cost["ms"] += sub["ms"] * n
        cost["xp"] += sub["xp"] * n
        for k, v in sub["raw"].items():
            cost["raw"][k] = cost["raw"].get(k, 0) + v * n
    return cost


def attempt_cost(r, level, makers, chain):
    """One attempt of recipe r, optionally counting the time (and XP) of
    cooking its cooked ingredients yourself first."""
    a = at_level(r, level)
    total = {"ms": r["interval_ms"], "xp": a["xp"], "raw": {}}
    for ing, q in a["used"]:
        sub = unit_cost(ing, level, makers) if chain else {"ms": 0, "xp": 0, "raw": {ing: 1.0}}
        total["ms"] += sub["ms"] * q
        total["xp"] += sub["xp"] * q
        for k, v in sub["raw"].items():
            total["raw"][k] = total["raw"].get(k, 0) + v * q
    return a, total


# ---------------------------------------------------------------------
# 3. The main table
# ---------------------------------------------------------------------

def recipe_table(gd, recs, level, bank=None, chain=False):
    """One row per recipe at this Cooking level.
    chain=True: XP/hr includes cooking the bases yourself (Bread etc.)."""
    makers = producers(recs)
    bank = bank or {}
    rows = []
    for r in recs:
        a, tot = attempt_cost(r, level, makers, chain)
        per_hr = 3_600_000 / tot["ms"] if tot["ms"] else 0
        used_n = sum(q for _, q in a["used"])
        # GP you give up: the ingredients' sell value (what you could have sold them for)
        cost_gp = sum(_sell(gd, i) * q for i, q in a["used"])
        # Attempts your bank covers (the scarcest ingredient decides)
        if a["used"]:
            attempts_in_bank = min((bank.get(i, 0) / q) if q else math.inf for i, q in a["used"])
        else:
            attempts_in_bank = 0
        if attempts_in_bank == math.inf:
            attempts_in_bank = 0
        heal = heals(gd, r["product"])
        rows.append({
            **{k: r[k] for k in ("id", "name", "category", "category_name", "subcat", "level_req",
                                  "icon_path", "product", "blocked")},
            "difficulty": r["difficulty"],
            "unlocked": level >= r["level_req"],
            "success": a["success"], "burn": 1 - a["success"],
            "xp_per_attempt": a["xp"], "xp_success": r["xp_success"],
            "xp_hr": tot["xp"] * per_hr,
            "attempts_hr": per_hr,
            "xp_per_cycle": tot["xp"],        # attempt + (chain on) the bases cooked for it
            # XP for each full set of ingredients you use up (burns included).
            # For one-ingredient recipes (all of Basic Food) this is XP per raw item.
            "xp_per_set": a["xp"] / (used_n / len(a["used"])) if used_n else None,
            "ingredients_hr": [(i, q * per_hr) for i, q in a["used"]],
            "raw_hr": {k: v * per_hr for k, v in tot["raw"].items()},
            "gp_per_xp": cost_gp / a["xp"] if a["xp"] else None,
            "heals": heal,
            "food_hr": a["made"] * per_hr,
            "multi": len(r["ingredients"]) > 1,
            "cooked_inputs": [i for i, _ in r["ingredients"] if i in makers],
            "attempts_in_bank": attempts_in_bank,
            "bank_xp": attempts_in_bank * a["xp"],
            "bank_food": attempts_in_bank * a["made"],
            "bank_hours": attempts_in_bank * r["interval_ms"] / 3_600_000,
        })
    return rows


# ---------------------------------------------------------------------
# 4. Cook what's in your bank
# ---------------------------------------------------------------------

def _level_of(xp):
    level = 1
    while level < MAX_LEVEL and xp >= xp_at_level(level + 1):
        level += 1
    return level


def _cook_stock(r, xp, attempts):
    """Cook `attempts` of r starting at `xp`, a level at a time, because your
    success chance (and so XP per attempt) goes up as you level mid-batch.
    Returns (xp gained, food made)."""
    gained = made = 0.0
    left = attempts
    while left > 1e-9:
        level = _level_of(xp + gained)
        a = at_level(r, level)
        if level >= MAX_LEVEL or a["xp"] <= 0:
            step = left
        else:
            to_next = xp_at_level(level + 1) - (xp + gained)
            step = min(left, max(to_next / a["xp"], 1e-6))
        gained += step * a["xp"]
        made += step * a["made"]
        left -= step
    return gained, made


def bank_plan(recs, start_xp, bank, allowed):
    """Cook what's in your bank, using only the recipes in `allowed`
    (the categories picked on the page) that you can cook right now.

    Two steps:
      1. Share out the ingredients. Some are used by several recipes (milk
         goes in Cheese AND Bread), so they go to whichever recipe gets the
         most XP out of each ingredient set first.
      2. Cook easiest first. The hard ones burn less once the easy ones have
         levelled you up, so this order wastes the fewest ingredients.
    Returns (steps in cooking order, XP at the end)."""
    level = _level_of(start_xp)
    stock = dict(bank)
    picks = []
    cands = [r for r in recs if r["id"] in allowed and not r["blocked"]
             and r["ingredients"] and level >= r["level_req"]]

    def per_set(r):
        a = at_level(r, level)
        n = sum(q for _, q in a["used"]) / len(a["used"])
        return a["xp"] / n if n else 0

    for r in sorted(cands, key=per_set, reverse=True):
        used = at_level(r, level)["used"]
        n = min((stock.get(i, 0) / q) if q else math.inf for i, q in used)
        n = math.floor(n) if n != math.inf else 0
        if n <= 0:
            continue
        for i, q in used:
            stock[i] = stock.get(i, 0) - q * n
        picks.append((r, n))

    xp = start_xp
    steps = []
    for r, n in sorted(picks, key=lambda p: (p[0]["difficulty"], p[0]["level_req"])):
        before = _level_of(xp)
        gained, made = _cook_stock(r, xp, n)
        steps.append({"id": r["id"], "name": r["name"], "category_name": r["category_name"],
                      "icon_path": r["icon_path"], "attempts": n, "xp": gained, "made": made,
                      "product": r["product"], "level_before": before,
                      "level_after": _level_of(xp + gained),
                      "hours": n * r["interval_ms"] / 3_600_000,
                      "burn_start": 1 - at_level(r, before)["success"]})
        xp += gained
    return steps, xp


# ---------------------------------------------------------------------
# 5. Levelling route
# ---------------------------------------------------------------------

METRICS = {
    "xp_hr": ("Fastest (XP/hr)", True),
    "xp_per_set": ("Fewest ingredients (XP per ingredient)", True),
    "gp_per_xp": ("Cheapest (GP per XP)", False),
}


def level_route(gd, recs, start_xp, target_level, allowed, metric="xp_hr", chain=False):
    """For every level from now to the target, pick the best recipe you can
    cook at that level, then group the levels into stretches
    ('Shrimp 1 -> 15, then Sardine 15 -> 30 ...')."""
    target_xp = xp_at_level(target_level)
    pick = [r for r in recs if r["id"] in allowed and not r["blocked"]]
    best_high = METRICS[metric][1]
    stretches = []
    xp = start_xp
    while xp < target_xp:
        level = _level_of(xp)
        rows = [row for row in recipe_table(gd, pick, level, chain=chain)
                if row["unlocked"] and row["xp_per_attempt"] > 0 and row[metric] is not None]
        if not rows:
            stretches.append({"name": None, "from": level, "to": target_level})
            break
        best = (max if best_high else min)(rows, key=lambda row: row[metric])
        end_xp = min(target_xp, xp_at_level(level + 1))
        need = end_xp - xp
        attempts = need / best["xp_per_cycle"]           # attempts of the chosen recipe
        hours = attempts / best["attempts_hr"]
        # Ingredients per attempt: raw ones (chain on) or the direct ones (chain off)
        src = best["raw_hr"].items() if chain else best["ingredients_hr"]
        per_attempt = {k: v / best["attempts_hr"] for k, v in src}
        if stretches and stretches[-1]["name"] == best["name"]:
            s = stretches[-1]
        else:
            s = {"name": best["name"], "id": best["id"], "from": level, "to": level,
                 "hours": 0.0, "attempts": 0.0, "xp": 0.0, "ingredients": {},
                 "success_start": best["success"], "icon_path": best["icon_path"]}
            stretches.append(s)
        s["to"] = _level_of(end_xp) if end_xp < target_xp else target_level
        s["hours"] += hours
        s["attempts"] += attempts
        s["xp"] += need
        s["success_end"] = best["success"]
        for k, v in per_attempt.items():
            s["ingredients"][k] = s["ingredients"].get(k, 0) + v * attempts
        xp = end_xp
    return stretches
