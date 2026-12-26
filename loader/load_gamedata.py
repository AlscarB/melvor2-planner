"""
load_gamedata.py - read the game's data out of your extract and load it
into the database. Run this on your PC whenever the game updates.

The online app only ever reads the database, so once this has run your PC
isn't needed again until the next game patch.

Usage (PowerShell, from the project folder, venv active):
    python loader/load_gamedata.py "E:\\Tools\\MelvorExtract"

Database settings come from the .env file, using the same names as the
OSRS tracker: TIDB_HOST, TIDB_PORT, TIDB_USER, TIDB_PASSWORD, TIDB_DATABASE
"""
import re
import sys
import json
import datetime
from collections import defaultdict
from pathlib import Path

# Let this script import the shared 'planner' package from the project folder
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from planner import mechanics as m          # noqa: E402
from planner.mechanics import strip         # noqa: E402
from planner.db import connect              # noqa: E402
from planner import synthetic, patchdiff    # noqa: E402

# Skill groups as they appear in the game's sidebar
SKILL_GROUPS = {
    "Combat": ["Attack", "Strength", "Defence", "Hitpoints", "Ranged", "Magic", "Prayer", "Slayer"],
    "Passive": ["Farming", "Ranching"],
    "Non-Combat": ["Woodcutting", "Firemaking", "Fishing", "Cooking", "Mining", "Smithing", "Fletching",
                   "Crafting", "Runecrafting", "Hunting", "Beastcrafting", "Astrology", "Herblore",
                   "Thieving", "Agility"],
}


# ---------------------------------------------------------------------
# Reading the extract
# ---------------------------------------------------------------------

def read_game_version(extract: Path) -> str:
    """project.godot has lines like  config/version="0.11.9"  and
    config/subversion="alpha.1". Join them into '0.11.9-alpha.1'."""
    text = (extract / "project.godot").read_text(encoding="utf-8", errors="ignore")
    version = re.search(r'config/version="([^"]+)"', text)
    sub = re.search(r'config/subversion="([^"]+)"', text)
    if not version:
        sys.exit("Couldn't find the game version in project.godot")
    return version.group(1) + (f"-{sub.group(1)}" if sub else "")


def item_name(display):
    """Item names are {'Singular': ..., 'Plural': ...}; other names are plain text."""
    if isinstance(display, dict):
        return display.get("Singular") or display.get("Plural") or "?"
    return display or "?"


def parse_requirements(owner_type, owner_id, reqs, secondary=False):
    """Turn the game's requirement list into flat rows for the requirement table.
    Returns a list of tuples matching the INSERT below."""
    rows = []
    for q in reqs or []:
        data = q.get("Data") or {}
        req_type = strip(q["Type"])
        target = None
        if req_type == "Level":
            target = strip(data["Component"]["Entity"])
        else:
            # Other types point at something by a key like 'Quest',
            # 'ShopPurchase', 'Rank'. Take the first namespaced string.
            for key, val in data.items():
                if key != "Component" and isinstance(val, str) and val.startswith("MelvorBase:"):
                    target = strip(val)
                    break
        rows.append((owner_type, owner_id, req_type, target, data.get("Level"), data.get("Amount"),
                     bool(data.get("IsOr", False)), secondary))
    return rows


def skill_from_requirements(reqs):
    """The skill an action belongs to = the skill in its Level requirement.
    If there's no Level requirement (e.g. rune packs need a Mastery Guild rank
    instead), use whichever skill the first requirement points at."""
    for q in reqs or []:
        if strip(q["Type"]) == "Level":
            return strip(q["Data"]["Component"]["Entity"])
    for q in reqs or []:
        component = (q.get("Data") or {}).get("Component") or {}
        if component.get("Entity"):
            return strip(component["Entity"])
    return None


def level_for_skill(reqs, skill):
    """Highest level requirement for this action's own skill."""
    levels = [q["Data"]["Level"] for q in reqs or []
              if strip(q["Type"]) == "Level" and strip(q["Data"]["Component"]["Entity"]) == skill]
    return max(levels) if levels else 1


def bonus_rows(source_type, source_id, bonuses):
    """Flatten one source's bonus block into rows for the bonus table.
    The game groups bonuses as Global / Component / CombatEffect; we keep
    Global and Component (CombatEffect is combat-only, for a later batch).

    Each bonus says WHAT it changes (Stat: StatsType + Name) and WHERE
    (LocalContext: which skill, and optionally which recipe/category/item).
    'All skills' bonuses use a StatGroup instead of a Stat."""
    rows = []
    for scope in ("Global", "Component"):
        for b in (bonuses or {}).get(scope, []) or []:
            stat = b.get("Stat") or {}
            if isinstance(stat, str):
                stat = {"Name": stat}
            ctx = dict(b.get("LocalContext") or {})
            component = ctx.pop("Component", None) or {}
            # Keep only the narrower targets that are actually set
            narrow = {k: strip(v) if isinstance(v, str) else v for k, v in ctx.items() if v is not None}
            rows.append((source_type, source_id, scope, strip(stat.get("StatsType")), stat.get("Name"),
                         b.get("StatGroup"), b.get("Value") or 0, strip(component.get("Entity")),
                         json.dumps(narrow) if narrow else None,
                         json.dumps(b["Condition"]) if b.get("Condition") else None))
    return rows


# ---------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------

def run_sql_file(cur, path: Path):
    """Run every statement in a .sql file. Splits on ';' at line ends,
    after removing '--' comments (our SQL files keep ';' out of comments)."""
    text = path.read_text(encoding="utf-8")
    text = "\n".join(line.split("--", 1)[0] for line in text.splitlines())
    for statement in text.split(";"):
        if statement.strip():
            cur.execute(statement)


def bulk(cur, sql, rows, chunk=1000):
    """executemany in chunks so big tables don't hit packet size limits (TiDB)."""
    for i in range(0, len(rows), chunk):
        cur.executemany(sql, rows[i:i + chunk])


# ---------------------------------------------------------------------
# Main load
# ---------------------------------------------------------------------

def main(extract_path: str):
    extract = Path(extract_path)
    data_file = extract / "Data" / "Packages" / "MelvorBase.json"
    if not data_file.exists():
        sys.exit(f"Can't find {data_file}. Point this at the folder GDRE Tools extracted into.")

    version = read_game_version(extract)
    print(f"Game version: {version}")
    print("Reading MelvorBase.json (15 MB, takes a few seconds)...")
    package = json.loads(data_file.read_text(encoding="utf-8"))
    objects = package["Objects"]

    # ---- Items -------------------------------------------------------
    items = {}
    for it in objects["Item"]:
        tags = ",".join(sorted({strip(t["BankTag"]) for t in it.get("BankTags", [])}))
        sell = (it.get("SellsFor") or {}).get("Quantity", 0)
        items[it["Id"]] = (it["Id"], item_name(it["DisplayName"]), sell, it.get("Icon"), tags or None)

    # ---- Actions -----------------------------------------------------
    # Backup way to find a recipe's skill: each skill's config lists the
    # recipe categories it owns. Only used when a category belongs to exactly
    # one skill ('Quests' is shared by several, so it's ignored).
    config = package["EntityConfig"]
    owners = defaultdict(set)
    for entity, cfg in config.items():
        for cat in cfg.get("Categories", []) or []:
            owners[cat["Id"]].add(strip(entity))
    category_skill = {cat: next(iter(s)) for cat, s in owners.items() if len(s) == 1}
    # Recipe categories no skill shows in its menu. Their recipes are in the
    # data but not in the game (e.g. Slayer Ammo: Bone Arrows etc. as of
    # 0.11.9, only from the Slayer shop and drops), so they're left out.
    hidden_categories = {c["Id"] for c in objects.get("RecipeCategory", [])} - {strip(c) for c in owners}

    # Agility paths and Hunting animals are spread over several game objects;
    # combine each into one record first (see planner/synthetic.py)
    objects = dict(objects)
    objects["AgilityPath"] = synthetic.agility_paths(objects)
    objects["HuntingAnimal"] = synthetic.hunting_animals(objects)
    objects["RanchingAnimal"] = synthetic.ranching_animals(objects)
    objects["FarmingRecipe"] = synthetic.farming_recipes(objects)    # + pest / disease values

    actions, inputs, outputs, reqs = [], [], [], []
    skipped = []
    for source_type, (fixed_skill, handler) in m.HANDLERS.items():
        for r in objects.get(source_type, []):
            if source_type == "ArtisanRecipe" and strip(r.get("Category")) in hidden_categories:
                skipped.append(f"{source_type}:{r['Id']} (category not in any skill's menu)")
                continue
            skill = fixed_skill or skill_from_requirements(r.get("Requirements"))
            if skill is None:
                skill = category_skill.get(r.get("Category"))
            if skill is None:
                skipped.append(f"{source_type}:{r['Id']}")
                continue

            rates = handler(r)
            action_id = f"{source_type}:{r['Id']}"
            # Level: woodcutting stores it directly, astrology in Requirements,
            # everything else in Requirements too.
            level = r.get("Level") or level_for_skill(r.get("Requirements"), skill)
            interval = r.get("BaseInterval") or r.get("BaseMinInterval")
            actions.append((
                action_id, skill, source_type, r["Id"], item_name(r.get("DisplayName")),
                strip(r.get("Category") or r.get("Location")), level,
                rates["xp"], interval, rates["cycle_ms"], rates["gp"],
                rates["success_model"], rates["difficulty"], rates["successes_per_cycle"],
                rates["note"], r.get("Icon") or r.get("Media"), json.dumps(r),
            ))
            # Merge duplicates (same item listed twice) by summing
            merged_in = defaultdict(float)
            for item_id, qty in rates["inputs"]:
                merged_in[item_id] += qty
            inputs += [(action_id, i, q) for i, q in merged_in.items()]
            merged_out = {}
            for item_id, kind, chance, qty in rates["outputs"]:
                key = (item_id, kind)
                old = merged_out.get(key, (0, 0))
                merged_out[key] = (old[0] + chance, old[1] + qty)
            outputs += [(action_id, i, k, c, q) for (i, k), (c, q) in merged_out.items()]
            reqs += parse_requirements("action", action_id, r.get("Requirements"))

    # Any item referenced by a recipe but missing from the item list gets a
    # stub row, so foreign keys don't fail. (Shouldn't happen, but patches...)
    for row in inputs + outputs:
        item_id = row[1]
        if item_id not in items:
            items[item_id] = (item_id, item_id, 0, None, None)

    # ---- Shop --------------------------------------------------------
    shop, shop_costs, shop_gives = [], [], []
    # The game (alpha.6) hides purchases marked "Will be removed from the Shop
    # in a future update." (Cowhide and the Dragonhides) even though they're
    # still in the data, so skip them. Other "will be removed" notes (alpha
    # seeds, the alpha bank slots) are worded differently and still show.
    hidden = {p["Id"] for p in objects["ShopPurchase"]
              if "removed from the shop in a future update" in (p.get("Description") or "").lower()}
    if hidden:
        print(f"Skipping {len(hidden)} shop purchases the game hides: {', '.join(sorted(hidden))}")
    objects["ShopPurchase"] = [p for p in objects["ShopPurchase"] if p["Id"] not in hidden]
    for p in objects["ShopPurchase"]:
        shop.append((p["Id"], p["DisplayName"], strip(p.get("Subcategory")), p.get("Description"), p.get("DefaultBuyLimit")))
        costs = p.get("Costs") or {}
        for c in costs.get("Items", []):
            shop_costs.append((p["Id"], strip(c["Item"]), False, c["Quantity"]))
        for c in costs.get("Currencies", []):
            shop_costs.append((p["Id"], strip(c["Currency"]), True, c["Quantity"]))
        for g in (p.get("Provides") or {}).get("Items", []):
            shop_gives.append((p["Id"], strip(g["Item"]), g["Quantity"]))
        reqs += parse_requirements("shop", p["Id"], p.get("Requirements"))

    # ---- Quests ------------------------------------------------------
    quests, steps, rewards = [], [], []
    for order, q in enumerate(objects["Quest"]):
        quests.append((q["Id"], q["DisplayName"], strip(q.get("Category")), q.get("Description"), order))
        for n, st in enumerate(q.get("Steps", []), start=1):
            steps.append((q["Id"], n, st.get("Description"), json.dumps(st.get("TasksInOrder"))))
        rw = q.get("Rewards") or {}
        merged = defaultdict(int)
        for x in rw.get("Items", []):
            merged[(strip(x["Item"]), False)] += x["Quantity"]
        # The game data uses both "Currencies" and "Currency" for this list
        for x in (rw.get("Currencies") or []) + (rw.get("Currency") or []):
            merged[(strip(x["Currency"]), True)] += x["Quantity"]
        rewards += [(q["Id"], rid, is_cur, qty) for (rid, is_cur), qty in merged.items()]
        reqs += parse_requirements("quest", q["Id"], q.get("Requirements"))

    # ---- Astrology ---------------------------------------------------
    nodes_by_id = {n["Id"]: n for n in objects["AstrologyNode"]}
    constellations, nodes, bonuses = [], [], []
    for order, c in enumerate(objects["AstrologyConstellation"]):
        astro_level = level_for_skill(c.get("Requirements"), "Astrology")
        constellations.append((c["Id"], c["DisplayName"], astro_level, c["BaseExperience"],
                               c["BaseInterval"], c["BaseKnowledge"], order, c.get("Icon")))
        reqs += parse_requirements("constellation", c["Id"], c.get("Requirements"))
        reqs += parse_requirements("constellation", c["Id"], c.get("SecondaryRequirements"), secondary=True)

        for i, (nid, knowledge) in enumerate(zip(c["MinorNodes"], c["MinorNodeUnlockKnowledge"]), start=1):
            node = nodes_by_id[strip(nid)]
            nodes.append((node["Id"], c["Id"], "Minor", node["DisplayName"], i, knowledge, None, node.get("Description")))
        per_major = c.get("MinorNodesPerMajorNode", 4)
        for i, nid in enumerate(c["MajorNodes"], start=1):
            node = nodes_by_id[strip(nid)]
            nodes.append((node["Id"], c["Id"], "Major", node["DisplayName"], i, None, i * per_major, node.get("Description")))

    # ---- Bonuses from every source (batch 2) ------------------------
    bonuses = []
    loaded_nodes = {row[0] for row in nodes}
    for node in objects["AstrologyNode"]:
        if node["Id"] in loaded_nodes:
            bonuses += bonus_rows("astro_node", node["Id"], node.get("Bonuses"))
    for c in objects["AstrologyConstellation"]:
        # Extra bonus for EACH minor node unlocked in this constellation
        bonuses += bonus_rows("astro_minor", c["Id"], c.get("PerMinorNodeBonuses"))
    for p in objects["ShopPurchase"]:
        bonuses += bonus_rows("shop", p["Id"], (p.get("Provides") or {}).get("Bonuses"))
    for p in objects["Pet"]:
        bonuses += bonus_rows("pet", p["Id"], p.get("Bonuses"))
    for g in objects["MasteryGuildBonus"]:
        bonuses += bonus_rows("guild", g["Id"], (g.get("Rewards") or {}).get("Bonuses"))
    for it in objects["Item"]:
        caps = it.get("Capabilities") or {}
        for cap_name, source in (("MelvorBase:Toolbelt", "toolbelt"), ("MelvorBase:Equipment", "equipment")):
            cap = caps.get(cap_name)
            if isinstance(cap, dict):
                bonuses += bonus_rows(source, it["Id"], cap.get("Bonuses"))

    # ---- Mastery Guild -----------------------------------------------
    category_points = {c["Id"]: c["BasePoints"] for c in objects["MasteryGuildCategory"]}
    tasks_by_id = {t["Id"]: t for t in objects["MasteryGuildTask"]}
    ranks_by_id = {r["Id"]: r for r in objects["MasteryGuildRank"]}
    guild_bonus_by_id = {g["Id"]: g for g in objects["MasteryGuildBonus"]}
    guild_tasks, guild_ranks, guild_bonuses = [], [], []
    for entity, cfg in config.items():
        skill = strip(entity)
        for ref in cfg.get("MasteryGuildTasks") or []:
            t = tasks_by_id.get(strip(ref["Id"]))
            if not t:
                continue
            if t.get("Goal"):
                kind, check = "goal", t["Goal"]
            elif t.get("ConditionGoal"):
                kind, check = "condition", t["ConditionGoal"]
            else:
                kind, check = "trigger", t.get("TriggerGoal") or {}
            guild_tasks.append((t["Id"], skill, strip(t["Category"]), category_points.get(strip(t["Category"]), 0),
                                kind, strip(check.get("Type")), json.dumps(check.get("Data"))))
        ranks = [ranks_by_id[strip(x["Id"])] for x in cfg.get("MasteryGuildRanks") or [] if strip(x["Id"]) in ranks_by_id]
        for order, rk in enumerate(sorted(ranks, key=lambda r: r["PointPercentRequired"])):
            guild_ranks.append((rk["Id"], skill, order, rk["DisplayName"], rk["PointPercentRequired"]))
        for ref in cfg.get("MasteryGuildBonuses") or []:
            g = guild_bonus_by_id.get(strip(ref["Id"]))
            if not g:
                continue
            rank = next((strip(q["Data"]["Rank"]) for q in g.get("Requirements") or []
                         if strip(q["Type"]) == "MasteryGuildRank"), None)
            if rank:
                guild_bonuses.append((g["Id"], skill, rank, g["DisplayName"]))

    # ---- Recipe categories (some are locked as a whole) ---------------
    categories = [(c["Id"], item_name(c.get("DisplayName")),
                   json.dumps(c["Requirements"]) if c.get("Requirements") else None)
                  for c in objects.get("RecipeCategory", [])]

    # ---- Combat (raw records; planner/combat.py does the maths) --------
    combat_kinds = ["Enemy", "CombatArea", "CombatAreaCategory", "Dungeon", "Prayer", "PrayerSlot",
                     "MagicSpell", "SpellBook", "AttackStance", "CombatStyle", "WeaponType",
                     "CombatTriangleBonus", "ElementalBonus", "EquipmentSetBonus", "Element",
                     "AmmoType", "EquipmentSlot", "Attack", "SlayerMaster", "CombatStat",
                     "DamageOverTimeEffect", "StunEffect", "StackingEffect", "TurnCountingEffect",
                     "EndOfTurnDamageEffect", "DungeonDifficulty"]
    combat = []
    for kind in combat_kinds:
        for o in objects.get(kind, []):
            combat.append((kind, o["Id"], item_name(o.get("DisplayName")) if o.get("DisplayName") else None,
                           json.dumps(o)))
    # Quests for the Quests page: the full task/goal structure, minus the
    # dialogue (story spoilers, and the page doesn't show it)
    for q in objects.get("Quest", []):
        lean = {k: v for k, v in q.items() if k not in ("CompletionDialogue",)}
        lean["Steps"] = [{k: v for k, v in st.items() if k != "Dialogue"} for st in q.get("Steps", [])]
        combat.append(("Quest", q["Id"], q.get("DisplayName"), json.dumps(lean)))
    # Watering, compost and flower bonuses for the Farming setup box
    combat.append(("FarmingSetup", "all", "Farming setup", json.dumps(synthetic.farming_setup(objects))))
    # Farming plots (how many of each type, and what they cost) for the Money page
    for o in objects.get("FarmingPlot", []):
        combat.append(("FarmingPlot", o["Id"], item_name(o.get("DisplayName")) if o.get("DisplayName") else o["Id"],
                       json.dumps({k: o.get(k) for k in ("Category", "Costs", "Requirements")})))
    # Shop purchase requirements (Mastery Guild ranks, levels, earlier purchases...)
    # so the planner only offers shop items you're allowed to buy
    for sp in objects.get("ShopPurchase", []):
        if sp.get("Requirements"):
            combat.append(("ShopReqs", sp["Id"], sp.get("DisplayName") or sp["Id"], json.dumps(sp["Requirements"])))
    # Level requirements on everything that isn't a skilling action, gear, prayer,
    # spell, area, dungeon, farming plot or shop item (those are stored above),
    # for the Level unlocks page: locations, skills opening up, Astrology nodes,
    # imbuements, slots, Ranching enclosures, quests... Only the requirement
    # lists are kept (planner/unlocks.py reads them, "IsOr" included).
    req_keys = ("Requirements", "UnlockRequirements", "TraplessRequirements", "SecondaryRequirements")
    node_owner = {}
    for c in objects.get("AstrologyConstellation", []):
        for key in ("MinorNodes", "MajorNodes", "StarNodes"):
            for n in c.get(key) or []:
                node_owner[strip(n)] = c.get("DisplayName") or c["Id"]
    req_kinds = ["FishingLocation", "HuntingLocation", "ThievingLocation", "AgilityLocation",
                 "AgilityCourse", "AgilityTechnique", "ThievingDistraction", "ThievingHeistBonus",
                 "SkillNavigationOption", "QuestsNavigationOption", "FarmingCategory", "RecipeCategory",
                 "FiremakingBonfire", "Imbuement", "ItemUpgrade", "EquipmentSlot", "PrayerSlot",
                 "SlayerMaster", "RanchingLand", "RanchingEnclosure", "RanchingEnclosureUpgrade",
                 "AstrologyNode", "Quest"]
    for kind in req_kinds:
        for o in objects.get(kind, []):
            reqs = {k: o[k] for k in req_keys if o.get(k)}
            if kind == "Quest":                     # levels a quest asks for before you start
                vr = (o.get("VisualOnlyRequiredRequirements") or {}).get("Conditions")
                reqs = {"Requirements": vr} if vr else {}
            if "Level" not in json.dumps(reqs):
                continue
            rec = {"Kind": kind, "Id": o["Id"], "Name": item_name(o.get("DisplayName")) if o.get("DisplayName") else o["Id"],
                   "Reqs": reqs}
            if kind == "AstrologyNode":
                rec["Constellation"] = node_owner.get(o["Id"])
            if kind == "ItemUpgrade":
                rec["Item"] = strip(o.get("UpgradedItem"))
            combat.append(("LevelReq", f"{kind}:{o['Id']}", rec["Name"], json.dumps(rec)))
    # Shop subcategories with their category ("Firemaking Tools" -> Firemaking), for the Shop upgrades page
    cats = {c["Id"]: c.get("DisplayName") or c["Id"] for c in objects.get("ShopCategory", [])}
    for sc in objects.get("ShopSubcategory", []):
        cid = strip(sc.get("Category"))
        combat.append(("ShopSub", sc["Id"], sc.get("DisplayName") or sc["Id"],
                       json.dumps({"Name": sc.get("DisplayName") or sc["Id"], "Category": cid,
                                   "CategoryName": cats.get(cid, cid)})))
    # What the game leaves out of the Completion Log (IgnoreCompletion), so the
    # Progress page's totals match the game's (e.g. 1,794 items, 179 monsters)
    combat.append(("Completion", "ignore", "Completion ignore lists", json.dumps({
        kind: sorted(x["Id"] for x in objects.get(kind, []) if x.get("IgnoreCompletion"))
        for kind in ("Item", "Enemy", "Quest")})))
    # Pets: which skill's XP rolls for each, and the chance scale
    # (chance per XP gain = XP gained / ScaleFactor; Entities/Pet trigger ChancePerExperience)
    for pet in objects.get("Pet", []):
        trig = pet.get("Trigger") or {}
        data = trig.get("Data") or {}
        skill = (((data.get("Component") or {}).get("Entity")) or "").split(":")[-1]
        combat.append(("Pet", pet["Id"], pet.get("DisplayName") or pet["Id"],
                       json.dumps({"Name": pet.get("DisplayName") or pet["Id"], "Skill": skill, "Trigger": (trig.get("Type") or "").split(":")[-1],
                                   "ScaleFactor": data.get("ScaleFactor"), "Chance": data.get("Chance")})))
    # Bank upgrades: items in -> a better item out (Amulet of Ranged x100 -> Elite)
    for u in objects.get("ItemUpgrade", []):
        combat.append(("ItemUpgrade", u["Id"], u["Id"], json.dumps({
            "Item": strip(u["UpgradedItem"]), "Qty": u.get("QuantityPerUpgrade", 1),
            "Items": [(strip(c["Item"]), c["Quantity"]) for c in (u.get("Costs") or {}).get("Items") or []],
            "Currencies": [(strip(c["Currency"]), c["Quantity"]) for c in (u.get("Costs") or {}).get("Currencies") or []],
            "Requirements": u.get("Requirements") or []})))
    # Toolbelt slots (per skill, with the game's grid position for the loadout panel)
    # and toolbelt items (which slot type they fit, requirements, used up or not)
    for ts in objects.get("ToolbeltSlot", []):
        combat.append(("ToolbeltSlot", ts["Id"], ts.get("DisplayName") or ts["Id"], json.dumps({
            "Type": strip(ts.get("FitsType")), "Unlock": ts.get("UnlockRequirements") or [],
            "X": (ts.get("GridPosition") or {}).get("X", 0), "Y": (ts.get("GridPosition") or {}).get("Y", 0)})))
    for it in objects.get("Item", []):
        tb = (it.get("Capabilities") or {}).get("MelvorBase:Toolbelt")
        if tb:
            combat.append(("ToolbeltItem", it["Id"], it["Id"], json.dumps({
                "Type": strip(tb.get("FitsInSlot")), "Requirements": tb.get("Requirements") or [],
                "Consumes": [strip(c.get("Type")) for c in tb.get("ConsumesOn") or []]})))
    # Items you can bury for Prayer points (bones, ashes, Magic Dust)
    for it in objects.get("Item", []):
        bury = (it.get("Capabilities") or {}).get("MelvorBase:Bury") or {}
        gain = bury.get("CurrencyGain") or {}
        if (gain.get("Currency") or "").endswith("PrayerPoints"):
            combat.append(("Buryable", it["Id"], item_name(it.get("DisplayName")) if it.get("DisplayName") else it["Id"],
                           json.dumps({"Points": gain.get("Quantity", 0)})))
    # Toolbelt items that get used up (Sightings Logs per Mining hit, Lockpicks
    # per chest...) so the Money page knows when an action eats a limited item
    for it in objects.get("Item", []):
        tb = (it.get("Capabilities") or {}).get("MelvorBase:Toolbelt") or {}
        if tb.get("ConsumesOn"):
            combat.append(("ToolbeltUse", it["Id"], item_name(it.get("DisplayName")) if it.get("DisplayName") else it["Id"],
                           json.dumps({"Slot": tb.get("FitsInSlot"), "ConsumesOn": tb["ConsumesOn"]})))
    for c in objects.get("QuestCategory", []):
        combat.append(("QuestCategory", c["Id"], item_name(c.get("DisplayName")) if c.get("DisplayName") else c["Id"],
                       json.dumps(c)))
    for it in objects["Item"]:
        caps = it.get("Capabilities") or {}
        if "MelvorBase:Equipment" in caps:
            combat.append(("Equipment", it["Id"], item_name(it["DisplayName"]), json.dumps(it)))
        if "MelvorBase:Openable" in caps:
            combat.append(("Openable", it["Id"], item_name(it["DisplayName"]), json.dumps(it)))
        if "MelvorBase:Food" in caps:
            combat.append(("Food", it["Id"], item_name(it["DisplayName"]), json.dumps(it)))

    # ---- Skills ------------------------------------------------------
    skills = [(s, s, group, s in m.SUPPORTED_SKILLS) for group, names in SKILL_GROUPS.items() for s in names]
    known = {s[0] for s in skills}
    for a in actions:
        if a[1] not in known:
            skills.append((a[1], a[1], "Non-Combat", False))
            known.add(a[1])

    # ---- Write everything -------------------------------------------
    conn = connect()
    try:
        with conn.cursor() as cur:
            print("Rebuilding tables...")
            run_sql_file(cur, PROJECT_ROOT / "sql" / "schema.sql")
            bulk(cur, "INSERT INTO skill VALUES (%s,%s,%s,%s)", skills)
            bulk(cur, "INSERT INTO item VALUES (%s,%s,%s,%s,%s)", list(items.values()))
            bulk(cur, "INSERT INTO action VALUES (" + ",".join(["%s"] * 17) + ")", actions)
            bulk(cur, "INSERT INTO action_input VALUES (%s,%s,%s)", inputs)
            bulk(cur, "INSERT INTO action_output VALUES (%s,%s,%s,%s,%s)", outputs)
            bulk(cur, "INSERT INTO requirement (owner_type, owner_id, req_type, target_id, level, amount, is_or, is_secondary)"
                      " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", reqs)
            bulk(cur, "INSERT INTO shop_purchase VALUES (%s,%s,%s,%s,%s)", shop)
            bulk(cur, "INSERT INTO shop_cost VALUES (%s,%s,%s,%s)", shop_costs)
            bulk(cur, "INSERT INTO shop_provides VALUES (%s,%s,%s)", shop_gives)
            bulk(cur, "INSERT INTO quest VALUES (%s,%s,%s,%s,%s)", quests)
            bulk(cur, "INSERT INTO quest_step VALUES (%s,%s,%s,%s)", steps)
            bulk(cur, "INSERT INTO quest_reward VALUES (%s,%s,%s,%s)", rewards)
            bulk(cur, "INSERT INTO constellation VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", constellations)
            bulk(cur, "INSERT INTO astrology_node VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", nodes)
            bulk(cur, "INSERT INTO bonus (source_type, source_id, scope, stats_type, stat_name, stat_group, value,"
                      " ctx_skill, ctx_json, condition_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", bonuses)
            bulk(cur, "INSERT INTO recipe_category VALUES (%s,%s,%s)", categories)
            bulk(cur, "INSERT INTO combat_object VALUES (%s,%s,%s,%s)", combat)
            bulk(cur, "INSERT INTO guild_task VALUES (%s,%s,%s,%s,%s,%s,%s)", guild_tasks)
            bulk(cur, "INSERT INTO guild_rank VALUES (%s,%s,%s,%s,%s)", guild_ranks)
            bulk(cur, "INSERT INTO guild_bonus VALUES (%s,%s,%s,%s)", guild_bonuses)

            # Patch history: replace this version's snapshot, keep older ones
            cur.execute("DELETE FROM action_history WHERE version = %s", (version,))
            bulk(cur, "INSERT INTO action_history VALUES (%s,%s,%s,%s,%s)",
                 [(version, a[0], a[6], a[7], a[9]) for a in actions])
            cur.execute("INSERT INTO data_version VALUES (%s,%s,%s,%s)",
                        (version, datetime.datetime.now(), len(items), len(actions)))

            # Patch notes: snapshot every game object for this version, then
            # compare with the previous version that was loaded
            print("Saving the patch-notes snapshot...")
            snap = patchdiff.snapshot(package["Objects"])
            cur.execute("DELETE FROM object_snapshot WHERE version = %s", (version,))
            bulk(cur, "INSERT INTO object_snapshot VALUES (%s,%s,%s,%s,%s)",
                 [(version, k, i, n, b) for k, i, n, b in snap], chunk=200)
            cur.execute("INSERT IGNORE INTO version_log VALUES (%s,%s)", (version, datetime.datetime.now()))
            cur.execute("SELECT version FROM version_log WHERE version <> %s "
                        "ORDER BY first_loaded DESC LIMIT 1", (version,))
            prev = cur.fetchone()
            if prev:
                prev = prev[0]
                cur.execute("SELECT kind, object_id, name, body FROM object_snapshot WHERE version = %s", (prev,))
                old = {(k, i): (n, b) for k, i, n, b in cur.fetchall()}
                new = {(k, i): (n, b) for k, i, n, b in snap}
                found = patchdiff.changes(old, new)
                cur.execute("DELETE FROM patch_change WHERE from_version = %s AND to_version = %s", (prev, version))
                bulk(cur, "INSERT INTO patch_change VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                     [(prev, version, c["area"], c["kind"], c["id"], c["name"], c["type"],
                       json.dumps(c["fields"], default=str)) for c in found], chunk=200)
                print(f"Patch notes {prev} -> {version}: {len(found)} things changed")
            else:
                print("Patch notes: first version loaded, nothing to compare with yet")

            print("Creating views...")
            run_sql_file(cur, PROJECT_ROOT / "sql" / "views.sql")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"Loaded {len(items)} items, {len(actions)} actions, {len(shop)} shop purchases, "
          f"{len(quests)} quests, {len(constellations)} constellations, {len(nodes)} nodes, "
          f"{len(bonuses)} bonuses, {len(guild_tasks)} guild tasks, {len(reqs)} requirements, "
          f"{len(combat)} combat records.")
    if skipped:
        print(f"Skipped {len(skipped)} recipes (no skill, or not in any skill's menu): {', '.join(skipped[:10])}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('Usage: python loader/load_gamedata.py "E:\\Tools\\MelvorExtract"')
    main(sys.argv[1])
