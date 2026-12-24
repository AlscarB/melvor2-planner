"""
unlocks.py - what each skill level unlocks (the Level unlocks page), like
RuneScape's skill guides: gear you can wear, actions you can do, prayers,
spells, shop upgrades, toolbelt items, farming plots, combat areas,
dungeons and Astrology constellations.

Most things in the game data list their requirements in the same shape:
  {"Type": "MelvorBase:Level",
   "Data": {"Component": {"Entity": "MelvorBase:Defence", "Component": "Experience"},
            "Level": 40}}
so one finder (_level_reqs) reads them all. Skilling actions use the
level_req the loader already stores.

Each row: {skill, level, type, id, name, also, link}
  also = the other level requirements ("Strength 40"), so a crossbow that
         needs Ranged 50 and Strength 40 shows under both skills
  link = (kind, id) for where a click goes
"""
from planner.combat import strip, display

TYPES = ["Gear", "Action", "Prayer", "Spell", "Shop upgrade", "Toolbelt", "Farming plot",
         "Combat area", "Dungeon", "Constellation"]


def _level_reqs(obj):
    """Every (skill, level) requirement anywhere inside a game object."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            t = o.get("Type")
            d = o.get("Data")
            if isinstance(t, str) and t.endswith("Level") and isinstance(d, dict) and "Level" in d:
                comp = d.get("Component") or {}
                if comp.get("Component") == "Experience" and comp.get("Entity"):
                    found.append((strip(comp["Entity"]), int(d["Level"])))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return found


def _name(o, fallback):
    dn = o.get("DisplayName") if isinstance(o, dict) else None
    return (dn.get("Singular") if isinstance(dn, dict) else dn) or o.get("Name") or fallback


def _rows_from(obj, typ, oid, name, link, reqs_obj=None):
    """One row per skill the object needs a level in."""
    reqs = _level_reqs(reqs_obj if reqs_obj is not None else obj)
    best = {}
    for sk, lv in reqs:                         # the highest level asked for each skill
        best[sk] = max(lv, best.get(sk, 0))
    out = []
    for sk, lv in best.items():
        if lv <= 1:
            continue                            # level 1 = nothing to unlock
        also = ", ".join(f"{s} {l}" for s, l in sorted(best.items()) if s != sk and l > 1)
        out.append({"skill": sk, "level": lv, "type": typ, "id": oid, "name": name, "also": also,
                    "link": link})
    return out


def all_unlocks(gd, shop_names=None):
    """Every level unlock in the game, for every skill."""
    shop_names = shop_names or {}
    C = gd.combat
    rows = []
    item_name = lambda i: (gd.items.get(i) or {}).get("name", i)

    # Gear: its equip requirements
    for iid, raw in (C.get("Equipment") or {}).items():
        eq = ((raw.get("Capabilities") or {}).get("MelvorBase:Equipment") or {})
        rows += _rows_from(raw, "Gear", iid, item_name(iid), ("item", iid), eq.get("Requirements") or [])
    # Toolbelt items
    for tid, raw in (C.get("ToolbeltItem") or {}).items():
        rows += _rows_from(raw, "Toolbelt", tid, item_name(tid) if tid in gd.items else _name(raw, tid),
                           ("item", tid))
    # Prayers and spells: their UnlockRequirements
    for pid, raw in (C.get("Prayer") or {}).items():
        rows += _rows_from(raw, "Prayer", pid, _name(raw, pid), ("prayer", pid), raw.get("UnlockRequirements"))
    for sid, raw in (C.get("MagicSpell") or {}).items():
        rows += _rows_from(raw, "Spell", sid, _name(raw, sid), ("spell", sid), raw.get("UnlockRequirements"))
    # Shop upgrades (requirements are kept apart from the purchase, by purchase id)
    for pid, reqs in (C.get("ShopReqs") or {}).items():
        rows += _rows_from(reqs, "Shop upgrade", pid, shop_names.get(pid, pid), ("shop", pid), reqs)
    # Farming plots, combat areas, dungeons
    for fid, raw in (C.get("FarmingPlot") or {}).items():
        rows += _rows_from(raw, "Farming plot", fid, _name(raw, fid), ("skill", "Farming"))
    for aid, raw in (C.get("CombatArea") or {}).items():
        rows += _rows_from(raw, "Combat area", aid, display(raw) or aid, ("combat", aid))
    for did, raw in (C.get("Dungeon") or {}).items():
        rows += _rows_from(raw, "Dungeon", did, display(raw) or did, ("combat", did))
    # Astrology constellations
    for cid, c in (gd.constellations or {}).items():
        if (c.get("astro_level_req") or 0) > 1:
            rows.append({"skill": "Astrology", "level": c["astro_level_req"], "type": "Constellation",
                         "id": cid, "name": c["name"], "also": "", "link": ("skill", "Astrology")})
    # Skilling actions (trees, ores, recipes, animals...)
    for a in gd.actions:
        lv = a.get("level_req") or 0
        if lv > 1 and a.get("skill_id"):
            rows.append({"skill": a["skill_id"], "level": lv, "type": "Action", "id": a["action_id"],
                         "name": a["name"], "also": "", "link": ("action", a["action_id"])})

    # The same thing can turn up twice (e.g. an item that's both gear and toolbelt): keep one
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (r["skill"], r["level"], TYPES.index(r["type"]), r["name"])):
        k = (r["skill"], r["level"], r["name"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def for_skill(rows, skill, level=None, types=None, hide_unlocked=False, high_first=False):
    """One skill's unlocks, filtered. level = your level (for hide_unlocked)."""
    out = [r for r in rows if r["skill"] == skill and (not types or r["type"] in types)
           and not (hide_unlocked and level is not None and r["level"] <= level)]
    return sorted(out, key=lambda r: (-r["level"] if high_first else r["level"], TYPES.index(r["type"]), r["name"]))


def coming_up(rows, skill, level, n=3):
    """[(level, [rows])] for the next n levels above yours that unlock something."""
    later = sorted({r["level"] for r in rows if r["skill"] == skill and r["level"] > level})[:n]
    return [(lv, [r for r in rows if r["skill"] == skill and r["level"] == lv]) for lv in later]
