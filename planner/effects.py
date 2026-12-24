"""
effects.py - "Find by effect": every source of every bonus in the game, in one
searchable list (the Effects view on the Database page).

Where the rows come from:
  1. gd.bonuses - the bonus rows the loader already reads for the bonus
     engine: toolbelt items, combat gear, shop upgrades, Astrology nodes and
     minor-node bonuses, Mastery Guild ranks, pets.
  2. Prayers, item set bonuses and food buffs - from the combat data
     (Prayer, EquipmentSetBonus, Food), which use the same modifier shape:
     {"Stat": {"StatsType", "Name"}, "Value", "Condition", "LocalContext"}.
  3. Combat gear stats (Ranged Strength Bonus, Attack Interval...) - the
     plain number stats on each piece of gear.

Every row is one effect from one source:
  {effect, stat, kind, value, value_text, skill, source_type, source_id,
   source_name, condition, have, link}
`effect` is the stat's readable name without "Percent"/"Flat" in front, so a
search for "XP Gained" finds both the % and the flat versions; value_text
says which (e.g. "+10%" or "+3").
"""
import re
from collections import Counter

from planner.combat import strip

# Readable names for the source types, also used as the filter chips
SOURCE_LABELS = {
    "toolbelt": "Toolbelt", "equipment": "Gear", "gear_stat": "Gear stats", "shop": "Shop upgrade",
    "astro_node": "Astrology node", "astro_minor": "Astrology (minor nodes)", "guild": "Mastery Guild",
    "pet": "Pet", "prayer": "Prayer", "set": "Set bonus", "food": "Food",
}


def _spaced(name):
    """'PreservationChance' -> 'Preservation Chance'."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name or "").strip()


def effect_name(stat):
    """The searchable effect: 'PercentXPGained' -> 'XP Gained'. Keeps the rest
    of the name, so 'FlatOnHitItemChance' -> 'On Hit Item Chance'."""
    base = re.sub(r"^(Percent|Flat)(?=[A-Z])", "", stat or "")
    return _spaced(base) or _spaced(stat)


def value_text(stat, value):
    """How the value reads: percents and chances as %, intervals in seconds,
    everything else as a plain number. Always with a + or - sign."""
    if value is None:
        return ""
    v = float(value)
    sign = "+" if v >= 0 else "-"
    a = abs(v)
    if "Interval" in stat and "Percent" not in stat:
        return f"{sign}{a / 1000:g}s"                       # game times are in milliseconds
    if stat.startswith("Percent") or ("Chance" in stat and a <= 1):
        pct = a * 100
        return f"{sign}{pct:.3g}%" if pct < 1 else f"{sign}{pct:g}%"
    return f"{sign}{a:,.10g}"


def condition_text(cond):
    """'{"Type": "MelvorBase:FightingSlayerTask", ...}' -> 'Fighting Slayer Task'.
    Adds the first useful detail (a slot, area, item...) when there is one."""
    if not cond:
        return ""
    t = _spaced(strip(cond.get("Type") or ""))
    data = cond.get("Data") or {}
    detail = next((strip(v) for k, v in data.items()
                   if k not in ("IsOr", "Component") and isinstance(v, str) and v), "")
    return f"{t}: {_spaced(detail)}" if detail else t


def _ctx_skill(local):
    """The skill a modifier applies to, from its LocalContext ('Combat' if it's
    for the player in a fight)."""
    comp = (local or {}).get("Component") or {}
    ent = strip(comp.get("Entity") or "")
    return ent or None


def _modifier_rows(mods, src_type, src_id, src_name, link, extra_cond=""):
    """Rows from a list of game modifiers (prayers, sets, food)."""
    out = []
    for m in mods or []:
        stat = (m.get("Stat") or {})
        name = stat.get("Name")
        if not name:
            continue
        cond = condition_text(m.get("Condition"))
        if extra_cond:
            cond = f"{extra_cond}; {cond}" if cond else extra_cond
        local = m.get("LocalContext") or {}
        style = strip(local.get("CombatStyle") or "") if isinstance(local.get("CombatStyle"), str) else ""
        if style:
            cond = f"{style} only; {cond}" if cond else f"{style} only"
        # Element-specific (e.g. a set that helps Air and Water spells separately)
        elem = strip(local.get("Element") or "") if isinstance(local.get("Element"), str) else ""
        if elem:
            cond = f"{elem} spells; {cond}" if cond else f"{elem} spells"
        out.append({"stat": name, "kind": strip(stat.get("StatsType") or ""), "value": m.get("Value"),
                    "skill": _ctx_skill(local), "source_type": src_type, "source_id": src_id,
                    "source_name": src_name, "condition": cond, "link": link})
    return out


def build_index(gd, cd, shop_names=None):
    """Every effect row, before 'have' is filled in (that needs a save, see mark_have)."""
    shop_names = shop_names or {}
    rank_names = {r["rank_id"]: r["name"] for ranks in gd.guild_ranks.values() for r in ranks}
    item_name = lambda i: (gd.items.get(i) or {}).get("name", i)
    rows = []

    # 1. Bonus rows the bonus engine uses
    for b in gd.bonuses:
        st_, sid = b["source_type"], b["source_id"]
        if st_ in ("toolbelt", "equipment"):
            name, link = item_name(sid), ("item", sid)
        elif st_ == "shop":
            name, link = shop_names.get(sid, _spaced(sid)), ("shop", sid)
        elif st_ == "astro_node":
            n = gd.nodes.get(sid) or {}
            name = f"{(gd.constellations.get(n.get('constellation_id')) or {}).get('name', n.get('constellation_id', ''))} " \
                   f"{n.get('display_name', sid)}".strip()
            link = ("astro", n.get("constellation_id"))
        elif st_ == "astro_minor":
            name = f"{(gd.constellations.get(sid) or {}).get('name', sid)}: per minor node"
            link = ("astro", sid)
        elif st_ == "guild":
            name = rank_names.get(gd.guild_bonus_rank.get(sid), _spaced(sid))
            link = ("guild", sid)
        elif st_ == "pet":
            name, link = sid, ("pet", sid)
        else:
            name, link = _spaced(sid), None
        # A few rows name a stat group instead of one stat (e.g. GlobalPercentXpGained: XP in every skill)
        stat = b["stat_name"] or (b["stat_group"] or "").removeprefix("Global")
        rows.append({"stat": stat, "kind": b["stats_type"], "value": b["value"],
                     "skill": b["ctx_skill"] or ("All skills" if b["stat_group"] else None), "source_type": st_, "source_id": sid, "source_name": name,
                     "condition": condition_text(b["condition_json"]), "link": link, "bonus_id": b["bonus_id"]})

    C = gd.combat
    # 2a. Prayers
    for pid, p in (C.get("Prayer") or {}).items():
        dn = p.get("DisplayName")
        name = (dn.get("Singular") if isinstance(dn, dict) else dn) or pid
        rows += _modifier_rows(((p.get("Bonuses") or {}).get("Component") or [])
                               + ((p.get("Bonuses") or {}).get("Global") or []),
                               "prayer", pid, name, ("prayer", pid))
    # 2b. Item set bonuses (each tier: "3 pieces")
    for sid, s in (C.get("EquipmentSetBonus") or {}).items():
        name = s.get("DisplayName") or sid
        for tier in s.get("Bonuses") or []:
            mods = tier.get("Modifiers") or {}
            rows += _modifier_rows((mods.get("Component") or []) + (mods.get("Global") or []), "set", sid,
                                   f"{name} set", ("item", strip((s.get("Items") or [""])[0])),
                                   extra_cond=f"wear {tier.get('ItemCount')} pieces")
    # 2c. Food buffs (while that food is equipped)
    for fid, f in (C.get("Food") or {}).items():
        mods = ((((f.get("Capabilities") or {}).get("MelvorBase:Food") or {}).get("Bonuses") or {})
                .get("Modifiers") or {})
        rows += _modifier_rows((mods.get("Component") or []) + (mods.get("Global") or []), "food", fid,
                               item_name(fid), ("item", fid), extra_cond="while it's your food")

    # 3. Combat gear's plain number stats
    for iid, raw in (cd.items if cd else {}).items():
        eq = ((raw.get("Capabilities") or {}).get("MelvorBase:Equipment") or {})
        for s in ((eq.get("Stats") or {}).get("Stats") or []):
            stat = strip(s.get("Stat") or "")
            if stat and s.get("Value"):
                rows.append({"stat": stat, "kind": "Gear stat", "value": s["Value"], "skill": "Combat",
                             "source_type": "gear_stat", "source_id": iid, "source_name": item_name(iid),
                             "condition": "", "link": ("item", iid)})

    for r in rows:
        r["effect"] = effect_name(r["stat"])
        r["value_text"] = value_text(r["stat"], r["value"])
        r["have"] = ""
    return rows


def mark_have(rows, active_ids, owned):
    """Fill in 'have': 'Active' for bonuses working for you right now (from
    the bonus engine), 'In bank' for items you own but haven't equipped.
    active_ids = bonus_ids from active_bonuses; owned = item ids in bank/toolbelt/gear."""
    for r in rows:
        if r.get("bonus_id") in active_ids:
            r["have"] = "Active"
        elif r["link"] and r["link"][0] == "item" and r["link"][1] in owned:
            r["have"] = "In bank"
        else:
            r["have"] = ""
    return rows


def effect_list(rows):
    """[(effect, how many sources)], most sources first, for the search box."""
    return Counter(r["effect"] for r in rows).most_common()


def find(rows, effect, skill=None, types=None, missing_only=False):
    """The rows for one effect, biggest first (by size of the value, so a -10%
    interval counts as big), optionally for one skill / source types / not yet had."""
    out = [r for r in rows if r["effect"] == effect
           and (not skill or r["skill"] == skill)
           and (not types or r["source_type"] in types)
           and (not missing_only or not r["have"])]
    return sorted(out, key=lambda r: -abs(float(r["value"] or 0)))
