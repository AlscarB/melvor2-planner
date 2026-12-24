"""
containers.py - "open or sell?" for every container in the game (chests,
geodes, nests, survey findings, gifts, reward boxes, shop packs): the
Containers view on the Database page.

What one opening gives (the game's Openable block on the item):
  - AlwaysDrops: every time
  - DropTable:   ONE weighted roll (chance = weight / total weight)
The opened value is the average of that at bank sell prices, with containers
inside containers valued by what's in them too: the same maths Money making
uses (combat.chest_value), so the two pages always agree.

The "kind" (dungeon chest, shop pack...) is worked out from where it comes
from, since the game data doesn't label it.
"""
import json

from planner import combat as cb
from planner.combat import strip, avg_qty

CLOSE = 0.05          # within 5% either way counts as "about the same"


def _openable(gd, item_id):
    raw = gd.combat.get("Openable", {}).get(item_id) or gd.combat.get("Equipment", {}).get(item_id)
    return ((raw or {}).get("Capabilities") or {}).get("MelvorBase:Openable")


def all_containers(gd):
    """Every openable item id."""
    ids = set(gd.combat.get("Openable", {}))
    ids |= {i for i, raw in gd.combat.get("Equipment", {}).items()
            if "MelvorBase:Openable" in ((raw or {}).get("Capabilities") or {})}
    return sorted(ids)


def contents(gd, item_id):
    """What's inside: [{item, name, chance, qty (average when it drops), each, value}]
    where value = chance x qty x each (its share of the opened value). Biggest share first."""
    op = _openable(gd, item_id) or {}
    out = []
    table = op.get("DropTable") or []
    tw = sum(e["Weight"] for e in table) or 1
    for e, chance in [(e, 1.0) for e in op.get("AlwaysDrops") or []] + [(e, e["Weight"] / tw) for e in table]:
        iid = strip(e["Item"])
        q = avg_qty(e)
        each = cb.chest_value(gd, iid, 1)              # a chest inside a chest is worth its contents
        out.append({"item": iid, "name": (gd.items.get(iid) or {}).get("name", iid), "chance": chance,
                    "qty": q, "each": each, "value": chance * q * each,
                    "always": chance >= 1.0 and e in (op.get("AlwaysDrops") or [])})
    out.sort(key=lambda r: -r["value"])
    return out


def _kind(gd, item_id, name, shop_ids, dungeon_ids, monster_ids, skill_of):
    """Which group a container goes in, from where it comes from."""
    n = name.lower()
    if item_id in shop_ids:
        return "Shop pack"
    if item_id in dungeon_ids:
        return "Dungeon chest"
    for word, kind in (("geode", "Geode"), ("nest", "Nest"), ("survey", "Survey finds"),
                       ("gift", "Gift of Ceedyr"), ("reward box", "Agility reward")):
        if word in n:
            return kind
    if item_id in monster_ids:
        return "Monster drop"
    if item_id in skill_of:
        return f"{skill_of[item_id]} find"
    return "Other"


def rows(gd, shop_cost, monster_drops, rates, bank=None):
    """One row per container:
      {item, name, kind, opened, sells_for, verdict, gain, cost_text, per_token,
       have, stack_opened, stack_sold}
    shop_cost = {item: (currency/item id, qty, is_gp)} for shop packs;
    monster_drops = {item: [...]} from database.dropped_by; rates = skill rates
    (to tell which skill finds it)."""
    bank = bank or {}
    # Containers a dungeon gives: anywhere in its data (rewards sit in a few different places)
    dungeon_text = json.dumps(gd.combat.get("Dungeon") or {})
    dungeon_ids = {i for i in all_containers(gd) if f'MelvorBase:{i}"' in dungeon_text}
    skill_of = {}
    for r in rates or []:
        for o in r.get("outputs") or []:
            skill_of.setdefault(o[0], r["skill"])

    out = []
    for iid in all_containers(gd):
        name = (gd.items.get(iid) or {}).get("name", iid)
        opened = cb.chest_value(gd, iid)
        sells = (gd.items.get(iid) or {}).get("sell_gp", 0) or 0
        kind = _kind(gd, iid, name, shop_cost, dungeon_ids, set(monster_drops), skill_of)
        cost_text, per_token = "", None
        if iid in shop_cost:
            cur, qty, is_gp = shop_cost[iid]
            cur_name = "GP" if is_gp else (gd.items.get(cur) or {}).get("name", cur)
            cost_text = f"{qty:,} {cur_name}"
            if qty:
                per_token = opened / qty                 # GP of contents per token (or per GP) spent
        # The verdict compares opening with selling the container as it is
        if sells <= 0 and opened > 0:
            verdict, gain = "Open", opened
        elif opened > sells * (1 + CLOSE):
            verdict, gain = "Open", opened - sells
        elif opened < sells * (1 - CLOSE):
            verdict, gain = "Sell", sells - opened
        else:
            verdict, gain = "Either", abs(opened - sells)
        have = int(bank.get(iid, 0))
        out.append({"item": iid, "name": name, "kind": kind, "opened": opened, "sells_for": sells,
                    "verdict": verdict, "gain": gain, "cost_text": cost_text, "per_token": per_token,
                    "cost_is_gp": bool(iid in shop_cost and shop_cost[iid][2]),
                    "have": have, "stack_opened": have * opened, "stack_sold": have * sells})
    out.sort(key=lambda r: -r["opened"])
    return out
