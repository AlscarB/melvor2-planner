"""
unlocks.py - what each skill level unlocks (the Level unlocks page), like
RuneScape's skill guides: gear you can wear, actions you can do (in any skill,
so Strength shows trapless hunting), prayers, spells, imbuements, shop
upgrades, toolbelt items, locations, skills opening up, slots, farming plots,
Ranching enclosures, Agility, Thieving distractions, combat areas, dungeons,
Slayer masters, Astrology constellations and nodes, and quests.

Requirements in the game data look like this:
  {"Type": "MelvorBase:Level",
   "Data": {"Component": {"Entity": "MelvorBase:Defence", "Component": "Experience"},
            "Level": 40, "IsOr": false}}
A list of them is a ConditionGroup (Conditions/ConditionGroup.cs). A
requirement with IsOr = true joins the one BEFORE it as an alternative, so
  [Woodcutting 8, Farming 6 (IsOr)]  means  Woodcutting 8 OR Farming 6.
Everything else has to be met (AND).

Each row: {skill, level, type, id, name, also, needs, link}
  needs = the groups this thing needs, [[(skill, level), ...], ...]: one
          inner list per requirement, more than one entry = "any of these"
  also  = the same as text, leaving out this row's own skill
          ("Strength 30", "Woodcutting 8 or Farming 6")
  link  = (kind, id) for where a click goes, or None
"""
import json
import re

from planner.combat import strip, display

MAX_LEVEL = 120                          # highest skill level in the game (XP table)

TYPES = ["Gear", "Action", "Location", "Feature", "Prayer", "Spell", "Imbuement", "Shop upgrade",
         "Toolbelt", "Item upgrade", "Slot", "Farming plot", "Ranching", "Agility", "Thieving",
         "Combat area", "Dungeon", "Slayer master", "Constellation", "Astrology node", "Quest"]

# Kinds stored by the loader as "LevelReq" -> (type on the page, skill page to open)
REQ_KINDS = {
    "FishingLocation": ("Location", "Fishing"), "HuntingLocation": ("Location", "Hunting"),
    "ThievingLocation": ("Location", "Thieving"), "AgilityLocation": ("Location", "Agility"),
    "AgilityCourse": ("Agility", "Agility"), "AgilityTechnique": ("Agility", "Agility"),
    "ThievingDistraction": ("Thieving", "Thieving"), "ThievingHeistBonus": ("Thieving", "Thieving"),
    "SkillNavigationOption": ("Feature", None), "QuestsNavigationOption": ("Feature", None),
    "FarmingCategory": ("Feature", "Farming"), "RecipeCategory": ("Feature", None),
    "FiremakingBonfire": ("Feature", "Firemaking"), "Imbuement": ("Imbuement", None),
    "ItemUpgrade": ("Item upgrade", None), "EquipmentSlot": ("Slot", None), "PrayerSlot": ("Slot", None),
    "SlayerMaster": ("Slayer master", None), "RanchingLand": ("Ranching", "Ranching"),
    "RanchingEnclosure": ("Ranching", "Ranching"), "RanchingEnclosureUpgrade": ("Ranching", "Ranching"),
    "AstrologyNode": ("Astrology node", "Astrology"), "Quest": ("Quest", None),
}


# ---------------------------------------------------------------------
# Reading requirement lists
# ---------------------------------------------------------------------

def _level_of(cond):
    """(skill, level) if this condition is a skill level requirement, else None."""
    t, d = cond.get("Type"), cond.get("Data")
    if isinstance(t, str) and t.endswith("Level") and isinstance(d, dict) and "Level" in d:
        comp = d.get("Component") or {}
        if comp.get("Component") == "Experience" and comp.get("Entity"):
            return strip(comp["Entity"]), int(d["Level"])
    return None


def _groups(obj):
    """Every level requirement inside obj as groups: [[(skill, level), ...], ...].
    One inner list per requirement; several entries = any one of them is enough.
    A group whose alternative isn't a level (a quest, say) is left out, because
    the level isn't strictly needed then."""
    out = []

    def is_cond_list(o):
        return isinstance(o, list) and o and all(isinstance(c, dict) and "Type" in c for c in o)

    def walk(o):
        if is_cond_list(o):
            # ConditionGroup.cs: an IsOr condition joins the one before it
            groups = []
            for c in o:
                if (c.get("Data") or {}).get("IsOr") and groups:
                    groups[-1].append(c)
                else:
                    groups.append([c])
            for g in groups:
                lv = [_level_of(c) for c in g]
                if all(lv):
                    out.append(lv)
                for c in g:                         # conditions can hold more conditions
                    walk(c.get("Data"))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return _tidy(out)


def _tidy(groups):
    """Merge plain requirements (highest level per skill), drop level 1 and repeats."""
    plain, alts = {}, []
    for g in groups:
        g = [(s, l) for s, l in g]
        if len(g) == 1:
            s, l = g[0]
            plain[s] = max(l, plain.get(s, 0))
        elif sorted(g) not in [sorted(a) for a in alts]:
            alts.append(g)
    out = [[(s, l)] for s, l in sorted(plain.items()) if l > 1]
    # an "or" group where one choice is level 1 (or already needed) asks for nothing
    for g in alts:
        if any(l <= 1 or plain.get(s, 0) >= l for s, l in g):
            continue
        out.append(g)
    return out


def _text(groups, skip=None):
    """'Strength 30, Woodcutting 8 or Farming 6' (leaving out the group holding skip)."""
    parts = []
    for g in groups:
        if skip is not None and g is skip:
            continue
        parts.append(" or ".join(f"{s} {l}" for s, l in g))
    return ", ".join(parts)


def met(needs, levels):
    """True when your levels meet every group (any one entry per group)."""
    return all(any(levels.get(s, 1) >= l for s, l in g) for g in needs)


def missing(needs, levels):
    """The groups you don't meet yet, as text."""
    return [" or ".join(f"{s} {l}" for s, l in g) for g in needs
            if not any(levels.get(s, 1) >= l for s, l in g)]


def _rows(groups, typ, oid, name, link):
    """One row per skill the thing needs a level in. A skill that's one choice in an
    'or' group still gets a row, with the other choice shown as 'or ...'."""
    out = []
    for g in groups:
        for sk, lv in g:
            others = [f"{s} {l}" for s, l in g if s != sk]
            also = _text(groups, skip=g)
            if others:
                also = ", ".join(filter(None, ["or " + " or ".join(others), also]))
            out.append({"skill": sk, "level": lv, "type": typ, "id": oid, "name": name, "also": also,
                        "needs": groups, "link": link})
    return out


def _raw(r):
    return json.loads(r) if isinstance(r, str) else (r or {})


# ---------------------------------------------------------------------
# Everything
# ---------------------------------------------------------------------

def all_unlocks(gd, shop_names=None):
    """Every level unlock in the game, for every skill."""
    shop_names = shop_names or {}
    C = gd.combat
    rows = []
    item_name = lambda i: (gd.items.get(i) or {}).get("name", i)

    def name_of(o, fallback):
        dn = o.get("DisplayName") if isinstance(o, dict) else None
        return (dn.get("Singular") if isinstance(dn, dict) else dn) or o.get("Name") or fallback

    # Gear: its equip requirements
    for iid, raw in (C.get("Equipment") or {}).items():
        eq = ((raw.get("Capabilities") or {}).get("MelvorBase:Equipment") or {})
        rows += _rows(_groups(eq.get("Requirements") or []), "Gear", iid, item_name(iid), ("item", iid))
    # Toolbelt items
    for tid, raw in (C.get("ToolbeltItem") or {}).items():
        rows += _rows(_groups(raw), "Toolbelt", tid, item_name(tid) if tid in gd.items else name_of(raw, tid),
                      ("item", tid))
    # Prayers and spells: their UnlockRequirements
    for pid, raw in (C.get("Prayer") or {}).items():
        rows += _rows(_groups(raw.get("UnlockRequirements")), "Prayer", pid, name_of(raw, pid), ("prayer", pid))
    for sid, raw in (C.get("MagicSpell") or {}).items():
        rows += _rows(_groups(raw.get("UnlockRequirements")), "Spell", sid, name_of(raw, sid), ("spell", sid))
    # Shop upgrades (requirements are kept apart from the purchase, by purchase id)
    for pid, reqs in (C.get("ShopReqs") or {}).items():
        rows += _rows(_groups(reqs), "Shop upgrade", pid, shop_names.get(pid, pid), ("shop", pid))
    # Farming plots, combat areas, dungeons
    for fid, raw in (C.get("FarmingPlot") or {}).items():
        rows += _rows(_groups(raw.get("Requirements")), "Farming plot", fid, name_of(raw, fid), ("skill", "Farming"))
    for aid, raw in (C.get("CombatArea") or {}).items():
        rows += _rows(_groups(raw.get("UnlockRequirements")), "Combat area", aid, display(raw) or aid, ("combat", aid))
    for did, raw in (C.get("Dungeon") or {}).items():
        rows += _rows(_groups(raw.get("UnlockRequirements")), "Dungeon", did, display(raw) or did, ("combat", did))

    # Skilling actions, in any skill: their own Requirements (so trapless hunting
    # shows under Strength, and Mining-locked Ranching animals under Mining)
    for a in gd.actions:
        raw = _raw(a.get("raw"))
        kind, _, _ = a["action_id"].partition(":")
        keep = {"Requirements": raw.get("Requirements")}
        if a["action_id"].endswith("Trapless"):          # the trapless twin needs both lists
            keep["TraplessRequirements"] = raw.get("TraplessRequirements")
        if kind == "AstrologyConstellation":             # both lists must be met to study it
            keep["SecondaryRequirements"] = raw.get("SecondaryRequirements")
        groups = _groups(keep)
        lv = a.get("level_req") or 0
        if a.get("skill_id") and lv > 1:                 # the level the loader stored, to be safe
            groups = _tidy(groups + [[(a["skill_id"], lv)]])
        typ = "Constellation" if kind == "AstrologyConstellation" else "Action"
        link = ("skill", "Astrology") if typ == "Constellation" else ("action", a["action_id"])
        rows += _rows(groups, typ, a["action_id"], a["name"], link)

    # Everything else with a level requirement (stored by the loader as LevelReq)
    for key, rec in (C.get("LevelReq") or {}).items():
        kind = rec.get("Kind")
        if kind not in REQ_KINDS:
            continue
        typ, page = REQ_KINDS[kind]
        name = rec.get("Name") or rec.get("Id")
        link = ("skill", page) if page else None
        if kind == "SkillNavigationOption":
            name, link = f"The {name} skill", ("skill", name)
        elif kind == "QuestsNavigationOption":
            name, link = "Quests", ("quests", None)
        elif kind == "AstrologyNode":
            name = f"{rec.get('Constellation') or ''} {name}".strip()
        elif kind == "ItemUpgrade" and rec.get("Item"):
            name, link = item_name(rec["Item"]), ("item", rec["Item"])
        elif kind == "PrayerSlot":                    # CombatSlot2 -> "Combat prayer slot 2"
            num = "".join(ch for ch in rec["Id"] if ch.isdigit())
            words = re.sub(r"(?<!^)(?=[A-Z])", " ", rec["Id"].rstrip("0123456789").replace("Slot", "")).lower()
            name = f"{words.capitalize()} prayer slot {num}".strip()
        elif kind == "EquipmentSlot" and "slot" not in name.lower():
            name = f"{name} slot"
        elif kind in ("Imbuement",):
            link = ("spell", rec["Id"])
        elif kind == "SlayerMaster":
            name, link = f"{name} (Slayer master)", ("combat", None)
        elif kind == "Quest":
            name, link = f"{name} (to start)", ("quests", rec["Id"])
        rows += _rows(_groups(rec.get("Reqs")), typ, key, name, link)

    # A few ask for more than the level cap (placeholders for later updates): say so
    for r in rows:
        if r["level"] > MAX_LEVEL:
            r["name"] += " (above the level cap for now)"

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
