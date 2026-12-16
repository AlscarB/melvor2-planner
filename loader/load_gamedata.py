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
import os
import re
import sys
import json
import datetime
from collections import defaultdict
from pathlib import Path

import pymysql
from dotenv import load_dotenv

# Let this script import mechanics.py from the same folder
sys.path.insert(0, str(Path(__file__).parent))
import mechanics as m
from mechanics import strip

PROJECT_ROOT = Path(__file__).resolve().parent.parent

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


# ---------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------

def env(*names, default=None, required=True):
    """Return the first of these environment variables that is set.
    Uses the same TIDB_ names as the OSRS tracker, so its .env can be
    copied across. The older DB_ names still work as a fallback."""
    for name in names:
        if os.environ.get(name):
            return os.environ[name]
    if default is not None or not required:
        return default
    sys.exit(f"Missing setting in .env: {names[0]}")


def connect():
    load_dotenv(PROJECT_ROOT / ".env")
    host = env("TIDB_HOST", "DB_HOST", default="localhost")

    # TiDB Cloud only accepts encrypted (SSL/TLS) connections.
    # Use the CA file from .env if given, otherwise certifi's bundle,
    # which works on any Windows PC without hunting for a cert file.
    ca = env("TIDB_SSL_CA", "TIDB_CA_PATH", "DB_SSL_CA", required=False)
    if ca:
        ssl = {"ca": ca}
    elif "tidbcloud.com" in host:
        import certifi
        ssl = {"ca": certifi.where()}
    else:
        ssl = None  # local MySQL/MariaDB for testing

    return pymysql.connect(
        host=host,
        port=int(env("TIDB_PORT", "DB_PORT", default="4000")),
        user=env("TIDB_USER", "DB_USER"),
        password=env("TIDB_PASSWORD", "DB_PASSWORD"),
        database=env("TIDB_DATABASE", "TIDB_DB", "TIDB_DB_NAME", "DB_NAME"),
        ssl=ssl,
        autocommit=False,
    )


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

    actions, inputs, outputs, reqs = [], [], [], []
    skipped = []
    for source_type, (fixed_skill, handler) in m.HANDLERS.items():
        for r in objects.get(source_type, []):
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
                rates["note"], r.get("Icon") or r.get("Media"),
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
        for x in rw.get("Currencies", []):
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

    loaded_nodes = {row[0] for row in nodes}
    for node in objects["AstrologyNode"]:
        if node["Id"] not in loaded_nodes:
            continue
        for scope in ("Global", "Component", "CombatEffect"):
            for b in (node.get("Bonuses") or {}).get(scope, []):
                stat = b.get("Stat") or {}
                if isinstance(stat, str):
                    stat = {"Name": stat}
                ctx = b.get("LocalContext") or {}
                comp = ctx.get("Component") or {}
                # The narrower target, if any: a category, recipe or item
                detail = next((strip(v) for k, v in ctx.items() if k != "Component" and isinstance(v, str)), None)
                bonuses.append((node["Id"], scope, strip(stat.get("StatsType")), stat.get("Name"),
                                b.get("Value"), strip(comp.get("Entity")), detail, json.dumps(b)))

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
            bulk(cur, "INSERT INTO action VALUES (" + ",".join(["%s"] * 16) + ")", actions)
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
            bulk(cur, "INSERT INTO node_bonus (node_id, scope, stat_type, stat_name, value, target_skill, target_detail, raw_json)"
                      " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", bonuses)

            # Patch history: replace this version's snapshot, keep older ones
            cur.execute("DELETE FROM action_history WHERE version = %s", (version,))
            bulk(cur, "INSERT INTO action_history VALUES (%s,%s,%s,%s,%s)",
                 [(version, a[0], a[6], a[7], a[9]) for a in actions])
            cur.execute("INSERT INTO data_version VALUES (%s,%s,%s,%s)",
                        (version, datetime.datetime.now(), len(items), len(actions)))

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
          f"{len(bonuses)} node bonuses, {len(reqs)} requirements.")
    if skipped:
        print(f"Skipped {len(skipped)} recipes with no skill: {', '.join(skipped[:10])}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('Usage: python loader/load_gamedata.py "E:\\Tools\\MelvorExtract"')
    main(sys.argv[1])
