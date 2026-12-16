"""
mechanics.py - turns one recipe from the game data into BASE rates.

Every function here was written by reading the game's own C# code, so the
maths matches what the game actually does. Each one says which file it came
from, so when the game patches we know where to re-check.

"Base" means: no mastery, no Astrology nodes, no gear, no potions.
Those bonuses get layered on in batch 2.

Every function returns a dict shaped like this:
    {
      "cycle_ms":   time to earn one lot of XP (None = not modelled yet),
      "xp":         XP per cycle,
      "gp":         GP picked up per cycle (coins, not item sales),
      "inputs":     [(item_id, qty_per_cycle), ...],
      "outputs":    [(item_id, kind, chance, qty_per_cycle), ...],
      "success_model": 'none' | 'cooking' | 'thieving',
      "difficulty": int or None,
      "successes_per_cycle": int,
      "note":       short plain-English explanation,
    }
"""
import math

GP = "GoldPieces"


def strip(game_id):
    """'MelvorBase:NormalLog' -> 'NormalLog'. Leaves None alone."""
    if game_id is None:
        return None
    return game_id.split(":", 1)[-1]


def blank(**overrides):
    """Starting dict with safe defaults, so each skill only sets what it needs."""
    result = {
        "cycle_ms": None, "xp": 0.0, "gp": 0.0,
        "inputs": [], "outputs": [],
        "success_model": "none", "difficulty": None,
        "successes_per_cycle": 1, "note": None,
    }
    result.update(overrides)
    return result


def ingredient_inputs(recipe):
    """Most crafting-style recipes share an 'Ingredients' block.
    Returns (item inputs, gold cost per cycle)."""
    ingredients = recipe.get("Ingredients") or {}
    items = [(strip(i["Item"]), i["Quantity"]) for i in ingredients.get("Items", [])]
    gold_cost = sum(c["Quantity"] for c in ingredients.get("Currencies", [])
                    if strip(c["Currency"]) == GP)
    return items, gold_cost


def weighted_table(table, rolls=1.0):
    """Expected items from a weighted drop table, rolled `rolls` times.
    Each entry: chance = its weight / total weight, qty = average of min and max."""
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

def woodcutting(r):
    """Source: Entities/Woodcutting/WoodcuttingActionComponent.cs
    Each timer tick is one HIT. A tree has BaseMaxHealth health, each hit does
    1 damage (at base). When health hits 0 you get the log + XP and the tree
    resets. Bird nests etc. roll on every hit."""
    hits = r["BaseMaxHealth"]
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, r["Product"]["Quantity"])]
    for p in r.get("RandomProductsPerHit", []):
        outputs.append((strip(p["Item"]), "random", p["Chance"], p["Chance"] * p["Quantity"] * hits))
    for p in r.get("RandomProductsPerCut", []):
        outputs.append((strip(p["Item"]), "random_cut", p["Chance"], p["Chance"] * p["Quantity"]))
    return blank(cycle_ms=r["BaseInterval"] * hits, xp=r["BaseExperience"], outputs=outputs,
                 note=f"{hits} hits per tree, XP and log when the tree falls")


def expected_mining_hits(p):
    """Source: Entities/Mining/MiningActionComponent.cs
    Every hit has chance p to break the rock early. If it doesn't, progress
    goes up by p, and the rock breaks for sure once progress reaches 1.
    So the most hits you can ever need is n = ceil(0.9999 / p)."""
    if p >= 1:
        return 1.0
    n = math.ceil(0.9999 / p)
    expected = 0.0
    for k in range(1, n):
        expected += k * (1 - p) ** (k - 1) * p     # broke early on hit k
    expected += n * (1 - p) ** (n - 1)             # survived to the guaranteed break
    return expected


def mining(r):
    p = r["BaseProductChance"]
    hits = expected_mining_hits(p)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, r["Product"]["Quantity"])]
    for x in r.get("RandomProductsPerHit", []):
        outputs.append((strip(x["Item"]), "random", x["Chance"], x["Chance"] * x["Quantity"] * hits))
    return blank(cycle_ms=r["BaseInterval"] * hits, xp=r["BaseExperience"], outputs=outputs,
                 note=f"about {hits:.2f} hits per ore (break chance {p:.0%} per hit)")


def fishing(r):
    """Source: Entities/Fishing/FishingActionComponent.cs
    The timer is random between min and max, so we use the middle.
    XP comes every catch, fish or junk. Chance FishChance of a fish,
    otherwise junk. Which fish is a weighted roll."""
    avg_interval = (r["BaseMinInterval"] + r["BaseMaxInterval"]) / 2
    f = r["FishChance"]
    outputs = []
    total = sum(p["Weight"] for p in r["RandomProducts"]) or 1
    for p in r["RandomProducts"]:
        share = p["Weight"] / total
        avg_qty = (p["MinQuantity"] + p["MaxQuantity"]) / 2
        outputs.append((strip(p["Item"]), "primary", f * share, f * share * avg_qty))
    if r.get("JunkItem") and f < 1:
        outputs.append((strip(r["JunkItem"]), "junk", 1 - f, 1 - f))
    for s in r.get("SpecialProducts", []):
        outputs.append((strip(s["Item"]), "special", s["Chance"], s["Chance"] * s["Quantity"]))
    return blank(cycle_ms=avg_interval, xp=r["BaseExperience"], outputs=outputs,
                 note=f"catch every {r['BaseMinInterval']/1000:g}-{r['BaseMaxInterval']/1000:g}s, {f:.0%} fish / rest junk")


def astrology(c):
    """Source: Entities/Astrology/AstrologyActionComponent.cs
    One study per interval: XP plus Knowledge for that constellation."""
    return blank(cycle_ms=c["BaseInterval"], xp=c["BaseExperience"],
                 note=f"+{c['BaseKnowledge']} Knowledge per study")


def thieving(r):
    """Source: Entities/Thieving/ThievingActionComponent.cs + ThievingActionStats.cs
    Each attempt: success chance = min(1, (100 + level) / (100 + Perception)).
    Success: roll coins, common and rare loot, move up one stage.
    After `Stages` successes: XP + completion loot.
    Fail: stunned for 2,000 ms. (The app applies your level; base = 100% success.)"""
    stages = r["Stages"]
    gp = 0.0
    cur = r.get("CurrencyReward")
    if cur and strip(cur["Currency"]) == GP:
        gp = r["BaseCurrencyLootChance"] * (cur["MinQuantity"] + cur["MaxQuantity"]) / 2 * stages
    outputs = []
    for item, chance, qty in weighted_table(r["CommonDropTable"], r["BaseCommonLootChance"] * stages):
        outputs.append((item, "common", chance / stages, qty))
    for item, chance, qty in weighted_table(r["RareDropTable"], r["BaseRareLootChance"] * stages):
        outputs.append((item, "rare", chance / stages, qty))
    for item, chance, qty in weighted_table(r.get("CompletionDropTable") or [], 1.0):
        outputs.append((item, "completion", chance, qty))
    return blank(cycle_ms=r["BaseInterval"] * stages, xp=r["BaseExperience"], gp=gp, outputs=outputs,
                 success_model="thieving", difficulty=r["Perception"], successes_per_cycle=stages,
                 note=f"{stages} successful steals per XP drop; fails stun you for 2s")


# ---------------------------------------------------------------------
# Crafting-style skills
# ---------------------------------------------------------------------

def artisan(r):
    """Source: Components/ArtisanAction/ArtisanActionStats.cs
    Smithing, Crafting, Fletching, Runecrafting, Beastcrafting.
    An item takes `Steps` timer ticks (minimum 1). XP and product at the end."""
    steps = max(1, r.get("Steps") or 0)
    inputs, gold_cost = ingredient_inputs(r)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], p["Quantity"] * p["Chance"]) for p in r["Products"]]
    return blank(cycle_ms=r["BaseInterval"] * steps, xp=r["BaseExperience"], gp=-gold_cost,
                 inputs=inputs, outputs=outputs,
                 note=f"{steps} step(s) per item" if steps > 1 else None)


def firemaking(r):
    """Source: Entities/Firemaking/FiremakingActionComponent.cs
    Burn one log per interval; ash/charcoal etc. roll each burn."""
    inputs, gold_cost = ingredient_inputs(r)
    outputs = [(strip(p["Item"]), "random", p["Chance"], p["Chance"] * p["Quantity"]) for p in r.get("Products", [])]
    gp = -gold_cost
    cur = r.get("CurrencyReward")
    if cur and strip(cur["Currency"]) == GP:
        gp += cur["Quantity"]
    return blank(cycle_ms=r["BaseInterval"], xp=r["BaseExperience"], gp=gp, inputs=inputs, outputs=outputs)


def cooking(r):
    """Source: Entities/Cooking/CookingActionStats.cs + CookingActionComponent.cs
    Success chance = (69 + level) / (69 + Difficulty), capped at 100%.
    Ingredients are used up either way; XP and food only on success.
    Base rates here assume success; the app applies your level."""
    inputs, gold_cost = ingredient_inputs(r)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], p["Quantity"] * p["Chance"]) for p in r["Products"]]
    return blank(cycle_ms=r["BaseInterval"], xp=r["BaseExperience"], gp=-gold_cost, inputs=inputs,
                 outputs=outputs, success_model="cooking", difficulty=r.get("Difficulty"),
                 note="can burn: success = (69 + level) / (69 + difficulty)")


def farming(r):
    """Source: Entities/Farming/ActiveFarmingPlot.cs
    Plant seeds, wait the grow time, harvest for XP + produce.
    Rates are PER PLOT; plots grow in parallel. Disease and pests not modelled yet."""
    inputs, gold_cost = ingredient_inputs(r)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, r["Product"]["Quantity"])]
    return blank(cycle_ms=r["BaseInterval"], xp=r["BaseExperience"], gp=-gold_cost, inputs=inputs, outputs=outputs,
                 note="per plot; plots grow at the same time")


def herblore(r):
    """Not modelled yet: Herblore has four separate timed phases
    (prepare, heat, stir, bottle) that need a proper read of the code.
    We still load inputs/outputs so 'where do I get X' works."""
    inputs, gold_cost = ingredient_inputs(r)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], p["Quantity"] * p["Chance"]) for p in r["Products"]]
    return blank(cycle_ms=None, xp=r["BaseExperience"], gp=-gold_cost, inputs=inputs, outputs=outputs,
                 note="rates coming in a later batch (4-phase brewing)")


# Which function handles which recipe type, and which skill it belongs to.
# None = work the skill out from the recipe's level requirement.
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

# Skills whose rates are modelled (everything above except Herblore)
SUPPORTED_SKILLS = {"Woodcutting", "Mining", "Fishing", "Firemaking", "Cooking", "Smithing",
                    "Crafting", "Fletching", "Runecrafting", "Beastcrafting", "Farming",
                    "Thieving", "Astrology"}
