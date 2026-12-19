"""
patchdiff.py - "what changed between two game versions".

How it works
  1. snapshot()  When the loader runs, every game object (items, recipes,
                 enemies, shop purchases, quests...) is saved as compact JSON,
                 minus purely visual fields (icons, sprites, audio, colours,
                 descriptions and dialogue). One snapshot per game version.
  2. diff()      Compares two snapshots of the same object field by field.
                 Lists are matched by what's IN them (an ingredient's item, a
                 drop's item, an enemy, an Id), not by position, so a
                 reordered drop table doesn't show up as twenty changes.
  3. changes()   Every object that's new, removed or changed between two
                 versions, with plain-English lines for the Patch notes page.

Nothing here touches the database; the loader and the page do that.
"""
import json
import re

# Fields that only change how things LOOK, never how they play
SKIP_KEYS = re.compile(r"(Icon|Image|Sprite|Texture|Audio|Sound|Music|Color|Colour|Animation|Description|"
                       r"Dialogue|Tooltip|Media|Particle|Shader|Visual|Thumbnail|Portrait|Background|"
                       r"Priority|SortOrder|DisplayOrder)", re.I)
# Whole object types that are presentation only
SKIP_KINDS = re.compile(r"(Audio|Music|Sound|Theme|Tutorial|Cutscene|Credits|Notification|Font|Keybind|"
                        r"Setting|Language|Localisation|Localization)", re.I)
# Keys that identify a list entry, in the order we try them
LIST_KEYS = ("Id", "Key", "Item", "Enemy", "Recipe", "Animal", "Currency", "Skill", "Obstacle", "Attack",
             "Prayer", "Spell", "Quest", "Category", "Stat")

# Which page section each object type goes in
AREAS = [
    ("Combat", re.compile(r"^(Enemy|CombatArea|Dungeon|Attack|Prayer|MagicSpell|SlayerMaster|CombatStyle|"
                          r"AttackStance|WeaponType|DamageOverTimeEffect|StunEffect|EquipmentSetBonus)")),
    ("Items", re.compile(r"^Item$")),
    ("Shop", re.compile(r"^Shop")),
    ("Quests", re.compile(r"^Quest")),
    ("Astrology", re.compile(r"^Astrology|^Constellation")),
    ("Guild", re.compile(r"^MasteryGuild")),
    ("Skills", re.compile(r"(Recipe|Animal|Obstacle|Course|Rock|Tree|Fish|Area|Target|Path)")),
]


def area_of(kind):
    for name, rx in AREAS:
        if rx.search(kind):
            return name
    return "Other"


def strip_prefix(v):
    return v.split(":", 1)[1] if isinstance(v, str) and v.startswith("MelvorBase:") else v


def lean(obj):
    """Copy of a game object without the visual-only fields."""
    if isinstance(obj, dict):
        return {k: lean(v) for k, v in obj.items() if not SKIP_KEYS.search(k)}
    if isinstance(obj, list):
        return [lean(v) for v in obj]
    return obj


def name_of(obj):
    d = obj.get("DisplayName")
    if isinstance(d, dict):                    # items: {"Singular", "Plural"}
        d = d.get("Singular") or d.get("Text") or d.get("Plural")
    return d if isinstance(d, str) and d else obj.get("Id", "?")


def snapshot(objects):
    """[(kind, id, name, compact json)] for every game object worth tracking."""
    out = []
    for kind, items in objects.items():
        if SKIP_KINDS.search(kind) or not isinstance(items, list):
            continue
        for o in items:
            if isinstance(o, dict) and o.get("Id"):
                out.append((kind, o["Id"], name_of(o)[:160],
                            json.dumps(lean(o), separators=(",", ":"), sort_keys=True)))
    return out


# ---------------------------------------------------------------------
# Field-by-field comparison
# ---------------------------------------------------------------------

def _entry_key(e, i):
    """What identifies a list entry: its item / enemy / Id..., else its position."""
    if isinstance(e, dict):
        for k in LIST_KEYS:
            v = e.get(k)
            if isinstance(v, str) and v:
                return strip_prefix(v)
            if isinstance(v, dict) and isinstance(v.get("Name"), str):   # modifier: Stat {"Name": ...}
                return v["Name"]
    return f"#{i + 1}"


def flatten(obj, path=()):
    """{path tuple: value} for every leaf. Lists of dicts are keyed by
    their entries' identity; lists of plain values become one value."""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, path + (k,)))
    elif isinstance(obj, list):
        if obj and all(isinstance(e, dict) for e in obj):
            seen = {}
            for i, e in enumerate(obj):
                key = _entry_key(e, i)
                seen[key] = seen.get(key, 0) + 1
                if seen[key] > 1:                      # duplicates: number them
                    key = f"{key} ({seen[key]})"
                out.update(flatten(e, path + (f"[{key}]",)))
        else:
            out[path] = tuple(strip_prefix(v) for v in obj) if obj else ()
    else:
        out[path] = strip_prefix(obj)
    return out


def diff(old, new):
    """[(path, old value, new value)] for everything that differs.
    None on one side = the field (or list entry) was added / removed."""
    a, b = flatten(old), flatten(new)
    out = []
    for p in sorted(set(a) | set(b), key=lambda t: [str(x) for x in t]):
        if a.get(p, "∅") != b.get(p, "∅"):
            out.append((p, a.get(p), b.get(p)))
    return out


def changes(old_snap, new_snap):
    """Compare two snapshots: {(kind, id): (name, json)} each.
    Returns [{kind, id, name, area, type: new|removed|changed, fields: [...]}]."""
    out = []
    for key in sorted(set(old_snap) | set(new_snap)):
        kind, oid = key
        if key not in old_snap:
            out.append({"kind": kind, "id": oid, "name": new_snap[key][0], "area": area_of(kind),
                        "type": "new", "fields": []})
        elif key not in new_snap:
            out.append({"kind": kind, "id": oid, "name": old_snap[key][0], "area": area_of(kind),
                        "type": "removed", "fields": []})
        elif old_snap[key][1] != new_snap[key][1]:
            fields = diff(json.loads(old_snap[key][1]), json.loads(new_snap[key][1]))
            if fields:
                out.append({"kind": kind, "id": oid, "name": new_snap[key][0], "area": area_of(kind),
                            "type": "changed",
                            "fields": [{"path": list(p), "old": o, "new": n} for p, o, n in fields]})
    return out


# ---------------------------------------------------------------------
# Plain English for the page
# ---------------------------------------------------------------------

def _words(s):
    s = str(s).strip("[]")
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)


def path_label(path):
    """('Ingredients', 'Items', '[CopperOre]', 'Quantity') -> 'Ingredients › Copper Ore › Quantity'.
    Wrapper keys that add nothing ('Data', 'Items', 'Component') are dropped."""
    parts = [p for p in path if p not in ("Data", "Items", "Component", "Capabilities", "Value")]
    parts = [p.replace("MelvorBase:", "") for p in parts]
    return " › ".join(_words(p) for p in parts) or "Value"


def _fmt(v):
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.4g}"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, tuple):
        return ", ".join(_words(x) for x in v) if v else "none"
    return _words(v)


def describe(field):
    """One line: 'Base Experience: 15 → 18 (+20%)'."""
    o, n = field["old"], field["new"]
    if isinstance(o, list):
        o = tuple(o)
    if isinstance(n, list):
        n = tuple(n)
    label = path_label(field["path"])
    if o is None:
        return f"{label}: added ({_fmt(n)})"
    if n is None:
        return f"{label}: removed (was {_fmt(o)})"
    line = f"{label}: {_fmt(o)} → {_fmt(n)}"
    if isinstance(o, (int, float)) and isinstance(n, (int, float)) and not isinstance(o, bool) and o:
        line += f" ({(n - o) / abs(o):+.0%})"
    return line
