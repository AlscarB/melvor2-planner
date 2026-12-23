"""
database.py - facts for the Database page (monsters and items).

Monsters: stats, special attacks, where they live (areas, dungeons, Slayer
masters) and their drops with the chance per kill.
Items: what it is, gear stats, who drops it (monsters and chests), and what
uses it (skill recipes and shop purchases).

Drop chances follow the game's drop tables (the same ones combat.py uses
for loot value):
  - FixedItems always drop (100%).
  - Each ItemTable rolls once per kill with its Chance; if it hits, ONE item
    is picked by weight. So an item's chance per kill = table chance x its
    weight / the table's total weight.
"""
import json
import re

from planner import combat as cb
from planner.quests import strip


def _avg(e):
    return (e.get("MinQuantity", 1) + e.get("MaxQuantity", 1)) / 2


def _qty(e):
    lo, hi = e.get("MinQuantity", 1), e.get("MaxQuantity", 1)
    return f"{lo}" if lo == hi else f"{lo}-{hi}"


def one_in(p):
    """0.02 -> '1 in 50' (100% -> 'Always')."""
    if p >= 0.9995:
        return "Always"
    if p <= 0:
        return "-"
    n = 1 / p
    return f"1 in {n:,.0f}" if n >= 10 else f"1 in {n:,.1f}".replace(".0", "")


# ---------------------------------------------------------------------
# Monsters
# ---------------------------------------------------------------------

def drops(cd, gd, eid):
    """[{item, name, chance, qty, avg_qty, each, gp}] for one kill, best value
    first, plus (coins min, coins max). each = sell price, or for chests the
    average value of what's inside."""
    d = cd.enemies[eid].get("Drops") or {}
    rows = {}

    def add(i, p, e):
        i = strip(i)
        r = rows.setdefault(i, {"item": i, "name": (gd.items.get(i) or {}).get("name", i), "chance": 0.0,
                                "qty": _qty(e), "avg_qty": 0.0, "each": cb.chest_value(gd, i),
                                "chest": cb.chest_value(gd, i) != (gd.items.get(i) or {}).get("sell_gp", 0)})
        r["chance"] = 1 - (1 - r["chance"]) * (1 - p)        # in two tables: chance of at least one
        r["avg_qty"] += p * _avg(e)

    for e in d.get("FixedItems") or []:
        add(e["Item"], 1.0, e)
    for table in d.get("ItemTables") or []:
        tw = sum(x["Weight"] for x in table["Table"]) or 1
        for e in table["Table"]:
            add(e["Item"], table["Chance"] * e["Weight"] / tw, e)
    out = list(rows.values())
    for r in out:
        r["gp"] = r["avg_qty"] * r["each"]
    out.sort(key=lambda r: (-r["chance"], -r["gp"]))
    coins = [c for c in d.get("FixedCurrencies") or [] if strip(c["Currency"]) == "GoldPieces"]
    lo = sum(c.get("MinQuantity", 0) for c in coins)
    hi = sum(c.get("MaxQuantity", 0) for c in coins)
    return out, (lo, hi)


def dungeon_of(cd, gd):
    """{enemy id: [dungeon names]} by finding enemy ids inside each dungeon."""
    out = {}
    for did, raw in (gd.combat.get("Dungeon") or {}).items():
        name = raw.get("DisplayName") or did
        if isinstance(name, dict):
            name = name.get("Singular") or did
        for eid in set(re.findall(r'"MelvorBase:([A-Za-z0-9_]+)"', json.dumps(raw))):
            if eid in cd.enemies:
                out.setdefault(eid, []).append(name)
    return out


def slayer_masters_of(cd, gd):
    """{enemy id: [master names]}: masters give tasks for enemies in their areas."""
    out = {}
    for mid, m in (gd.combat.get("SlayerMaster") or {}).items():
        name = cb.display(m) or mid
        for a in m.get("Areas") or []:
            for e in cd.areas.get(strip(a), {}).get("Enemies") or []:
                lst = out.setdefault(strip(e), [])
                if name not in lst:
                    lst.append(name)
    return out


def special_text(cd, attack_id, chance):
    """'Hop Kick (75% of attacks): 2 hits of 80% damage; may stagger (20%)'."""
    a = cd.attacks.get(attack_id) or {}
    name = cb.display(a) or attack_id
    hits = []
    for h in a.get("Hits") or []:
        pct = [d["Formula"]["Data"].get("Percent") for d in h.get("Damage") or []
               if (d.get("Formula") or {}).get("Data", {}).get("Percent") is not None]
        n = h.get("Count", 1)
        if pct:
            hits.append(f"{n} hit{'s' if n != 1 else ''} of {pct[0]:.0%} damage")
        else:
            hits.append(f"{n} hit{'s' if n != 1 else ''}")
    effects = []
    for e in (a.get("OnHitEffects") or []) + (a.get("PreHitEffects") or []):
        data = (e.get("Effect") or {}).get("Data") or {}
        eff = strip(data.get("Effect") or (e.get("Effect") or {}).get("Type") or "")
        eff = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", eff).lower()
        who = "on you" if e.get("AppliesTo") == "Target" else "on itself"
        effects.append(f"{eff} {who}" + (f" ({e['Chance']:.0%})" if e.get("Chance", 1) < 1 else ""))
    text = f"{name} ({chance:.0%} of its attacks)"
    if hits:
        text += ": " + ", ".join(hits)
    if effects:
        text += "; " + ", ".join(effects)
    return text


def monster_facts(cd, gd, eid):
    """Everything about one monster that doesn't depend on your save."""
    from planner import combat_guild as cg
    raw = cd.enemies[eid]
    en, stances = cb.build_enemy(cd, eid)
    stats, _, _ = cb._stats_block(raw.get("Stats"))
    styles = sorted(cg.enemy_styles(cd, eid))
    evasion = {}
    for st_id in ("Stab", "Slash", "Crush", "Accurate", "LongRange", "Offensive"):
        if st_id in cd.stances:
            label = {"Accurate": "Ranged", "LongRange": "Ranged (long range)", "Offensive": "Magic"}.get(st_id, st_id)
            if label not in evasion:
                evasion[label] = cb.evasion(cd, en, st_id)
    try:
        mx = cb.max_hit(cd, en, player=False)
    except Exception:                            # noqa: BLE001
        mx = None
    return {"id": eid, "name": cb.display(raw) or eid, "level": cg.enemy_combat_level(cd, eid),
            "hp": en.max_hp, "styles": styles, "element": en.element,
            "attack_speed": en.interval / 1000, "max_hit": mx, "armour": en.armour, "ward": en.ward,
            "levels": {strip(x["Key"]): x["Value"] for x in raw.get("Levels") or []},
            "evasion": evasion,
            "stances": [(cd.stances.get(s, {}).get("DisplayName") or s, w) for s, w in stances],
            "specials": [special_text(cd, strip(a["Attack"]), a.get("Chance", 0)) for a in raw.get("Attacks") or []],
            "areas": [cd.areas[a].get("DisplayName") or a for a in cd.enemy_areas.get(eid) or [] if a in cd.areas],
            "stats": stats}


# ---------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------

def dropped_by(cd, gd):
    """{item: [{enemy, name, chance, qty}]} for every monster, best chance first.
    Also chests: {item: [{chest, name, chance, qty}]} (one weighted roll per
    opening, plus always-drops)."""
    mon, chests = {}, {}
    for eid in cd.enemies:
        rows, _ = drops(cd, gd, eid)
        for r in rows:
            mon.setdefault(r["item"], []).append({"enemy": eid, "name": cb.display(cd.enemies[eid]) or eid,
                                                  "chance": r["chance"], "qty": r["qty"]})
    for cid, raw in cb._openables(gd).items():
        op = ((raw or {}).get("Capabilities") or {}).get("MelvorBase:Openable") or {}
        tw = sum(e["Weight"] for e in op.get("DropTable") or []) or 1
        cname = (gd.items.get(cid) or {}).get("name", cid)
        for e in op.get("DropTable") or []:
            chests.setdefault(strip(e["Item"]), []).append({"chest": cid, "name": cname,
                                                            "chance": e["Weight"] / tw, "qty": _qty(e)})
        for e in op.get("AlwaysDrops") or []:
            chests.setdefault(strip(e["Item"]), []).append({"chest": cid, "name": cname, "chance": 1.0,
                                                            "qty": _qty(e)})
    for d in (mon, chests):
        for v in d.values():
            v.sort(key=lambda x: -x["chance"])
    return mon, chests


def used_in(rates, item):
    """Skill actions that use this item: [{action_id, name, skill, per_action}]."""
    out = []
    for r in rates:
        for i, q in r.get("inputs") or []:
            if i == item:
                out.append({"action_id": r["action_id"], "name": r["name"], "skill": r["skill"], "per_action": q,
                            "level": r.get("level_req")})
    out.sort(key=lambda x: (x["skill"], x["level"] or 0))
    return out


def shop_uses(gd, costs, item):
    """Shop purchases that cost this item: [{purchase, name, qty}]."""
    subs = gd.combat.get("ShopSub") or {}
    out = []
    for c in costs:
        if not c["is_currency"] and c["cost_id"] == item:
            out.append({"purchase": c["purchase_id"],
                        "name": (subs.get(c["purchase_id"]) or {}).get("Name") or c["purchase_id"],
                        "qty": c["qty"]})
    return out


def item_type(cd, gd, item):
    """A short type: gear slot, Food, Chest, or Material."""
    if item in cd.items:
        t = strip(cb.equipment_of(cd.items[item]).get("Type") or "")
        if t:
            return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t)
    if item in (gd.combat.get("Food") or {}):
        return "Food"
    if item in cb._openables(gd):
        return "Chest"
    return "Material"


def gear_facts(cd, item):
    """Slot, bonuses and requirements for a piece of gear, or None."""
    if item not in cd.items:
        return None
    eq = cb.equipment_of(cd.items[item])
    stats, _, _ = cb._stats_block(eq.get("Stats"))
    reqs = []
    for r in eq.get("Requirements") or []:
        d = r.get("Data") or {}
        if strip(r.get("Type")) == "Level":
            reqs.append(f"{strip((d.get('Component') or {}).get('Entity'))} level {d.get('Level')}")
        else:
            reqs.append(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", strip(r.get("Type"))))
    return {"slot": strip(eq.get("Type") or ""), "stats": stats, "requirements": reqs,
            "occupies": [strip(x) for x in eq.get("OccupiesSlots") or []]}
