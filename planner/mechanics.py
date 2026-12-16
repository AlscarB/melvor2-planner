"""
mechanics.py - turn one recipe from the game data into rates.

Every formula here was copied from the game's own C# code (the [StatComputer]
methods in each skill's *Stats.cs file), so the maths matches the game.
Each function names the file it came from, so after a patch we know where
to re-check.

TWO WAYS TO CALL EACH FUNCTION
  handler(recipe)                 -> base rates (no bonuses, 100% success)
  handler(recipe, mods, level)    -> YOUR rates, with your bonuses applied

`mods` is a Mods object (bottom of this file): mods["PercentXPGained"]
gives the total of every active bonus of that type for this action,
or 0 if there are none.

Every function returns a dict:
    cycle_ms   time to earn one lot of XP (None = not modelled)
    xp         XP per cycle
    gp         coins gained (+) or spent (-) per cycle
    inputs     [(item_id, qty_per_cycle)]
    outputs    [(item_id, kind, chance, qty_per_cycle)]
    success_model / difficulty / successes_per_cycle / success_chance
    extra      other numbers worth showing (e.g. Astrology knowledge/hr)
    note       plain-English explanation
"""
import math

GP = "GoldPieces"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------

def strip(game_id):
    """'MelvorBase:NormalLog' -> 'NormalLog'. Leaves None alone."""
    if game_id is None:
        return None
    return game_id.split(":", 1)[-1]


class Mods(dict):
    """Bonus totals for one action, by stat name. Missing = 0, so base
    rates are just Mods() with nothing in it."""

    def __missing__(self, key):
        return 0.0


NO_MODS = Mods()


def blank(**overrides):
    result = {
        "cycle_ms": None, "xp": 0.0, "gp": 0.0, "inputs": [], "outputs": [],
        "success_model": "none", "difficulty": None, "successes_per_cycle": 1,
        "success_chance": 1.0, "extra": {}, "note": None,
    }
    result.update(overrides)
    return result


def xp(base, m):
    """Components/Experience/ExperienceStats.cs (same for every skill):
    XP = (base + FlatXPGained) * (1 + PercentXPGained)"""
    return (base + m["FlatXPGained"]) * (1 + m["PercentXPGained"])


def interval_style_a(base, m, flat="FlatInterval", pct="PercentInterval"):
    """Gathering skills: floor((base + flat) * (1 + percent))"""
    return math.floor((base + m[flat]) * (1 + m[pct]))


def interval_style_b(base, m, flat="FlatInterval", pct="PercentInterval"):
    """Crafting skills: floor(base * (1 + percent) + flat)"""
    return math.floor(base * (1 + m[pct]) + m[flat])


def item_mod(m, stat, item):
    """A bonus for one specific drop plus any that apply to every drop.
    The bonus engine stores drop-specific ones as 'Stat@ItemId'."""
    return m[stat] + m[f"{stat}@{item}"]


def clamp01(x):
    return max(0.0, min(1.0, x))


def doubling(m):
    """DoublingChance: chance to get twice the product. Expected x(1 + chance)."""
    return 1 + clamp01(m["DoublingChance"])


def preserve(m):
    """PreservationChance: chance the ingredients aren't used up."""
    return 1 - clamp01(m["PreservationChance"])


def ingredient_inputs(recipe, m):
    """Ingredients, with PercentIngredientCost applied
    (Components/ArtisanAction/ArtisanActionStats.cs: max(1, int(qty * (1 + pct))))
    and PreservationChance. Returns (item inputs, gold cost per cycle)."""
    ingredients = recipe.get("Ingredients") or {}
    keep = preserve(m)
    pct = m["PercentIngredientCost"]
    items = [(strip(i["Item"]), max(1, int(i["Quantity"] * (1 + pct))) * keep)
             for i in ingredients.get("Items", [])]
    gold = sum(max(1, int(c["Quantity"] * (1 + pct))) for c in ingredients.get("Currencies", [])
               if strip(c["Currency"]) == GP) * keep
    return items, gold


def product_qty(qty, m):
    """Crafting products: max(1, int((qty + flat) * (1 + percent)))"""
    return max(1, int((qty + m["FlatProductQuantity"]) * (1 + m["PercentProductQuantity"])))


def weighted_table(table, rolls=1.0):
    """Expected items from a weighted drop table rolled `rolls` times."""
    total = sum(e["Weight"] for e in table) or 1
    out = []
    for e in table:
        share = e["Weight"] / total
        avg_qty = (e.get("MinQuantity", 1) + e.get("MaxQuantity", 1)) / 2
        out.append((strip(e["Item"]), share * rolls, share * rolls * avg_qty))
    return out


# ---------------------------------------------------------------------
# Gathering skills
# ---------------------------------------------------------------------

def woodcutting(r, m=NO_MODS, level=None):
    """Entities/Woodcutting/WoodcuttingActionStats.cs + WoodcuttingActionComponent.cs
    Each tick is one hit. The tree has MaxHealth = ceil((base + flat) * (1 + pct)).
    When it falls: log x ProductQuantity (+ flat) and XP. Nests etc. roll every hit."""
    hits = max(1, math.ceil((r["BaseMaxHealth"] + m["FlatMaxHealth"]) * (1 + m["PercentMaxHealth"])))
    tick = interval_style_a(r["BaseInterval"], m)
    qty = (r["Product"]["Quantity"] + int(m["FlatProductQuantity"])) * doubling(m)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, qty)]
    for p in r.get("RandomProductsPerHit", []):
        i = strip(p["Item"])
        chance = clamp01((p["Chance"] + item_mod(m, "FlatOnHitItemChance", i)) * (1 + item_mod(m, "PercentOnHitItemChance", i)))
        outputs.append((i, "random", chance, chance * (p["Quantity"] + item_mod(m, "FlatOnHitItemQuantity", i)) * hits))
    for p in r.get("RandomProductsPerCut", []):
        i = strip(p["Item"])
        chance = clamp01((p["Chance"] + item_mod(m, "FlatOnCutItemChance", i)) * (1 + item_mod(m, "PercentOnCutItemChance", i)))
        outputs.append((i, "random_cut", chance, chance * (p["Quantity"] + item_mod(m, "FlatOnCutItemQuantity", i))))
    return blank(cycle_ms=tick * hits, xp=xp(r["BaseExperience"], m), outputs=outputs,
                 note=f"{hits} hits per tree, XP and log when the tree falls")


def expected_mining_hits(p, minimum_progress=0.0):
    """Entities/Mining/MiningActionComponent.cs
    Each hit: chance p to break the rock early, otherwise progress += p.
    It breaks for sure once progress reaches 1 (MinimumProspecting gives a head start)."""
    if p >= 1:
        return 1.0
    n = max(1, math.ceil((0.9999 - minimum_progress) / p))
    expected = sum(k * (1 - p) ** (k - 1) * p for k in range(1, n))
    return expected + n * (1 - p) ** (n - 1)


def mining(r, m=NO_MODS, level=None):
    """Entities/Mining/MiningActionStats.cs
    RockBreakChance = clamp(base * (1 + PercentIncreaseRockBreakChance))"""
    p = clamp01(r["BaseProductChance"] * (1 + m["PercentIncreaseRockBreakChance"]))
    hits = expected_mining_hits(p, m["FlatMinimumProspecting"])
    tick = interval_style_a(r["BaseInterval"], m)
    qty = (r["Product"]["Quantity"] + int(m["FlatProductQuantity"])) * doubling(m)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, qty)]
    for x in r.get("RandomProductsPerHit", []):
        i = strip(x["Item"])
        chance = clamp01((x["Chance"] + item_mod(m, "FlatOnHitItemChance", i)) * (1 + item_mod(m, "PercentOnHitItemChance", i)))
        outputs.append((i, "random", chance, chance * x["Quantity"] * hits))
    return blank(cycle_ms=tick * hits, xp=xp(r["BaseExperience"], m), outputs=outputs,
                 note=f"about {hits:.2f} hits per ore ({p:.0%} break chance per hit)")


def fishing(r, m=NO_MODS, level=None):
    """Entities/Fishing/FishingActionStats.cs
    Catch time is random between min and max (each modified separately), so use the middle.
    FishChance = clamp((base + flat) * (1 + increased)); the rest is junk. XP every catch."""
    lo = math.floor((r["BaseMinInterval"] + m["FlatMinInterval"]) * (1 + m["PercentMinInterval"]))
    hi = math.floor((r["BaseMaxInterval"] + m["FlatMaxInterval"]) * (1 + m["PercentMaxInterval"]))
    hi = max(hi, lo)
    f = clamp01((r["FishChance"] + m["FlatFishChance"]) * (1 + m["IncreasedFishChance"]))
    dbl = doubling(m)
    outputs = []
    total = sum(p["Weight"] for p in r["RandomProducts"]) or 1
    for p in r["RandomProducts"]:
        share = p["Weight"] / total
        avg_qty = (p["MinQuantity"] + p["MaxQuantity"]) / 2
        outputs.append((strip(p["Item"]), "primary", f * share, f * share * avg_qty * dbl))
    if r.get("JunkItem") and f < 1:
        outputs.append((strip(r["JunkItem"]), "junk", 1 - f, 1 - f))
    for s in r.get("SpecialProducts", []):
        chance = clamp01(s["Chance"] + m["FlatSpecialProductChance"] + s["Chance"] * m["IncreasedSpecialProductChance"])
        outputs.append((strip(s["Item"]), "special", chance, chance * (s["Quantity"] + int(m["FlatSpecialProductQuantity"]))))
    return blank(cycle_ms=(lo + hi) / 2, xp=xp(r["BaseExperience"], m), outputs=outputs,
                 note=f"catch every {lo/1000:g}-{hi/1000:g}s, {f:.0%} fish / rest junk")


def astrology(c, m=NO_MODS, level=None):
    """Entities/Astrology/AstrologyActionStats.cs
    Knowledge = max(0, (base + flat) * (1 + PercentKnowledge)) per study."""
    tick = interval_style_a(c["BaseInterval"], m)
    knowledge = max(0.0, (c["BaseKnowledge"] + m["FlatKnowledge"]) * (1 + m["PercentKnowledge"]))
    return blank(cycle_ms=tick, xp=xp(c["BaseExperience"], m),
                 extra={"knowledge_per_hr": round(knowledge * 3_600_000 / tick, 1)},
                 note=f"+{knowledge:g} Knowledge per study")


def thieving(r, m=NO_MODS, level=None):
    """Entities/Thieving/ThievingActionStats.cs + ThievingActionComponent.cs
    Stealth    = max(0, floor((level + FlatStealth) * (1 + PercentStealth)))
    Perception = max(0, floor((recipe + FlatPerception) * (1 + PercentPerception)))
    Success    = min(1, (100 + stealth) / (100 + perception))
    A fail costs the attempt plus a stun (base 2,000 ms, can be reduced).
    XP after `Stages` successes. Loot rolls on every success."""
    stages = r["Stages"]
    tick = interval_style_a(r["BaseInterval"], m)
    stun = math.floor((2000 + m["FlatStunInterval"]) * (1 + m["PercentStunInterval"]))
    perception = max(0, math.floor((r["Perception"] + m["FlatPerception"]) * (1 + m["PercentPerception"])))
    if level is None:
        s = 1.0
    else:
        stealth = max(0, math.floor((level + m["FlatStealth"]) * (1 + m["PercentStealth"])))
        s = min(1.0, (100 + stealth) / (100 + perception))
    # Time for one success = attempts needed x attempt time + fails x stun
    time_per_success = tick / s + (1 - s) / s * stun
    gp = 0.0
    cur = r.get("CurrencyReward")
    if cur and strip(cur["Currency"]) == GP:
        lo = max(0, math.floor((cur["MinQuantity"] + m["FlatCurrencyReward"]) * (1 + m["PercentCurrencyReward"])))
        hi = max(0, math.floor((cur["MaxQuantity"] + m["FlatCurrencyReward"]) * (1 + m["PercentCurrencyReward"])))
        cchance = clamp01(r["BaseCurrencyLootChance"] * (1 + m["PercentCurrencyLootChance"]))
        gp = cchance * (lo + hi) / 2 * stages
    common = clamp01(r["BaseCommonLootChance"] * (1 + m["PercentCommonLootChance"]))
    rare = clamp01(r["BaseRareLootChance"] * (1 + m["PercentRareLootChance"]))
    dbl = doubling(m)
    outputs = []
    for item, chance, qty in weighted_table(r["CommonDropTable"], common * stages):
        outputs.append((item, "common", chance / stages, qty * dbl))
    for item, chance, qty in weighted_table(r["RareDropTable"], rare * stages):
        outputs.append((item, "rare", chance / stages, qty * dbl))
    for item, chance, qty in weighted_table(r.get("CompletionDropTable") or [], 1.0):
        outputs.append((item, "completion", chance, qty))
    return blank(cycle_ms=time_per_success * stages, xp=xp(r["BaseExperience"], m), gp=gp, outputs=outputs,
                 success_model="thieving", difficulty=perception, successes_per_cycle=stages,
                 success_chance=s,
                 note=f"{s:.0%} success; {stages} successful steal(s) per XP drop; fails stun {stun/1000:g}s")


# ---------------------------------------------------------------------
# Crafting-style skills
# ---------------------------------------------------------------------

def expected_steps(n, skip):
    """Components/ArtisanAction/ArtisanActionComponent.cs
    Each step has chance `skip` to also skip the next one (only while more
    than 1 step is left). Works out the average number of ticks needed."""
    e = [0.0, 1.0]
    for k in range(2, n + 1):
        e.append(1 + skip * e[k - 2] + (1 - skip) * e[k - 1])
    return e[n]


def artisan(r, m=NO_MODS, level=None):
    """Components/ArtisanAction/ArtisanActionStats.cs
    Smithing, Crafting, Fletching, Runecrafting, Beastcrafting.
    Steps = max(1, base + FlatSteps); each step takes one Interval tick."""
    steps = int(max(1, (r.get("Steps") or 0) + m["FlatSteps"]))
    ticks = expected_steps(steps, clamp01(m["SkipStepChance"]))
    tick = interval_style_b(r["BaseInterval"], m)
    inputs, gold = ingredient_inputs(r, m)
    dbl = doubling(m)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], product_qty(p["Quantity"], m) * p["Chance"] * dbl)
               for p in r["Products"]]
    return blank(cycle_ms=tick * ticks, xp=xp(r["BaseExperience"], m), gp=-gold, inputs=inputs, outputs=outputs,
                 note=f"{steps} step(s) per item" if steps > 1 else None)


def firemaking(r, m=NO_MODS, level=None):
    """Entities/Firemaking/FiremakingActionComponent.cs: one log per tick."""
    inputs, gold = ingredient_inputs(r, m)
    outputs = [(strip(p["Item"]), "random", p["Chance"], p["Chance"] * p["Quantity"] * doubling(m))
               for p in r.get("Products", [])]
    gp = -gold
    cur = r.get("CurrencyReward")
    if cur and strip(cur["Currency"]) == GP:
        gp += cur["Quantity"]
    return blank(cycle_ms=interval_style_a(r["BaseInterval"], m), xp=xp(r["BaseExperience"], m),
                 gp=gp, inputs=inputs, outputs=outputs)


def cooking(r, m=NO_MODS, level=None):
    """Entities/Cooking/CookingActionStats.cs
    Proficiency = max(0, level + FlatProficiency)
    Difficulty  = max(0, recipe + FlatDifficulty)
    Success     = clamp((69 + proficiency) / (69 + difficulty))
    Ingredients are used either way; XP and food only on success."""
    difficulty = max(0.0, (r.get("Difficulty") or 0) + m["FlatDifficulty"])
    if level is None:
        s = 1.0
    else:
        s = clamp01((69 + max(0.0, level + m["FlatProficiency"])) / (69 + difficulty))
    inputs, gold = ingredient_inputs(r, m)
    dbl = doubling(m)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], product_qty(p["Quantity"], m) * p["Chance"] * s * dbl)
               for p in r["Products"]]
    return blank(cycle_ms=interval_style_b(r["BaseInterval"], m), xp=xp(r["BaseExperience"], m) * s,
                 gp=-gold, inputs=inputs, outputs=outputs, success_model="cooking",
                 difficulty=difficulty, success_chance=s,
                 note=f"{s:.0%} success (69 + level) / (69 + difficulty)")


def farming(r, m=NO_MODS, level=None):
    """Entities/Farming/ActiveFarmingPlot.cs
    Plant, wait the grow time, harvest for XP + produce. Rates are PER PLOT
    (plots grow at the same time). Disease and pests not modelled yet."""
    inputs, gold = ingredient_inputs(r, m)
    qty = (r["Product"]["Quantity"] + m["FlatProductQuantity"]) * (1 + m["PercentProductQuantity"]) * doubling(m)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, qty)]
    return blank(cycle_ms=interval_style_a(r["BaseInterval"], m), xp=xp(r["BaseExperience"], m), gp=-gold,
                 inputs=inputs, outputs=outputs, note="per plot; plots grow at the same time")


def herblore(r, m=NO_MODS, level=None):
    """Entities/Herblore/HerbloreActionStats.cs + ActiveHerbloreRecipe.cs
    One brew = prepare + heat + stir once, then 10 bottling ticks.
    Every bottling tick uses the ingredients and gives the potions + XP."""
    def phase(name):
        return interval_style_b(r[f"Base{name}Interval"], m, f"Flat{name}Interval", f"Percent{name}Interval")
    bottles = 10
    cycle = phase("Preparing") + phase("Heating") + phase("Stirring") + phase("Bottling") * bottles
    inputs, gold = ingredient_inputs(r, m)
    inputs = [(i, q * bottles) for i, q in inputs]
    dbl = doubling(m)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], product_qty(p["Quantity"], m) * p["Chance"] * dbl * bottles)
               for p in r["Products"]]
    return blank(cycle_ms=cycle, xp=xp(r["BaseExperience"], m) * bottles, gp=-gold * bottles,
                 inputs=inputs, outputs=outputs, note="prepare, heat, stir, then 10 bottlings per brew")


# Which function handles which recipe type, and which skill it belongs to.
# None = work the skill out from the recipe's requirements.
HANDLERS = {
    "WoodcuttingRecipe": ("Woodcutting", woodcutting),
    "MiningRecipe":      ("Mining", mining),
    "FishingRecipe":     ("Fishing", fishing),
    "FiremakingRecipe":  ("Firemaking", firemaking),
    "CookingRecipe":     ("Cooking", cooking),
    "ArtisanRecipe":     (None, artisan),
    "FarmingRecipe":     ("Farming", farming),
    "ThievingRecipe":    ("Thieving", thieving),
    "HerbloreRecipe":    ("Herblore", herblore),
    "AstrologyConstellation": ("Astrology", astrology),
}

SUPPORTED_SKILLS = {"Woodcutting", "Mining", "Fishing", "Firemaking", "Cooking", "Smithing",
                    "Crafting", "Fletching", "Runecrafting", "Beastcrafting", "Farming",
                    "Thieving", "Astrology", "Herblore"}

# Bonus types the functions above actually use. The bonus engine reports
# any OTHER bonus you have as "not applied yet", so nothing is silently ignored.
USED_STATS = {
    "FlatXPGained", "PercentXPGained", "FlatInterval", "PercentInterval",
    "FlatMaxHealth", "PercentMaxHealth", "FlatProductQuantity", "PercentProductQuantity",
    "DoublingChance", "PreservationChance", "PercentIngredientCost",
    "FlatOnHitItemChance", "PercentOnHitItemChance", "FlatOnHitItemQuantity",
    "FlatOnCutItemChance", "PercentOnCutItemChance", "FlatOnCutItemQuantity",
    "PercentIncreaseRockBreakChance", "FlatMinimumProspecting",
    "FlatMinInterval", "PercentMinInterval", "FlatMaxInterval", "PercentMaxInterval",
    "FlatFishChance", "IncreasedFishChance", "FlatSpecialProductChance",
    "IncreasedSpecialProductChance", "FlatSpecialProductQuantity",
    "FlatKnowledge", "PercentKnowledge",
    "FlatStunInterval", "PercentStunInterval", "FlatPerception", "PercentPerception",
    "FlatStealth", "PercentStealth", "FlatCurrencyReward", "PercentCurrencyReward",
    "PercentCurrencyLootChance", "PercentCommonLootChance", "PercentRareLootChance",
    "FlatSteps", "SkipStepChance", "FlatDifficulty", "FlatProficiency",
    "FlatPreparingInterval", "PercentPreparingInterval", "FlatHeatingInterval", "PercentHeatingInterval",
    "FlatStirringInterval", "PercentStirringInterval", "FlatBottlingInterval", "PercentBottlingInterval",
}
