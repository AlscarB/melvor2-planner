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
import functools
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

def expected_tree_hits(health, instant, weak, double):
    """Entities/Woodcutting/WoodcuttingActionComponent.cs OnTick
    While the tree has more than 1 health, each hit can:
      InstantCut   (chance `instant`): cut straight through
      otherwise    WeakSpot (chance `weak`): 3 + floor(10% of max health) damage
                   instead of 1, then DoubleDamage (chance `double`): x2
    Expected hits to fell a tree with `health` health, worked out exactly
    (E[h] = 1 + (1 - instant) x sum over damage outcomes of chance x E[h - damage])."""
    if health <= 1:
        return 1.0
    ws = 3 + int(0.1 * health)
    outcomes = [(1, (1 - weak) * (1 - double)), (2, (1 - weak) * double),
                (ws, weak * (1 - double)), (2 * ws, weak * double)]
    e = [0.0] * (health + 1)                     # e[h] = expected hits left at h health
    e[1] = 1.0
    for h in range(2, health + 1):
        e[h] = 1 + (1 - instant) * sum(p * e[max(0, h - d)] for d, p in outcomes)
    return e[health]


def woodcutting(r, m=NO_MODS, level=None):
    """Entities/Woodcutting/WoodcuttingActionStats.cs + WoodcuttingActionComponent.cs
    Each tick is one hit. The tree has MaxHealth = ceil((base + flat) * (1 + pct)).
    Instant cuts, weak spots and double damage make it fall in fewer hits.
    When it falls: log x ProductQuantity (+ flat) and XP. Nests etc. roll every hit."""
    health = max(1, math.ceil((r["BaseMaxHealth"] + m["FlatMaxHealth"]) * (1 + m["PercentMaxHealth"])))
    hits = expected_tree_hits(health, clamp01(m["InstantCutChance"]), clamp01(m["WeakSpotChance"]),
                              clamp01(m["DoubleDamageChance"]))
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
    note = f"{hits:.1f} hits/tree" if abs(hits - health) > 0.05 else f"{health} hits/tree"
    return blank(cycle_ms=tick * hits, xp=xp(r["BaseExperience"], m), outputs=outputs, note=note,
                 # for the "How it works" picture (app/visualisers.py)
                 extra={"tree_health": health, "hits_per_tree": round(hits, 2),
                        "instant_cut": clamp01(m["InstantCutChance"]), "weak_spot": clamp01(m["WeakSpotChance"]),
                        "double_damage": clamp01(m["DoubleDamageChance"]), "hit_ms": tick})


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
    # MiningActionComponent.cs: every hit rolls StoneItemChance for Stone and
    # EssenceItemChance for each essence (Rune and Pure), 1 each (2 on a doubling roll)
    dbl = doubling(m)
    stone = clamp01(m["StoneItemChance"])
    if stone:
        outputs.append(("Stone", "random", stone, stone * hits * dbl))
    ess = clamp01(m["EssenceItemChance"])
    if ess:
        for e in MINING_ESSENCES:
            outputs.append((e, "random", ess, ess * hits * dbl))
    return blank(cycle_ms=tick * hits, xp=xp(r["BaseExperience"], m), outputs=outputs,
                 extra={"hits_per_ore": round(hits, 2),           # money.py: tools used up per hit
                        # for the "How it works" picture (app/visualisers.py)
                        "break_chance": p, "min_prospect": clamp01(m["FlatMinimumProspecting"]), "hit_ms": tick,
                        "stone_chance": stone, "essence_chance": ess},
                 note=f"~{hits:.1f} hits/ore, {p:.0%} break")


# EntityConfig Mining.EssenceItems in the game data
MINING_ESSENCES = ("RuneEssence", "PureEssence")


def fishing_chances(f, junk_reroll, shares, priority=None):
    """How likely each fish (and junk) is per catch action, the way the game rolls it.
    FishingActionComponent.cs:
      With a priority fish set (needs the Skilled Angler guild rank):
        1. roll the fish chance; if it hits AND the fish rolled is the priority, you get it.
        2. otherwise (junk, or a different fish) do one normal attempt straight away.
      A normal attempt gives a fish if the fish chance hits OR the Junk Reroll
      Chance hits; otherwise junk. Then which fish is a weighted roll.
    f = fish chance, junk_reroll = Junk Reroll Chance, shares = {item: weight share}.
    Returns ({item: chance}, junk chance)."""
    s = 1 - (1 - f) * (1 - junk_reroll)             # a normal attempt gives some fish
    if priority and priority in shares:
        first = f * shares[priority]                  # step 1 gives the priority fish
        rest = 1 - first                              # ...otherwise a normal attempt follows
        fish = {i: rest * s * w for i, w in shares.items()}
        fish[priority] += first
        return fish, rest * (1 - s)
    return {i: s * w for i, w in shares.items()}, 1 - s


def fishing_specials(r, m=NO_MODS):
    """Special items (caskets etc.), FishingActionComponent.cs RollForSpecialItem:
    the specials are tried rarest first, and the roll STOPS at the first one that hits,
    so you get at most one per roll. If one hit, SecondSpecialItemChance gives one more
    roll. Doubling Chance doubles the amount. Returns
    {"items": [(item, its own chance, chance you get it per catch, amount)],
     "any": chance of a special on a roll, "second": SecondSpecialItemChance, "rolls": average rolls}."""
    rows = []
    for sp in r.get("SpecialProducts", []):
        c = clamp01(sp["Chance"] + m["FlatSpecialProductChance"] + sp["Chance"] * m["IncreasedSpecialProductChance"])
        rows.append((strip(sp["Item"]), c, sp["Quantity"] + int(m["FlatSpecialProductQuantity"])))
    rows.sort(key=lambda x: x[1])
    second = clamp01(m["SecondSpecialItemChance"])
    reach, firsts = 1.0, []
    for item, c, q in rows:                       # chance THIS one is the one that hits on a roll
        firsts.append((item, c, reach * c, q))
        reach *= 1 - c
    any_hit = 1 - reach
    rolls = 1 + any_hit * second                  # the second roll only happens after a hit
    return {"items": [(i, c, a * rolls, q) for i, c, a, q in firsts], "per_roll": firsts,
            "any": any_hit, "second": second, "rolls": rolls}


def fishing(r, m=NO_MODS, level=None):
    """Entities/Fishing/FishingActionStats.cs + FishingActionComponent.cs
    Catch time is random between min and max (each modified separately), so use the middle.
    FishChance = clamp((base + flat) * (1 + increased)). Junk Reroll Chance and the
    priority fish (m["_PriorityItem"], set by the bonus engine when you have the
    Skilled Angler rank) work as in fishing_chances. XP every catch, fish or junk."""
    lo = math.floor((r["BaseMinInterval"] + m["FlatMinInterval"]) * (1 + m["PercentMinInterval"]))
    hi = math.floor((r["BaseMaxInterval"] + m["FlatMaxInterval"]) * (1 + m["PercentMaxInterval"]))
    hi = max(hi, lo)
    f = clamp01((r["FishChance"] + m["FlatFishChance"]) * (1 + m["IncreasedFishChance"]))
    reroll = clamp01(m["JunkRerollChance"])
    dbl = doubling(m)
    total = sum(p["Weight"] for p in r["RandomProducts"]) or 1
    shares = {}
    for p in r["RandomProducts"]:
        shares[strip(p["Item"])] = shares.get(strip(p["Item"]), 0) + p["Weight"] / total
    priority = m.get("_PriorityItem") if isinstance(m.get("_PriorityItem"), str) else None
    fish, junk = fishing_chances(f, reroll, shares, priority)
    outputs = []
    for p in r["RandomProducts"]:
        item = strip(p["Item"])
        share_of_item = (p["Weight"] / total) / shares[item]       # same item listed twice: split it
        chance = fish[item] * share_of_item
        avg_qty = (p["MinQuantity"] + p["MaxQuantity"]) / 2
        outputs.append((item, "primary", chance, chance * avg_qty * dbl))
    if r.get("JunkItem") and junk > 0:
        outputs.append((strip(r["JunkItem"]), "junk", junk, junk * dbl))   # junk can double too
    specials = fishing_specials(r, m)
    for item, chance, got, qty in specials["items"]:
        outputs.append((item, "special", got, got * qty * dbl))
    fish_total = sum(fish.values())
    note = f"{lo/1000:g}-{hi/1000:g}s/catch, {fish_total:.1%} fish"
    if priority or reroll:
        note += f" (base {f:.0%}" + (", priority set" if priority else "") + (f", {reroll:.0%} junk reroll" if reroll else "") + ")"
    return blank(cycle_ms=(lo + hi) / 2, xp=xp(r["BaseExperience"], m), outputs=outputs,
                 extra={"fish_chance": f, "junk_reroll": reroll, "priority": priority,
                        "specials": specials}, note=note)


def astrology(c, m=NO_MODS, level=None):
    """Entities/Astrology/AstrologyActionStats.cs
    Knowledge = max(0, (base + flat) * (1 + PercentKnowledge)) per study."""
    tick = interval_style_a(c["BaseInterval"], m)
    knowledge = max(0.0, (c["BaseKnowledge"] + m["FlatKnowledge"]) * (1 + m["PercentKnowledge"]))
    return blank(cycle_ms=tick, xp=xp(c["BaseExperience"], m),
                 extra={"knowledge_per_hr": round(knowledge * 3_600_000 / tick, 1)},
                 note=f"+{knowledge:g} Knowledge/study")


def thieving(r, m=NO_MODS, level=None):
    """Entities/Thieving/ThievingActionStats.cs + ThievingActionComponent.cs
    Stealth    = max(0, floor((level + FlatStealth) * (1 + PercentStealth)))
    Perception = max(0, floor((recipe + FlatPerception) * (1 + PercentPerception)))
    Success    = min(1, (100 + stealth) / (100 + perception))
    A fail costs the attempt plus a stun (base 2,000 ms, can be reduced).
    XP after `Stages` successes. Loot rolls on every success."""
    # MaxStages = max(1, Stages + FlatStages); a success can skip a stage
    # (SkipStageChance), so fewer successes are needed per XP
    max_stages = max(1, r["Stages"] + int(m["FlatStages"]))
    stages = expected_stage_successes(max_stages, clamp01(m["SkipStageChance"]))
    tick = interval_style_a(r["BaseInterval"], m)
    # A fail stuns you unless StunAvoidanceChance rolls
    stun = math.floor((2000 + m["FlatStunInterval"]) * (1 + m["PercentStunInterval"])) \
        * (1 - clamp01(m["StunAvoidanceChance"]))
    perception = max(0, math.floor((r["Perception"] + m["FlatPerception"]) * (1 + m["PercentPerception"])))
    stealth = None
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
                 # for the "How it works" picture (app/visualisers.py)
                 extra={"stealth": stealth, "perception": perception, "attempt_ms": tick,
                        "stun_full_ms": math.floor((2000 + m["FlatStunInterval"]) * (1 + m["PercentStunInterval"])),
                        "stun_avoid": clamp01(m["StunAvoidanceChance"]), "max_stages": max_stages,
                        "skip_stage": clamp01(m["SkipStageChance"]), "successes_per_xp": stages},
                 note=f"{stages:g} steal(s)/XP, fail = {stun/1000:.1f}s stun")


def expected_stage_successes(n, skip):
    """ThievingActionComponent.cs: the stage starts at 1 and the action is
    complete once it passes MaxStages. Each success moves 1 stage, or 2 if
    SkipStageChance rolls. Expected successes to finish n stages."""
    if skip <= 0:
        return float(n)
    e = [0.0, 1.0]                               # e[k] = successes for k stages left
    for k in range(2, n + 1):
        e.append(1 + (1 - skip) * e[k - 1] + skip * e[k - 2])
    return e[n]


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
                 extra={"steps": steps, "skip_step": clamp01(m["SkipStepChance"]), "ticks": ticks, "tick_ms": tick},
                 note=f"{steps} steps/item" if steps > 1 else None)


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
    Ingredients are used either way; XP and food only on success.
    Preservation (CookingActionComponent.cs): kept if PreservationChance rolls,
    OR the cook burns and PreservationChanceOnFail rolls. So the share used up
    per attempt = (1 - P) x (1 - burn x Pfail)."""
    difficulty = max(0.0, (r.get("Difficulty") or 0) + m["FlatDifficulty"])
    if level is None:
        s = 1.0
    else:
        s = clamp01((69 + max(0.0, level + m["FlatProficiency"])) / (69 + difficulty))
    inputs, gold = ingredient_inputs(r, m)          # already x (1 - PreservationChance)
    on_fail = 1 - (1 - s) * clamp01(m["PreservationChanceOnFail"])
    inputs = [(i, q * on_fail) for i, q in inputs]
    gold *= on_fail
    dbl = doubling(m)
    outputs = [(strip(p["Item"]), "primary", p["Chance"], product_qty(p["Quantity"], m) * p["Chance"] * s * dbl)
               for p in r["Products"]]
    return blank(cycle_ms=interval_style_b(r["BaseInterval"], m), xp=xp(r["BaseExperience"], m) * s,
                 gp=-gold, inputs=inputs, outputs=outputs, success_model="cooking",
                 difficulty=difficulty, success_chance=s,
                 extra={"cook_success": s, "preserve": clamp01(m["PreservationChance"]),
                        "preserve_on_fail": clamp01(m["PreservationChanceOnFail"]), "difficulty": difficulty,
                        "proficiency": None if level is None else max(0.0, level + m["FlatProficiency"])},
                 note=None)


def farming(r, m=NO_MODS, level=None):
    """Entities/Farming/ActiveFarmingPlot.cs
    Plant, wait the grow time, harvest for XP + produce. Rates are PER PLOT
    (plots grow at the same time).
    FarmingActionStats.cs: disease and pests take a cut of the harvest:
      loss% = max(0, pest - pest protection) + max(0, disease - disease protection)
    where pest/disease = recipe adjuster + its category's (Allotments 3, Herbs 8...),
    only for categories that attract them. Protection comes from scarecrows,
    gear, Astrology etc. Harvest = max(1, int((qty + flat) x (1 + %) x (1 - loss%)))."""
    inputs, gold = ingredient_inputs(r, m)
    pest = r.get("_Pest", 0)
    disease = r.get("_Disease", 0)
    loss = (max(0.0, pest - m["FlatPestProtection"]) + max(0.0, disease - m["FlatDiseaseProtection"])) / 100
    base = max(1, int((r["Product"]["Quantity"] + m["FlatProductQuantity"]) * (1 + m["PercentProductQuantity"])
                      * (1 - loss)))
    qty = base * doubling(m)
    outputs = [(strip(r["Product"]["Item"]), "primary", 1.0, qty)]
    note = f"per plot, {loss:.0%} lost to pests/disease" if loss > 0 else "per plot, all grow at once"
    return blank(cycle_ms=interval_style_a(r["BaseInterval"], m), xp=xp(r["BaseExperience"], m), gp=-gold,
                 inputs=inputs, outputs=outputs, note=note,
                 extra={"harvest": base, "loss": loss,
                        "pest": f"{m['FlatPestProtection']:g} / {pest:g}",
                        "disease": f"{m['FlatDiseaseProtection']:g} / {disease:g}"})


GRAIN_MILL_MS = 300_000   # Entities/Farming/FarmingGrainMillComponent.cs: _baseGrainMillInterval


def grain_mill(r, m=NO_MODS, level=None):
    """Entities/Farming/GrainMillStats.cs
    The mill turns crops into Flour, Sugar or Grain, one batch every
    floor((5 min + FlatInterval) x (1 + PercentInterval)). It runs on its
    own like the farming plots, so it costs no active time."""
    inputs, gold = ingredient_inputs(r, m)
    product = r["Product"]
    outputs = [(strip(product["Item"]), "primary", 1.0, product_qty(product["Quantity"], m) * doubling(m))]
    return blank(cycle_ms=interval_style_a(GRAIN_MILL_MS, m), xp=xp(r["BaseExperience"], m), gp=-gold,
                 inputs=inputs, outputs=outputs, note="grain mill, runs on its own")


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
                 inputs=inputs, outputs=outputs, note="prep, heat, stir, 10 bottlings")


# ---------------------------------------------------------------------
# Agility
# ---------------------------------------------------------------------

def _solve(a, b):
    """Solve the small linear system a.x = b (plain Gaussian elimination,
    so the website doesn't need numpy for this)."""
    n = len(b)
    a = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(a[r][c]))
        a[c], a[piv] = a[piv], a[c]
        if abs(a[c][c]) < 1e-15:
            return None                      # impossible to finish (e.g. 0% success)
        for r in range(n):
            if r != c and a[r][c]:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    return [a[i][n] / a[i][i] for i in range(n)]


def _lap_expectation(obs, cost):
    """Expected total of `cost` per completed lap of an Agility path.

    Entities/Agility/ActiveAgilityCoursePath.cs:
      - each attempt at obstacle i succeeds with p; a success moves on
      - a FAIL sends you back to obstacle 1, unless RepeatFailedObstacleChance
        (r) rolls, in which case you just try that obstacle again
      - after a normal success, SkipObstacleChance (s) may skip the next
        obstacle for free (never two in a row)
    Unknowns: W[i] = expected cost from 'about to attempt obstacle i'
              V[i] = expected cost from 'just arrived at i after a normal success'
    cost[i] is charged on every attempt at obstacle i."""
    n = len(obs)
    # index: W0..W(n-1) then V1..V(n-1)
    size = n + max(0, n - 1)
    W = lambda i: i                      # noqa: E731
    V = lambda i: n + i - 1              # noqa: E731
    A = [[0.0] * size for _ in range(size)]
    b = [0.0] * size

    def add(row, i_next_normal, coef):
        # value of 'arrived at i_next after a normal success'
        if i_next_normal >= n:
            return                         # lap finished: nothing more to pay
        A[row][V(i_next_normal)] -= coef

    for i, o in enumerate(obs):
        p, r = o["p"], o["repeat"]
        row = W(i)
        # W_i = cost + p*V_{i+1} + (1-p)*(r*W_i + (1-r)*W_0)
        A[row][W(i)] += 1 - (1 - p) * r
        A[row][W(0)] -= (1 - p) * (1 - r)
        add(row, i + 1, p)
        b[row] = cost[i]
        if i >= 1:
            # V_i = s*W_{i+1 (arrived by skip, can't skip again)} + (1-s)*W_i
            row = V(i)
            s = o["skip"]
            A[row][V(i)] += 1
            if i + 1 < n:
                A[row][W(i + 1)] -= s
            A[row][W(i)] -= 1 - s
    x = _solve(A, b)
    return None if x is None else x[W(0)]


def agility(r, m=NO_MODS, level=None):
    """Entities/Agility/AgilityActionStats.cs, ActiveAgilityObstacle.cs,
    ActiveAgilityCoursePath.cs, AgilityActionComponent.cs

    One cycle = one completed lap of a course path.
      Interval per obstacle = floor((base + FlatInterval) * (1 + PercentInterval))
      Success: shortcut built = 100%; trap = clamp(0.8 + FlatTrapSuccessChance, 0, 0.95);
               no technique = 60%; otherwise with
               gap = max(0, difficulty + FlatObstacleDifficulty - technique level + 1)
               success = 0.95 ^ (gap / 2), or 100% when gap is 0
      Technique level >= difficulty also turns on that technique's own bonus
      for that obstacle (e.g. Climbing: +20% chance to retry instead of restarting).
      A fail: damage 1..Damage (avg), avoidable; reward for this lap is lost.
    `level` is a dict from the bonus engine: {'techniques': {id: level},
    'shortcuts': {obstacle ids}}, or None for base rates (all technique
    obstacles at 100%)."""
    techniques = (level or {}).get("techniques")
    shortcuts = (level or {}).get("shortcuts", set())
    tech_bonus = r.get("TechniqueBonuses", {})

    def om(stat, o, met):
        """Bonus total for one obstacle: general + aimed at this obstacle or
        its technique + the technique's own bonus if its level is high enough."""
        tech = strip(o.get("Technique"))
        v = m[stat] + m[f"{stat}@{o['Id']}"] + (m[f"{stat}@tech:{tech}"] if tech else 0)
        if met:
            v += sum(val for st, val in tech_bonus.get(tech, []) if st == stat)
        return v

    obs = []
    for o in r["Obstacles"]:
        tech = strip(o.get("Technique"))
        diff = max(0.0, o["Difficulty"] + m["FlatObstacleDifficulty"]
                   + (m[f"FlatObstacleDifficulty@tech:{tech}"] if tech else 0))
        tlevel = (techniques or {}).get(tech, 1) if techniques is not None else None
        met = tlevel is not None and tech is not None and tlevel >= diff
        if o["Id"] in shortcuts:
            obs.append({"id": o["Id"], "t": 0.0, "p": 1.0, "repeat": 0.0, "skip": 0.0, "dmg": 0.0,
                        "o": o, "met": met})
            continue
        t = math.floor((o["BaseInterval"] + om("FlatInterval", o, met)) * (1 + om("PercentInterval", o, met)))
        if o.get("IsTrap"):
            p = max(0.0, min(0.95, 0.8 + om("FlatTrapSuccessChance", o, met)))
        elif tech is None:
            p = 0.6
        elif techniques is None:
            p = 1.0                                      # base rates: assume you've maxed it
        else:
            gap = max(0.0, diff - tlevel + 1)
            p = clamp01(0.95 ** (gap / 2) if gap > 0 else 1.0)
        dmg = max(1, math.floor(o["Damage"] * (1 + om("PercentDamageTaken", o, met))))
        obs.append({"id": o["Id"], "t": t, "p": p, "o": o, "met": met,
                    "repeat": clamp01(om("RepeatFailedObstacleChance", o, met)),
                    "skip": clamp01(om("SkipObstacleChance", o, met)),
                    "dmg": (1 + dmg) / 2 * (1 - clamp01(om("AvoidDamageChance", o, met)))})

    lap_ms = _lap_expectation(obs, [o["t"] for o in obs])
    if not lap_ms:
        return blank(note="can't finish: an obstacle is at 0% success")
    fails = _lap_expectation(obs, [1 - o["p"] for o in obs])
    damage = _lap_expectation(obs, [(1 - o["p"]) * o["dmg"] for o in obs])
    resets = _lap_expectation(obs, [(1 - o["p"]) * (1 - o["repeat"]) for o in obs])
    starts = 1 + resets                                  # entry cost is paid at every (re)start

    # ---- Obstacle reward: one roll per lap, on a random obstacle, lost on any fail
    outputs = []
    prods = r["Path"].get("RandomObstacleProducts") or []
    keep = m["KeepObstacleRewardOnFail"] > 0
    if prods:
        # chance to have passed obstacles 0..j with no fail (skips can't fail)
        reach, norm, skipd = [], 1.0, 0.0                 # prob of arriving at j normally / by skip
        for j, o in enumerate(obs):
            attempt = norm * (1 - (o["skip"] if j else 0)) + skipd
            passed_by_skip = norm * (o["skip"] if j else 0)
            reach.append(passed_by_skip + attempt * o["p"])
            norm, skipd = attempt * o["p"], passed_by_skip
        dbl = doubling(m)
        for j, o in enumerate(obs):
            got = 1.0 if keep else reach[j]
            # The game sums the chances and always hands out the LAST item in
            # ascending-chance order (ActiveAgilityCoursePath.RollNewObstacleReward)
            ordered = sorted(prods, key=lambda pr: pr["Chance"])
            total = 0.0
            for pr in ordered:
                total += clamp01((pr["Chance"] + om("FlatObstacleRewardChance", o["o"], o["met"]))
                                 * (1 + om("IncreasedObstacleRewardChance", o["o"], o["met"])))
            last = ordered[-1]
            qty = max(1, int((last["Quantity"] + om("FlatObstacleRewardQuantity", o["o"], o["met"]))
                             * (1 + om("PercentObstacleRewardQuantity", o["o"], o["met"]))))
            share = min(1.0, total) / len(obs) * got
            outputs.append((strip(last["Item"]), "obstacle", share, share * qty * dbl))

    # ---- Course completion rewards, entry costs, timed rewards
    course = r["Course"]
    gp = 0.0
    pct_reward = m["PercentRewardQuantity"]
    for it in ((course.get("CompletionRewards") or {}).get("Items") or []):
        outputs.append((strip(it["Item"]), "completion", 1.0, max(1, int(it["Quantity"] * (1 + pct_reward)))))
    for c in ((course.get("CompletionRewards") or {}).get("Currencies") or []):
        if strip(c["Currency"]) == GP:
            gp += max(1, int(c["Quantity"] * (1 + pct_reward)))
    inputs = []
    pay = starts * (1 - clamp01(m["EntryCostPreservationChance"]))
    for it in ((course.get("EntryCost") or {}).get("Items") or []):
        inputs.append((strip(it["Item"]), it["Quantity"] * pay))
    for c in ((course.get("EntryCost") or {}).get("Currencies") or []):
        if strip(c["Currency"]) == GP:
            gp -= c["Quantity"] * pay
    clean_ms = sum(o["t"] for o in obs)                  # the final, fail-free run
    for tier in sorted(course.get("TimedCompletionRewards") or [], key=lambda x: x["TimeInMS"]):
        if clean_ms > tier["TimeInMS"]:
            continue
        for it in tier["Items"]:
            outputs.append((strip(it["Item"]), "timed", tier["Chance"], tier["Chance"] * it["Quantity"]))
        break

    # ---- Technique XP (training courses only): main technique full, others 25%
    tech_xp = {}
    extra_primary = None
    if course.get("GivesTechniqueXP"):
        counts = {}
        for o in r["Obstacles"]:
            tech = strip(o.get("Technique"))
            if tech:
                counts[tech] = counts.get(tech, 0) + 1
        if counts:
            primary = max(counts, key=counts.get)     # first-listed wins a tie, like the game
            base_t = r["Path"]["BaseTechniqueExperience"]
            tech_xp = {t: max(1.0, base_t if t == primary else base_t * 0.25) for t in counts}
            extra_primary = primary

    per_hr = 3_600_000 / lap_ms
    extra = {"laps_per_hr": round(per_hr, 2), "damage_per_hr": round(damage * per_hr),
             "fails_per_lap": round(fails, 2), "restarts_per_lap": round(resets, 2),
             "clean_lap_ms": sum(o["t"] for o in obs), "lap_ms": lap_ms}
    for t, v in tech_xp.items():
        extra[f"{t}_xp_per_hr"] = round(v * per_hr)
    if extra_primary:
        extra["main_technique"] = extra_primary
    # Per-obstacle table for the Action detail page (shows the bottleneck)
    extra["obstacles"] = [{"Obstacle": i + 1, "Technique": strip(o["o"].get("Technique")) or ("Trap" if o["o"].get("IsTrap") else "-"),
                           "Difficulty": o["o"]["Difficulty"], "Success": round(o["p"] * 100), "Seconds": o["t"] / 1000,
                           "Shortcut": o["id"] in shortcuts,
                           "Retry": round(o["repeat"] * 100), "Skip": round(o["skip"] * 100)}
                          for i, o in enumerate(obs)]
    hard = min(obs, key=lambda o: o["p"])
    note = f"{len(obs)} obstacles, {lap_ms/1000:.1f}s/lap"
    if hard["p"] < 1:
        note += f", hardest {hard['p']:.0%}"
    return blank(cycle_ms=lap_ms, xp=xp(r["Path"]["BaseExperience"], m), gp=gp, inputs=inputs,
                 outputs=outputs, success_model="agility", success_chance=1 / starts,
                 extra=extra, note=note)


# ---------------------------------------------------------------------
# Hunting
# ---------------------------------------------------------------------

@functools.lru_cache(maxsize=4096)
def _stat_multiplier_floor(qty, journal_level, dbl_chance, species_chance):
    """Expected max(1, floor(max(1, qty * X) * doubling * species)) where X is
    the trapped animal's size/weight score: the average of two random rolls
    each between 0.5 + L/100 and 1.3 + L/100 (HuntingAnimalJournalEntry.cs).
    Worked out on a fine grid instead of a formula because of the floor().

    Speed: the grid is 60 x 60 pairs of rolls, but the average only depends on
    their SUM, so the pairs are grouped by i + j (119 sums, each counted the
    number of pairs that give it). Same result as the full grid, ~90x faster.
    lru_cache remembers results, as the same inputs come up again and again
    (e.g. while the loadout panel tries every toolbelt item)."""
    lo = 0.5 + journal_level / 100
    steps = 60
    probs = ((1, (1 - dbl_chance) * (1 - species_chance)),
             (2, dbl_chance * (1 - species_chance) + (1 - dbl_chance) * species_chance),
             (4, dbl_chance * species_chance))
    total = 0.0
    for k in range(2 * steps - 1):                      # k = i + j
        pairs = steps - abs(k - (steps - 1))            # how many (i, j) pairs add up to k
        avg = lo + 0.4 * (k + 1) / steps                # (u + v) / 2 for those pairs
        base = max(1.0, qty * avg)
        total += pairs * sum(pr * max(1, math.floor(base * mult)) for mult, pr in probs)
    return total / steps / steps


def trap_attempts(first, fail_step, reattempt, most=60):
    """Chance of catching on attempt 1, 2, 3...: the same loop hunting() uses.
    Each miss adds fail_step to the chance. Returns [(attempt, chance it hits on that
    attempt, chance you've caught it by then)], plus (average attempts, average re-tracks)."""
    out, still, attempts, retracks = [], 1.0, 0.0, 0.0
    for k in range(most):
        pk = clamp01(first + k * fail_step)
        attempts += still
        retracks += still * (1 - pk) * (1 - reattempt)
        out.append((k + 1, still * pk, 1 - still * (1 - pk)))
        still *= 1 - pk
        if still < 1e-6:
            break
    return out, (attempts, retracks)


def hunting(r, m=NO_MODS, level=None):
    """Entities/Hunting/HuntingActionStats.cs, ActiveHuntingAnimal.cs,
    HuntingActionComponent.cs, HuntingAnimalJournalEntry.cs

    One cycle = one animal caught:
      1. Survey (location's survey interval) until a track is found:
         TrackingSuccessChance each try, guaranteed on the 3rd.
      2. Track 'steps' (random min..max) at the tracking interval.
         SkipTrackingStepChance can do 2 steps at once.
      3. Trap attempt at the trapping interval. A trap item is used up
         (unless trapless / PreservationChance) and bait if on.
         Fail: the trap's fail bonus stacks (+success next time), then either
         try again straight away (TrappingReattemptChance) or track the
         minimum steps again first.
      Caught: XP and products x the animal's size score (avg 0.9 + L/100,
      L = this animal's journal level). Rare species doubles products.
    `level` is a dict from the bonus engine: {'journal': L, 'discovered': bool,
    'trap': trap item id or None, 'bait': bool}. None = base rates."""
    ctx = level or {}
    L = ctx.get("journal", 1)
    trapless = bool(r.get("IsTrapless"))
    mm = Mods(m)

    def add(bonuses):
        for st, val in bonuses or []:
            mm[st] += val
    # Journal bonuses: every level up to this animal's journal level
    for jb in r.get("JournalBonuses", []):
        if jb["UnlockLevel"] <= L:
            add(jb["Bonuses"])
    trap = None
    if trapless:
        add(r.get("TraplessBonuses"))
    else:
        traps = r.get("Traps", [])
        trap = next((t for t in traps if t["Id"] == ctx.get("trap")), traps[0] if traps else None)
        if trap:
            add(trap["TrapBonuses"])
    if ctx.get("bait") and r.get("PreferredBait"):
        add(r.get("BaitBonuses"))

    def interval(base_min, base_max, kind):
        lo = math.floor((base_min + mm[f"FlatMin{kind}Interval"] + mm[f"Flat{kind}Interval"])
                        * (1 + mm[f"PercentMin{kind}Interval"] + mm[f"Percent{kind}Interval"]))
        hi = math.floor((base_max + mm[f"FlatMax{kind}Interval"] + mm[f"Flat{kind}Interval"])
                        * (1 + mm[f"PercentMax{kind}Interval"] + mm[f"Percent{kind}Interval"]))
        hi = max(hi, lo)
        return (lo + hi) / 2

    survey_ms = math.floor((r["Location"]["BaseSurveyInterval"] + mm["FlatSurveyInterval"])
                           * (1 + mm["PercentSurveyInterval"]))
    track_ms = interval(r["BaseMinTrackInterval"], r["BaseMaxTrackInterval"], "Tracking")
    trap_ms = interval(r["BaseMinTrapInterval"], r["BaseMaxTrapInterval"], "Trapping")

    pt = clamp01(r["BaseTrackSuccessChance"] + mm["FlatTrackingSuccessChance"]
                 + r["BaseTrackSuccessChance"] * mm["IncreasedTrackingSuccessChance"])
    surveys = pt + 2 * (1 - pt) * pt + 3 * (1 - pt) ** 2

    smin = max(1, math.floor(r["BaseMinTrackingSteps"] + mm["FlatMinTrackingSteps"] + mm["FlatTrackingSteps"]))
    smax = max(smin, math.floor(r["BaseMaxTrackingSteps"] + mm["FlatMaxTrackingSteps"] + mm["FlatTrackingSteps"]))
    skip = clamp01(mm["SkipTrackingStepChance"])
    if ctx.get("discovered", True):
        track_ticks = sum(expected_steps(n, skip) for n in range(smin, smax + 1)) / (smax - smin + 1)
    else:
        track_ticks = expected_steps(smax * 4, skip)       # first ever hunt of this animal
    retrack_ticks = expected_steps(smin, skip)

    # Trap attempts: success climbs by the trap's fail bonus after every miss
    base_p = r["BaseTrapSuccessChance"]
    fail_step = sum(v for st, v in (trap["FailBonuses"] if trap else []) if st == "FlatTrappingSuccessChance")
    reattempt = clamp01(mm["TrappingReattemptChance"])
    attempts = retracks = 0.0
    first_try = clamp01(base_p + mm["FlatTrappingSuccessChance"] + base_p * mm["IncreasedTrappingSuccessChance"])
    still = 1.0                                          # chance we haven't caught it yet
    for k in range(500):
        pk = clamp01(base_p + mm["FlatTrappingSuccessChance"] + k * fail_step
                     + base_p * mm["IncreasedTrappingSuccessChance"])
        attempts += still
        retracks += still * (1 - pk) * (1 - reattempt)
        still *= 1 - pk
        if still < 1e-9:
            break
    if still > 1e-3:
        return blank(note="trap chance too low to model")

    cycle = surveys * survey_ms + (track_ticks + retracks * retrack_ticks) * track_ms + attempts * trap_ms

    # ---- What one catch gives you
    size_score = 0.9 + L / 100
    rare = clamp01(r.get("BaseRareSpeciesChance", 0) + mm["FlatRareSpeciesChance"]
                   + r.get("BaseRareSpeciesChance", 0) * mm["IncreasedRareSpeciesChance"])
    if not r.get("RareSpecies"):
        rare = 0.0
    dbl_c = clamp01(mm["DoublingChance"])
    outputs = []
    for p in r["Products"]:
        q = max(1, int((p["Quantity"] + mm["FlatProductQuantity"]) * (1 + mm["PercentProductQuantity"])))
        outputs.append((strip(p["Item"]), "primary", p["Chance"],
                        p["Chance"] * _stat_multiplier_floor(q, L, dbl_c, rare)))
    total_w = sum(s["Weight"] for s in r.get("RareSpecies", [])) or 1
    for s in r.get("RareSpecies", []):
        share = rare * s["Weight"] / total_w
        for ep in s.get("ExtraProducts", []):
            outputs.append((strip(ep["Item"]), "rare", share * ep["Chance"],
                            share * ep["Chance"] * math.floor(ep["Quantity"]) * (1 + dbl_c)))
    # Surveying finds: at most one per catch (the game pauses them once found)
    for sp in r.get("SurveyingProducts") or []:
        q = max(1, int((sp["Quantity"] + mm["FlatProductQuantity"]) * (1 + mm["PercentProductQuantity"])))
        c = clamp01(sp["Chance"])
        miss = pt * (1 - c) + (1 - pt) * pt * (1 - c) ** 2 + (1 - pt) ** 2 * (1 - c) ** 3
        outputs.append((strip(sp["Item"]), "survey", 1 - miss, (1 - miss) * q * (1 + dbl_c)))

    inputs = []
    if trap and not trapless:
        inputs.append((trap["Id"], attempts * (1 - clamp01(mm["PreservationChance"]))))
    if ctx.get("bait") and r.get("PreferredBait"):
        inputs.append((strip(r["PreferredBait"]), attempts))

    # Same "Chance to Trap" the game shows (first try); each miss adds the trap's fail bonus
    note = f"{(smin + smax) / 2:g} steps, {first_try:.0%} trap"
    if fail_step:
        note += f" (+{fail_step:.0%}/miss)"
    if trapless:
        note = "trapless, " + note
    elif trap:
        note += f", {trap['Name']}"
    if ctx.get("bait") and r.get("PreferredBait"):
        note += ", bait"
    return blank(cycle_ms=cycle, xp=xp(r["BaseExperience"], mm) * size_score, inputs=inputs,
                 outputs=outputs, success_model="hunting", success_chance=first_try,
                 extra={"rare_species_chance": round(rare, 4), "journal_level": L,
                        "trap_attempts_per_catch": round(attempts, 2),
                        # for the "How it works" picture (app/visualisers.py)
                        "trap_first": first_try, "trap_fail_step": fail_step, "trap_reattempt": reattempt,
                        "trap_preserve": 0.0 if trapless else clamp01(mm["PreservationChance"]),
                        "trapless": trapless, "trap_name": (trap or {}).get("Name"),
                        "trap_ms": trap_ms, "retrack_ms": retrack_ticks * track_ms,
                        "survey_chance": pt, "surveys": surveys, "survey_ms": survey_ms,
                        "steps_min": smin, "steps_max": smax, "skip_track": skip,
                        "track_ticks": track_ticks, "track_ms": track_ms},
                 note=note)



# ---------------------------------------------------------------------
# Ranching
# ---------------------------------------------------------------------

RANCH_TICK_MS = 3_600_000      # RanchingPassiveComponent.cs: products, food and upkeep every hour


def ranch_happiness(hunger=1.0, safety=1.0, satisfaction=0.9, sick=False, flat=0.0):
    """Entities/Ranching/ActiveRanchingAnimal.cs UpdateHappiness:
    0.3 x hunger + 0.3 x safety (counts as full at 75%+) + 0.4 x satisfaction
    - 0.3 if sick + FlatHappiness. Not capped, so it can go over 100%."""
    safe = 1.0 if safety >= 0.75 else safety
    return max(0.0, hunger * 0.3 + safe * 0.3 + satisfaction * 0.4 - (0.3 if sick else 0) + flat)


def ranch_satisfaction(r, fed=True, safe=True, treats=(), petted=False, pack=1):
    """ActiveRanchingAnimal.cs UpdateSatisfaction:
    +0.5 fed (hunger >= 50%), +0.4 safe (maintenance >= 50%),
    + each treat it got today, +0.04 if it needs petting and got it,
    + every pack bonus whose animal count this enclosure reaches."""
    s = (0.5 if fed else 0) + (0.4 if safe else 0)
    s += sum(t["Satisfaction"] for t in r.get("Treats") or [] if strip(t["Item"]) in treats)
    if r.get("RequiresPets") and petted:
        s += 0.04
    s += sum(p["Satisfaction"] for p in r.get("PackSatisfactionBonuses") or [] if pack >= p["AnimalCount"])
    return s


def _ranch_hour(r, m, happiness, extra_pct_xp=0.0, extra_pct_products=0.0):
    """XP and products one animal gives on one hourly tick."""
    xp_hr = (r["BaseExperience"] + m["FlatXPGained"]) * (1 + m["PercentXPGained"] + extra_pct_xp) * happiness
    dbl = doubling(m)
    prods = []
    for p in r["Products"]:
        item = strip(p["Item"])
        q = max(0.0, (p["Quantity"] + item_mod(m, "FlatProductQuantity", item))
                * (1 + item_mod(m, "PercentProductQuantity", item) + extra_pct_products))
        prods.append((item, q * happiness * dbl))
    return xp_hr, prods


def ranching(r, m=NO_MODS, level=None):
    """Entities/Ranching/RanchingActionStats.cs, ActiveRanchingAnimal.cs,
    RanchingPassiveComponent.cs

    One cycle = one HOUR for ONE animal, averaged over its whole life:
      - every hour: XP and products x happiness, and it eats its food
        (FoodPreservationChance can skip a meal)
      - the first stretch of its life it's a child: -50% XP and products
        (the child stage's own bonuses)
      - when it grows up it rolls an adult variant by weight; some variants
        have bonuses (e.g. +100% products)
      - it dies of old age at the end of its lifespan, so its price is
        spread over its life
      - treats are eaten once a day
    `level` is a dict of ranch habits from the bonus engine / Ranch planner:
      {'treats': set of treat ids given, 'petted': bool, 'pack': animals of
       this type in the enclosure}. None = base: fed and maintained only."""
    ctx = level or {}
    treats = ctx.get("treats", set())
    sat = ranch_satisfaction(r, treats=treats, petted=ctx.get("petted", False), pack=ctx.get("pack", 1))
    happy = ranch_happiness(satisfaction=sat, flat=m["FlatHappiness"])

    life_ms = math.floor((r["LifespanInterval"] + m["FlatLifespanInterval"]) * (1 + m["PercentLifespanInterval"]))
    grow_ms = math.floor((r["BaseVariantInterval"] + m["FlatBaseVariantInterval"]) * (1 + m["PercentBaseVariantInterval"]))
    grow_ms = min(grow_ms, life_ms)
    child_share = grow_ms / life_ms if life_ms else 0

    # Child stage
    cx = sum(v for st, v in r.get("ChildBonuses", []) if st == "PercentXPGained")
    cp = sum(v for st, v in r.get("ChildBonuses", []) if st == "PercentProductQuantity")
    child_xp, child_prods = _ranch_hour(r, m, happy, cx, cp)
    # Adult stage: average over the variants it can roll
    total_w = sum(v["Weight"] for v in r.get("VariantData", [])) or 1
    adult_xp, adult_prods = 0.0, {}
    for v in r.get("VariantData") or [{"Weight": 1, "Bonuses": []}]:
        share = v["Weight"] / total_w if r.get("VariantData") else 1.0
        vx = sum(b for st, b in v["Bonuses"] if st == "PercentXPGained")
        vp = sum(b for st, b in v["Bonuses"] if st == "PercentProductQuantity")
        x, prods = _ranch_hour(r, m, happy, vx, vp)
        adult_xp += x * share
        for item, q in prods:
            adult_prods[item] = adult_prods.get(item, 0) + q * share
    xp_hr = child_share * child_xp + (1 - child_share) * adult_xp
    outputs = []
    for item, q in child_prods:
        avg = child_share * q + (1 - child_share) * adult_prods.get(item, 0)
        outputs.append((item, "product", 1.0, avg))

    # Food: every food interval (base 1 hr)
    food_ms = math.floor((RANCH_TICK_MS + m["FlatFoodConsumptionterval"]) * (1 + m["PercentFoodConsumptionInterval"]))
    meals_hr = RANCH_TICK_MS / food_ms * (1 - clamp01(m["FoodPreservationChance"]))
    inputs = []
    for e in r.get("Eats") or []:
        q = max(1, int((e["Quantity"] + m["FlatEatsQuantity"]) * (1 + m["PercentEatsQuantity"])))
        inputs.append((strip(e["Item"]), q * meals_hr))
    for t in r.get("Treats") or []:
        if strip(t["Item"]) in treats:
            inputs.append((strip(t["Item"]), t["Quantity"] / 24))      # once a day
    # Purchase price spread over its life
    gp = 0.0
    for c in (r.get("PurchaseCosts") or {}).get("Currencies", []):
        if strip(c["Currency"]) == GP:
            gp -= c["Quantity"] * (1 + m["PercentIngredientCost"]) / (life_ms / RANCH_TICK_MS)
    for c in (r.get("PurchaseCosts") or {}).get("Items", []):
        inputs.append((strip(c["Item"]), c["Quantity"] / (life_ms / RANCH_TICK_MS)))

    return blank(cycle_ms=RANCH_TICK_MS, xp=xp_hr, gp=gp, inputs=inputs, outputs=outputs,
                 success_model="none", success_chance=1.0,
                 extra={"happiness": round(happy, 3), "satisfaction": round(sat, 3),
                        "lifespan_hrs": round(life_ms / 3.6e6, 1), "child_hrs": round(grow_ms / 3.6e6, 1)},
                 note=f"per animal; {happy:.0%} happy, lives {life_ms / 3.6e6:.0f} hrs")


def ranch_animal_now(r, m, state):
    """What ONE animal in your save gives each hour right now, from its saved
    hunger / safety / satisfaction / sickness and its current variant."""
    happy = ranch_happiness(state["hunger"], state["safety"], state["satisfaction"], state["sick"], m["FlatHappiness"])
    variant = state.get("variant")
    if variant == strip(r.get("BaseVariant")):
        bonuses = r.get("ChildBonuses", [])
    else:
        bonuses = next((v["Bonuses"] for v in r.get("VariantData", []) if v["Id"] == variant), [])
    vx = sum(b for st, b in bonuses if st == "PercentXPGained")
    vp = sum(b for st, b in bonuses if st == "PercentProductQuantity")
    xp_hr, prods = _ranch_hour(r, m, happy, vx, vp)
    food_ms = math.floor((RANCH_TICK_MS + m["FlatFoodConsumptionterval"]) * (1 + m["PercentFoodConsumptionInterval"]))
    meals_hr = RANCH_TICK_MS / food_ms * (1 - clamp01(m["FoodPreservationChance"]))
    food = [(strip(e["Item"]), max(1, int((e["Quantity"] + m["FlatEatsQuantity"]) * (1 + m["PercentEatsQuantity"]))) * meals_hr)
            for e in r.get("Eats") or []]
    return {"happiness": happy, "xp_hr": xp_hr, "products": prods, "food": food}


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
    "GrainMillRecipe":   ("Farming", grain_mill),
    "ThievingRecipe":    ("Thieving", thieving),
    "HerbloreRecipe":    ("Herblore", herblore),
    "AstrologyConstellation": ("Astrology", astrology),
    # These two are built by the loader from several game objects each
    # (planner/synthetic.py), one per course path / per animal (+ trapless)
    "AgilityPath":       ("Agility", agility),
    "HuntingAnimal":     ("Hunting", hunting),
    "RanchingAnimal":    ("Ranching", ranching),
}

SUPPORTED_SKILLS = {"Woodcutting", "Mining", "Fishing", "Firemaking", "Cooking", "Smithing",
                    "Crafting", "Fletching", "Runecrafting", "Beastcrafting", "Farming",
                    "Thieving", "Astrology", "Herblore", "Agility", "Hunting", "Ranching"}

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
    "FlatSteps", "SkipStepChance", "FlatDifficulty", "FlatProficiency", "PreservationChanceOnFail",
    # Batch 11a
    "InstantCutChance", "WeakSpotChance", "DoubleDamageChance", "StoneItemChance", "EssenceItemChance",
    "StunAvoidanceChance", "SkipStageChance", "FlatStages", "FlatPestProtection", "FlatDiseaseProtection",
    "SameAreaPickpocketChance",
    "FlatPreparingInterval", "PercentPreparingInterval", "FlatHeatingInterval", "PercentHeatingInterval",
    "FlatStirringInterval", "PercentStirringInterval", "FlatBottlingInterval", "PercentBottlingInterval",
    # Agility
    "FlatObstacleDifficulty", "FlatTrapSuccessChance", "RepeatFailedObstacleChance", "SkipObstacleChance",
    "AvoidDamageChance", "PercentDamageTaken", "KeepObstacleRewardOnFail", "EntryCostPreservationChance",
    "FlatObstacleRewardChance", "IncreasedObstacleRewardChance", "FlatObstacleRewardQuantity",
    "PercentObstacleRewardQuantity", "PercentRewardQuantity",
    # Hunting
    "FlatSurveyInterval", "PercentSurveyInterval", "FlatTrackingSuccessChance", "IncreasedTrackingSuccessChance",
    "FlatTrackingInterval", "PercentTrackingInterval", "FlatMinTrackingInterval", "PercentMinTrackingInterval",
    "FlatMaxTrackingInterval", "PercentMaxTrackingInterval", "FlatTrappingInterval", "PercentTrappingInterval",
    "FlatMinTrappingInterval", "PercentMinTrappingInterval", "FlatMaxTrappingInterval", "PercentMaxTrappingInterval",
    "FlatTrackingSteps", "FlatMinTrackingSteps", "FlatMaxTrackingSteps", "SkipTrackingStepChance",
    "FlatTrappingSuccessChance", "IncreasedTrappingSuccessChance", "TrappingReattemptChance",
    "FlatRareSpeciesChance", "IncreasedRareSpeciesChance",
    # Ranching
    "FlatHappiness", "FlatLifespanInterval", "PercentLifespanInterval", "FlatBaseVariantInterval",
    "PercentBaseVariantInterval", "FlatFoodConsumptionterval", "PercentFoodConsumptionInterval",
    "FoodPreservationChance", "FlatEatsQuantity", "PercentEatsQuantity",
    "EnclosureMaintenanceSkipChance", "FlatMaintenanceInterval", "PercentMaintenanceInterval",
}
