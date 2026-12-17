"""
combat.py - Melvor Idle 2 combat maths, copied from the game's C# code.

Where each formula comes from:
  Components/Characters/CharacterStats.cs        accuracy, evasion, max/min hit,
                                                  attack interval, hitpoints, stat totals
  Components/Characters/TargetCharacterStats.cs  hit chance, resistance
  Components/Characters/CharacterComponent.cs    damage roll, crits, damage after
                                                  resistance / ward / armour
  Entities/Combat/StrengthBonusMaxHitFormula.cs  melee + ranged max hit
  Entities/Combat/DamageBonusMaxHitFormula.cs    magic max hit
  Entities/Combat/CombatActionComponent.cs       3 s respawn between enemies

THE CORE FORMULAS (all the same shape as the game)
  level part       = sum(level x ratio) from the combat style's level list
  accuracy         = floor((level part + 9) x (stance accuracy stat + 64))
  evasion          = floor((level part + 9) x (stance defence stat + 64))
  hit chance       = acc >= eva ? 1 - eva / (2 x acc) : acc / (2 x eva)
  melee/ranged max = floor(22 + lvl + (lvl + 17) x strength bonus / 64)
  magic max        = floor(spell max hit x (1 + magic dmg bonus) x (1 + (lvl + 1) / 200))
  then             max = floor((base x (1 + %max hit) + flat) x (1 + combat triangle))
  min hit          = clamp(floor(1 + flat + max x min-hit-%), 1, max)
  damage           = random min..max, x1.5 on a crit, x (1 - resistance), - armour
  resistance       = protection / (attacker power + protection), capped at 70%,
                     then the combat triangle on top
  darkness         = area darkness - your light; every point -5% accuracy AND evasion

WHAT ISN'T MODELLED (flagged on the website instead)
  - enemies' special attacks and passives (the normal attack is used)
  - combat effects (poison, stuns...), lifesteal, reflect
  - the last hit "wasting" damage is approximated
"""
import math
from dataclasses import dataclass, field

from planner.mechanics import strip

SPAWN_MS = 3000          # Entities/Combat/CombatActionComponent.cs BaseSpawnInterval
COMBAT_SKILLS = ("Attack", "Strength", "Defence", "Hitpoints", "Ranged", "Magic", "Prayer")
SLOTS = ("Weapon", "Ammo", "Offhand", "Helmet", "Torso", "Legs", "Gloves", "Boots",
         "Cape", "Amulet", "RingSlot1", "RingSlot2")
SLOT_TYPE = {"RingSlot1": "Ring", "RingSlot2": "Ring"}     # every other slot type = slot name


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------

def display(raw):
    """A record's display name: plain text, or the 'Singular' form."""
    n = (raw or {}).get("DisplayName")
    if isinstance(n, dict):
        return n.get("Singular") or next(iter(n.values()), "")
    return n or ""


def equipment_of(raw):
    return (raw.get("Capabilities") or {}).get("MelvorBase:Equipment") or {}


def weapon_of(raw):
    return (raw.get("Capabilities") or {}).get("MelvorBase:Weapon") or {}


def level_part(ratios, levels):
    """Components/CombatLevels/CombatLevelRatio.cs ComputeLevel"""
    return sum(levels.get(strip(r["Level"]), 1) * r["Ratio"] for r in ratios)


def _stats_block(block):
    """{'Stats': [...], 'PowerRatings': [...], 'ProtectionRatings': [...]} ->
    (stats dict, power, protection). Only the 'Normal' damage type exists."""
    block = block or {}
    stats = {strip(s["Stat"]): s["Value"] for s in block.get("Stats") or []}
    power = sum(p["Value"] for p in block.get("PowerRatings") or [])
    prot = sum(p["Value"] for p in block.get("ProtectionRatings") or [])
    return stats, power, prot


def _modifiers(bonus_block, source):
    """Game modifier templates -> simple dicts we can match by context.
    Keeps 'Component' bonuses (the ones that change your stats); skips
    conditional ones and combat effects."""
    out = []
    if isinstance(bonus_block, dict):
        templates = bonus_block.get("Component") or []
        templates = templates + (bonus_block.get("Global") or [])
    else:
        templates = bonus_block or []
    for b in templates:
        if "Stat" not in b or b.get("Condition"):
            continue
        ctx = {k: strip(v) for k, v in (b.get("LocalContext") or {}).items()
               if k != "Component" and isinstance(v, str)}
        out.append({"stat": b["Stat"]["Name"], "type": strip(b["Stat"].get("StatsType")),
                    "value": b["Value"], "ctx": ctx, "source": source})
    return out


@dataclass
class Situation:
    """What a modifier's context is matched against."""
    style: str = ""
    stance: str = ""
    element: str = "Neutral"
    damage_type: str = "Normal"
    ammo_type: str = ""


def total(mods, stat, sit, **target):
    """Sum every modifier of this stat whose context matches.
    `target` narrows CombatStat / CombatLevel bonuses (e.g. +10 Stab Defence)."""
    t = 0.0
    for m in mods:
        if m["stat"] != stat:
            continue
        ok = True
        for k, v in m["ctx"].items():
            if k == "CombatStyle" and v != sit.style:
                ok = False
            elif k == "AttackStance" and v != sit.stance:
                ok = False
            elif k == "Element" and v != sit.element:
                ok = False
            elif k == "DamageType" and v != sit.damage_type:
                ok = False
            elif k == "AmmoType" and v != sit.ammo_type:
                ok = False
            elif k in ("CombatStat", "CombatLevel"):
                if target.get(k) != v:
                    ok = False
            elif k not in ("CombatStyle", "AttackStance", "Element", "DamageType", "AmmoType",
                           "CombatStat", "CombatLevel"):
                ok = False                     # effects, runes, spells: not part of these maths
            if not ok:
                break
        if ok and (("CombatStat" in m["ctx"]) == ("CombatStat" in target)) \
                and (("CombatLevel" in m["ctx"]) == ("CombatLevel" in target)):
            t += m["value"]
    return t


# ---------------------------------------------------------------------
# Game data wrapper
# ---------------------------------------------------------------------

class CombatData:
    """The combat records from the database, indexed for quick lookups."""

    def __init__(self, gd):
        c = gd.combat
        self.gd = gd
        self.styles = c.get("CombatStyle", {})
        self.stances = c.get("AttackStance", {})
        self.weapon_types = c.get("WeaponType", {})
        self.enemies = c.get("Enemy", {})
        self.areas = c.get("CombatArea", {})
        self.prayers = c.get("Prayer", {})
        self.prayer_slots = c.get("PrayerSlot", {})
        self.spells = c.get("MagicSpell", {})
        self.items = c.get("Equipment", {})
        self.sets = c.get("EquipmentSetBonus", {})
        self.attacks = c.get("Attack", {})
        self.combat_stats = c.get("CombatStat", {})
        self.triangle = {(strip(t["PlayerStyle"]), strip(t["EnemyStyle"])): _modifiers(t["Bonuses"], t["Id"])
                         for t in c.get("CombatTriangleBonus", {}).values()}
        self.elemental = {(strip(e["PlayerElement"]), strip(e["EnemyElement"])): _modifiers(e["Bonuses"], e["Id"])
                          for e in c.get("ElementalBonus", {}).values()}
        # Which area(s) each enemy lives in
        self.enemy_areas = {}
        for a in self.areas.values():
            for e in a.get("Enemies") or []:
                self.enemy_areas.setdefault(strip(e), []).append(a["Id"])

    def weapon_style(self, item_id):
        """Melee / Ranged / Magic for a weapon (from its weapon type's stances)."""
        wt = self.weapon_types.get(strip(weapon_of(self.items[item_id]).get("Type")), {})
        st = [strip(s) for s in wt.get("Stances") or []]
        return strip(self.stances[st[0]]["CombatStyle"]) if st else None

    def weapon_stances(self, item_id):
        wt = self.weapon_types.get(strip(weapon_of(self.items[item_id]).get("Type")), {})
        return [strip(s) for s in wt.get("Stances") or []]

    def slot_type(self, item_id):
        return strip(equipment_of(self.items[item_id]).get("Type"))


# ---------------------------------------------------------------------
# A character's numbers (player or enemy)
# ---------------------------------------------------------------------

@dataclass
class Fighter:
    levels: dict                     # modified combat levels
    stats: dict                      # combat stat totals (after flat/% bonuses)
    power: float
    protection: float
    style: str
    stance: str
    element: str
    interval: float                  # ms per attack
    max_hp: float
    mods: list = field(default_factory=list)
    armour: float = 0.0
    ward: float = 0.0
    darkness: int = 0                # 0..20, -5% accuracy and evasion each
    crit_chance: float = 0.0
    crit_mult: float = 1.5


def build_player(cd, levels, loadout, stance, spell=None, prayers=(), extra_mods=(), darkness=0):
    """Your numbers for one loadout.
    levels   {skill: level}       loadout {slot: item id}
    stance   attack stance id     spell   spell id (magic) or None
    prayers  prayer ids           extra_mods  bonuses from Astrology, pets... (already in our format)
    darkness the area's darkness (your light from gear is taken off here)"""
    st = cd.stances[stance]
    style = strip(st["CombatStyle"])
    weapon = cd.items.get(loadout.get("Weapon"))
    wcap = weapon_of(weapon) if weapon else {}
    element = "Neutral"
    if style == "Magic" and spell:
        element = strip(cd.spells[spell]["Element"])
    elif wcap.get("Elements"):
        element = strip(wcap["Elements"][0])
    ammo = cd.items.get(loadout.get("Ammo"))
    sit = Situation(style=style, stance=stance, element=element,
                    ammo_type=strip(equipment_of(ammo).get("AmmoType")) if ammo else "")

    # Raw totals from every worn item (+ the spell for magic)
    stats, power, prot = {}, 0.0, 0.0
    mods = list(extra_mods)
    worn = [i for i in loadout.values() if i in cd.items]
    for item_id in worn:
        eq = equipment_of(cd.items[item_id])
        if eq.get("AmmoType") and item_id == loadout.get("Ammo") and wcap.get("RequiredAmmoType") \
                and strip(eq["AmmoType"]) != strip(wcap["RequiredAmmoType"]):
            continue                                 # wrong ammo for this weapon does nothing
        s, p, pr = _stats_block(eq.get("Stats"))
        for k, v in s.items():
            stats[k] = stats.get(k, 0) + v
        power += p
        prot += pr
        mods += _modifiers(eq.get("Bonuses"), item_id)
    if style == "Magic" and spell:
        s, p, pr = _stats_block(cd.spells[spell].get("Stats"))
        for k, v in s.items():
            stats[k] = stats.get(k, 0) + v
        power += p
    # Set bonuses: N pieces of a set worn
    for sb in cd.sets.values():
        n = sum(1 for i in sb["Items"] if strip(i) in worn)
        for tier in sb.get("Bonuses") or []:
            if n >= tier["ItemCount"]:
                mods += _modifiers(tier["Modifiers"], sb["Id"])
    for pid in prayers:
        mods += _modifiers(cd.prayers[pid]["Bonuses"], pid)
    mods += _modifiers(st.get("Bonuses"), stance)

    # Levels (stance bonuses like Block +3 Defence count here)
    lv = {k: levels.get(k, 1) + total(mods, "FlatCombatLevel", sit, CombatLevel=k) for k in COMBAT_SKILLS}
    # Stat totals: (base + flat) x (1 + %), rounded (CharacterStats.cs ComputeModifiedTotal)
    all_stats = set(stats) | {m["ctx"].get("CombatStat") for m in mods if m["ctx"].get("CombatStat")}
    final = {}
    for k in all_stats:
        v = (stats.get(k, 0) + total(mods, "FlatCombatStatValue", sit, CombatStat=k)) \
            * (1 + total(mods, "PercentCombatStatValue", sit, CombatStat=k))
        # Whole-number stats are rounded; percent ones (e.g. magic damage bonus) aren't
        final[k] = v if cd.combat_stats.get(k, {}).get("IsPercent") else round(v)
    power = max(1, int((power + total(mods, "FlatPowerRating", sit)) * (1 + total(mods, "PercentPowerRating", sit))))
    prot = max(1, int((prot + total(mods, "FlatProtectionRating", sit)) * (1 + total(mods, "PercentProtectionRating", sit))))
    interval = max(250.0, math.floor(final.get("AttackInterval", 4000) * (1 + total(mods, "PercentAttackInterval", sit))
                                     + total(mods, "FlatAttackInterval", sit)))
    hp_base = lv["Hitpoints"] * 10
    max_hp = max(1, math.floor(hp_base * (1 + total(mods, "PercentMaxHitpoints", sit)) + total(mods, "FlatMaxHitpoints", sit)))
    dark = max(0, min(20, int(darkness - total(mods, "FlatLight", sit))))
    return Fighter(levels=lv, stats=final, power=power, protection=prot, style=style, stance=stance,
                   element=element, interval=interval, max_hp=max_hp, mods=mods,
                   armour=max(0, final.get("Armour", 0)), darkness=dark,
                   crit_chance=min(1.0, max(0.0, total(mods, "FlatCriticalHitChance", sit))),
                   crit_mult=max(1.0, 1.5 + total(mods, "FlatCriticalHitMultiplier", sit))), sit


def build_enemy(cd, enemy_id):
    """An enemy's numbers. Enemies can use several stances (weighted)."""
    e = cd.enemies[enemy_id]
    levels = {strip(x["Key"]): x["Value"] for x in e.get("Levels") or []}
    stats, power, prot = _stats_block(e.get("Stats"))
    stances = [(strip(s["Stance"]), s["Weight"]) for s in e.get("Stances") or []] or [("Stab", 1)]
    st0 = stances[0][0]
    return Fighter(levels=levels, stats=stats, power=max(1, power), protection=max(1, prot),
                   style=strip(cd.stances[st0]["CombatStyle"]), stance=st0,
                   element=strip(e.get("Element")) or "Neutral",
                   interval=stats.get("AttackInterval", 3000), max_hp=levels.get("Hitpoints", 1) * 10,
                   armour=stats.get("Armour", 0), ward=stats.get("MaximumWard", 0)), stances


# ---------------------------------------------------------------------
# Attack maths
# ---------------------------------------------------------------------

def accuracy(cd, f, stance):
    st = cd.stances[stance]
    style = cd.styles[strip(st["CombatStyle"])]
    base = math.floor((level_part(style["AccuracyRatingLevels"], f.levels) + 9)
                      * (f.stats.get(strip(st["AccuracyStat"]), 0) + 64))
    sit = Situation(style=f.style, stance=f.stance, element=f.element)
    acc = math.floor(base * (1 + total(f.mods, "PercentAccuracyRating", sit))) * (1 - 0.05 * f.darkness)
    return max(1, int(acc))


def evasion(cd, f, attacker_stance):
    """Defender f's evasion against an attack made with `attacker_stance`."""
    st = cd.stances[attacker_stance]
    style = cd.styles[strip(st["CombatStyle"])]
    base = math.floor((level_part(style["EvasionLevels"], f.levels) + 9)
                      * (f.stats.get(strip(st["EvasionStat"]), 0) + 64))
    sit = Situation(style=f.style, stance=f.stance, element=f.element)
    ev = math.floor(base * (1 + total(f.mods, "PercentEvasionRating", sit)) + total(f.mods, "FlatEvasionRating", sit))
    return max(1, int(ev * (1 - 0.05 * f.darkness)))


def hit_chance(acc, eva, flat=0.0):
    """TargetCharacterStats.cs ComputeHitChance"""
    h = 1 - eva / 2 / acc if acc >= eva else acc / 2 / eva
    return max(0.0, min(1.0, h + flat))


def base_max_hit(cd, f):
    style = cd.styles[f.style]
    form = style["MaxHitFormula"]
    data = form["Data"]
    lvl = level_part(data["Levels"], f.levels)
    if strip(form["Type"]) == "StrengthBonus":
        bonus = f.stats.get(strip(data["StrengthBonusStat"]), 0)
        return math.floor(22 + lvl + (lvl + 17) * bonus / 64)
    # DamageBonus (magic)
    return math.floor(f.stats.get(strip(data["MaxHitStat"]), 0)
                      * (1 + f.stats.get(strip(data["DamageBonusStat"]), 0)) * (1 + (lvl + 1) / 200))


def max_hit(cd, f, target_style=None, target_element=None, player=True):
    """CharacterStats.cs ModifyMaxHit, with the combat triangle and elements
    (both only apply to the player)."""
    sit = Situation(style=f.style, stance=f.stance, element=f.element)
    pct = total(f.mods, "PercentMaxHit", sit)
    tri = 0.0
    if player and target_style:
        tri = sum(m["value"] for m in cd.triangle.get((f.style, target_style), []) if m["stat"] == "MaxHitCombatTriangle")
        if target_element:
            pct += sum(m["value"] for m in cd.elemental.get((f.element, target_element), []) if m["stat"] == "PercentMaxHit")
    return max(1, math.floor((base_max_hit(cd, f) * (1 + pct) + total(f.mods, "FlatMaxHit", sit)) * (1 + tri)))


def min_hit(f, mx):
    sit = Situation(style=f.style, stance=f.stance, element=f.element)
    return max(1, min(mx, math.floor(1 + total(f.mods, "FlatMinHit", sit) + mx * total(f.mods, "MinHitBasedOnMaxHit", sit))))


def resistance(cd, defender, attacker_power, triangle=0.0):
    """TargetCharacterStats.cs ComputeResistance (protection vs power)."""
    sit = Situation(style=defender.style, stance=defender.stance, element=defender.element)
    r = defender.protection / (attacker_power + defender.protection) + total(defender.mods, "FlatResistance", sit)
    r = max(0.0, min(0.7, r * (1 + total(defender.mods, "PercentResistance", sit))))
    return max(0.0, min(1.0, r * (1 + triangle)))


def avg_damage(mn, mx, mult, armour=0.0, crit_chance=0.0, crit_mult=1.5):
    """Average damage of one landed hit: roll min..max (whole numbers), maybe
    crit, x mult (resistance etc.), minus armour, at least 1."""
    n = mx - mn + 1
    step = max(1, n // 60)                       # sample big ranges (keeps the optimiser quick)
    tot = cnt = 0.0
    for r in range(mn, mx + 1, step):
        for roll, p in ((r, 1 - crit_chance), (int(r * crit_mult), crit_chance)):
            if p:
                tot += p * max(1, int(roll * mult - armour))
                cnt += p
    return tot / cnt if cnt else 1.0


# ---------------------------------------------------------------------
# One fight: you vs an enemy
# ---------------------------------------------------------------------

def fight(cd, player, enemy, enemy_stances, spawn_ms=SPAWN_MS, xp_mods=None):
    """Everything about farming one enemy with this setup.
    Returns kill time, kills/hr, XP/hr per skill, damage you take, etc."""
    # ---- You hitting it
    acc = accuracy(cd, player, player.stance)
    eva = evasion(cd, enemy, player.stance)
    psit = Situation(style=player.style, stance=player.stance, element=player.element)
    hit = hit_chance(acc, eva, total(player.mods, "FlatHitChance", psit))
    mx = max_hit(cd, player, enemy.style, enemy.element)
    mn = min_hit(player, mx)
    res = resistance(cd, enemy, player.power)
    mult = (1 + total(player.mods, "PercentDamageDealt", psit)) * (1 - res)
    # Armour: removed for the rest of the fight once a hit beats it
    breaks = enemy.armour and avg_damage(mn, mx, mult) >= enemy.armour
    per_hit = avg_damage(mn, mx, mult, 0 if breaks else enemy.armour, player.crit_chance, player.crit_mult)
    # Ward: soaks a share of each hit; each hit knocks 1 point off it
    hp = enemy.max_hp
    landed, dealt, k = 0.0, 0.0, 0
    while dealt < hp and k < 100_000:
        f = max(0.0, (enemy.ward - k) / enemy.ward) if enemy.ward else 0.0
        d = max(1.0, per_hit * (1 - f))
        if dealt + d >= hp:
            landed += max(0.5, (hp - dealt) / d) if k else 1.0
            break
        dealt += d
        landed += 1
        k += 1
    landed = max(1.0, landed)
    attacks = landed / hit if hit else float("inf")
    kill_ms = attacks * player.interval
    cycle_ms = kill_ms + spawn_ms
    kills_hr = 3_600_000 / cycle_ms if cycle_ms else 0

    # ---- It hitting you (normal attacks; specials flagged separately)
    tot_w = sum(w for _, w in enemy_stances) or 1
    taken_per_ms, worst_max, e_hit_avg = 0.0, 0, 0.0
    for est, w in enemy_stances:
        ef = Fighter(**{**enemy.__dict__, "stance": est, "style": strip(cd.stances[est]["CombatStyle"])})
        e_acc = accuracy(cd, ef, est)
        p_eva = evasion(cd, player, est)
        e_hit = hit_chance(e_acc, p_eva)
        e_max = max_hit(cd, ef, player=False)
        tri = sum(m["value"] for m in cd.triangle.get((player.style, ef.style), []) if m["stat"] == "ResistanceCombatTriangle")
        p_res = resistance(cd, player, enemy.power, tri)
        sit = Situation(style=player.style, stance=player.stance, element=player.element)
        dmg_mult = (1 - p_res) * (1 + total(player.mods, "PercentDamageTaken", sit))
        e_avg = avg_damage(1, e_max, dmg_mult, player.armour)
        taken_per_ms += (w / tot_w) * e_hit * e_avg / enemy.interval
        worst_max = max(worst_max, max(1, int(e_max * dmg_mult - player.armour)))
        e_hit_avg += (w / tot_w) * e_hit
    taken_hr = taken_per_ms * kill_ms * kills_hr          # only while it's alive

    # ---- XP: per point of damage, split by your stance
    xp_mods = xp_mods or {}
    xp = {}
    for g in cd.stances[player.stance].get("ExperienceGain") or []:
        skill = strip(g["Component"]["Entity"])
        xp[skill] = hp * g["ExperiencePerDamage"] * (1 + xp_mods.get(skill, 0)) * kills_hr

    return {"hit_chance": hit, "accuracy": acc, "enemy_evasion": eva, "max_hit": mx, "min_hit": mn,
            "resistance": res, "avg_hit": per_hit, "kill_s": kill_ms / 1000, "kills_hr": kills_hr,
            "xp_hr": xp, "combat_xp_hr": sum(v for k, v in xp.items() if k != "Hitpoints"),
            "taken_hr": taken_hr, "enemy_max_hit": worst_max, "enemy_hit_chance": e_hit_avg,
            "player_max_hp": player.max_hp, "attacks_hr": attacks * kills_hr}


def danger(result):
    """Safe / Needs food / Too risky, from the enemy's max hit and how much
    damage you take per hour (compared with your max HP).
      Safe        max hit under 30% of your HP and under 2x your HP per hour
      Needs food  max hit under 60% of your HP and under 30x your HP per hour
      Too risky   anything worse (it can nearly one-shot you, or you'd eat
                  a full bank of food every hour)"""
    hp = result["player_max_hp"]
    if result["enemy_max_hit"] < hp * 0.3 and result["taken_hr"] <= hp * 2:
        return "Safe"
    if result["enemy_max_hit"] < hp * 0.6 and result["taken_hr"] <= hp * 30:
        return "Needs food"
    return "Too risky"


def loot_per_kill(cd, gd, enemy_id):
    """Expected items and coins from one kill (fixed drops + weighted tables)."""
    drops = cd.enemies[enemy_id].get("Drops") or {}
    items = {}
    for d in drops.get("FixedItems") or []:
        i = strip(d["Item"])
        items[i] = items.get(i, 0) + (d["MinQuantity"] + d["MaxQuantity"]) / 2
    for table in drops.get("ItemTables") or []:
        tw = sum(e["Weight"] for e in table["Table"]) or 1
        for e in table["Table"]:
            i = strip(e["Item"])
            items[i] = items.get(i, 0) + table["Chance"] * e["Weight"] / tw * (e["MinQuantity"] + e["MaxQuantity"]) / 2
    coins = sum((c["MinQuantity"] + c["MaxQuantity"]) / 2 for c in drops.get("FixedCurrencies") or []
                if strip(c["Currency"]) == "GoldPieces")
    value = coins + sum(q * (gd.items.get(i) or {}).get("sell_gp", 0) for i, q in items.items())
    return items, coins, value


# =====================================================================
# Using your save: what you own, what you can reach, your bonuses
# =====================================================================

def player_levels(profile):
    return {k: profile["skills"].get(k, {}).get("level", 1) for k in COMBAT_SKILLS} if profile else \
        {k: (10 if k == "Hitpoints" else 1) for k in COMBAT_SKILLS}


def profile_mods(gd, profile, rank_overrides=None):
    """Your combat bonuses that aren't from gear (Astrology, pets, shop,
    guild ranks...), in this module's format, plus XP bonuses per skill."""
    from planner import bonus_engine as be
    if not profile:
        return [], {}
    mods, xp = [], {}
    for b, mult, label in be.active_bonuses(gd, profile, rank_overrides):
        if b["source_type"] == "equipment" or b["condition_json"]:
            continue                                   # gear is handled by the loadout itself
        if b["stats_type"] in ("Character", "Target"):
            ctx = {k: v for k, v in (b["ctx_json"] or {}).items() if isinstance(v, str)}
            mods.append({"stat": b["stat_name"], "type": b["stats_type"], "value": b["value"] * mult,
                         "ctx": ctx, "source": label})
    for skill in COMBAT_SKILLS:
        fake = {"skill_id": skill, "raw": {}, "game_id": "", "action_id": ""}
        m, _, _ = be.mods_for_action(fake, be.active_bonuses(gd, profile, rank_overrides))
        xp[skill] = m["PercentXPGained"]
    return mods, xp


def owned_items(cd, profile):
    """{item id: how many} you could wear: bank + what's equipped now."""
    have = {}
    if not profile:
        return have
    for i, q in profile.get("bank", {}).items():
        if i in cd.items:
            have[i] = have.get(i, 0) + q
    for v in profile.get("equipment", {}).values():
        if v.get("item") in cd.items:
            have[v["item"]] = have.get(v["item"], 0) + max(1, v.get("qty", 1))
    return have


def can_wear(cd, item_id, profile):
    from planner.bonus_engine import condition_met
    if not profile:
        return True
    for q in equipment_of(cd.items[item_id]).get("Requirements") or []:
        if condition_met(strip(q["Type"]), q.get("Data") or {}, profile) is False:
            return False
    return True


def open_slots(cd, profile):
    """Equipment slots you've unlocked (the 2nd ring slot needs Crafting 150)."""
    from planner.bonus_engine import condition_met
    slots = cd.gd.combat.get("EquipmentSlot", {})
    out = []
    for s in SLOTS:
        reqs = (slots.get(s) or {}).get("UnlockRequirements") or []
        if not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile) is not False for q in reqs):
            out.append(s)
    return out


def area_open(cd, area_id, profile, gd):
    """Can you fight in this area now? (unlock + quest display requirements)"""
    from planner.bonus_engine import condition_met
    if not profile:
        return True
    a = cd.areas[area_id]
    for q in a.get("UnlockRequirements") or []:
        if condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is False:
            return False
    for q in a.get("DisplayRequirements") or []:
        t = strip(q["Type"])
        if t in ("QuestStepActive", "QuestTaskGoalActive"):
            if profile["quests"].get(strip(q["Data"]["Quest"]), "Unstarted") != "InProgress":
                return False
        elif condition_met(t, q.get("Data") or {}, profile, gd) is False:
            return False
    return True


def spells_for(cd, weapon_id, profile):
    """Spells you can cast with this weapon: Magic level met, and a staff or
    wand only allows its own element."""
    from planner.bonus_engine import condition_met
    elements = {strip(e) for e in weapon_of(cd.items[weapon_id]).get("Elements") or []}
    out = []
    for sid, sp in cd.spells.items():
        if elements and "Neutral" not in elements and strip(sp["Element"]) not in elements:
            continue
        if profile and any(condition_met(strip(q["Type"]), q.get("Data") or {}, profile) is False
                           for q in sp.get("UnlockRequirements") or []):
            continue
        out.append(sid)
    max_hit = lambda s: _stats_block(cd.spells[s].get("Stats"))[0].get("SpellMaxHit", 0)  # noqa: E731
    return sorted(out, key=max_hit, reverse=True)


def prayer_options(cd, profile):
    """Prayers you've unlocked, and how many of each slot type you have."""
    from planner.bonus_engine import condition_met
    ok = []
    for pid, p in cd.prayers.items():
        if not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile) is not False
                              for q in p.get("UnlockRequirements") or []):
            ok.append(pid)
    slots = {}
    for s in cd.prayer_slots.values():
        if not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile) is not False
                              for q in s.get("UnlockRequirements") or []):
            t = strip(s["FitsType"])
            slots[t] = slots.get(t, 0) + 1
    return ok, slots


# =====================================================================
# Ranking enemies, gear and prayers
# =====================================================================

def evaluate(cd, levels, loadout, stance, spell, prayers, extra_mods, xp_mods, enemy_ids, gd=None):
    """Average combat XP/hr over these enemies (and the per-enemy results)."""
    out = []
    for eid in enemy_ids:
        dark = max((cd.areas[a].get("Darkness") or 0) for a in cd.enemy_areas.get(eid, [])) \
            if cd.enemy_areas.get(eid) else 0
        pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods, dark)
        en, est = build_enemy(cd, eid)
        out.append(fight(cd, pl, en, est, xp_mods=xp_mods))
    score = sum(r["combat_xp_hr"] for r in out) / len(out) if out else 0
    taken = sum(r["taken_hr"] for r in out) / len(out) if out else 0
    return score, taken, out


def optimise(cd, profile, style, enemy_ids, goal="xp", prayers=(), extra_mods=(), xp_mods=None,
             passes=2, progress=None):
    """Best gear you own for `style` against `enemy_ids`.
    goal 'xp'   = most combat XP per hour (fastest kills)
    goal 'tank' = least damage taken per hour (XP breaks ties)
    Method: for every weapon you own of that style (with the right ammo or
    best spells), fill the other slots one at a time with whatever scores
    best, then repeat the whole pass so slots can react to each other."""
    levels = player_levels(profile)
    have = owned_items(cd, profile)
    wearable = [i for i in have if can_wear(cd, i, profile)]
    by_type = {}
    for i in wearable:
        by_type.setdefault(cd.slot_type(i), []).append(i)
    weapons = [i for i in by_type.get("Weapon", []) if cd.weapon_style(i) == style]
    usable_slots = open_slots(cd, profile)

    def score(lo, stance, spell):
        s, taken, _ = evaluate(cd, levels, lo, stance, spell, prayers, extra_mods, xp_mods, enemy_ids)
        return (s, -taken) if goal == "xp" else (-taken, s)

    best = None
    for wi, weapon in enumerate(weapons):
        if progress:
            progress(wi / max(1, len(weapons)), display(cd.items[weapon]))
        wcap, weq = weapon_of(cd.items[weapon]), equipment_of(cd.items[weapon])
        blocked = {strip(x) for x in weq.get("OccupiesSlots") or []}
        ammo_opts = [None]
        if wcap.get("RequiredAmmoType"):
            need = strip(wcap["RequiredAmmoType"])
            ammo_opts = [a for a in by_type.get("Ammo", []) if strip(equipment_of(cd.items[a]).get("AmmoType")) == need]
            if not ammo_opts:
                continue                                   # no ammo for it in the bank
            ammo_opts.sort(key=lambda a: _stats_block(equipment_of(cd.items[a]).get("Stats"))[0].get("RangedStrengthBonus", 0),
                           reverse=True)
            ammo_opts = ammo_opts[:2]
        spell_opts = spells_for(cd, weapon, profile)[:2] if style == "Magic" else [None]
        if style == "Magic" and not spell_opts:
            continue
        stances = cd.weapon_stances(weapon)
        for ammo in ammo_opts:
            for spell in spell_opts:
                lo = {"Weapon": weapon}
                if ammo:
                    lo["Ammo"] = ammo
                # stance: whichever scores best with just the weapon
                stance = max(stances, key=lambda st: score(lo, st, spell))
                for _ in range(passes):
                    for slot in usable_slots:
                        if slot in ("Weapon",) or slot in blocked or (slot == "Ammo" and ammo):
                            continue
                        stype = SLOT_TYPE.get(slot, slot)
                        cands = [None] + [c for c in by_type.get(stype, [])
                                          if not (stype == "Ring" and c in lo.values() and have.get(c, 0) < 2
                                                  and lo.get(slot) != c)]
                        if stype == "Ammo":                # ammo that does nothing for this weapon
                            cands = [None]
                        best_c, best_s = lo.get(slot), None
                        for c in cands:
                            trial = dict(lo)
                            if c is None:
                                trial.pop(slot, None)
                            else:
                                trial[slot] = c
                            sc = score(trial, stance, spell)
                            if best_s is None or sc > best_s:
                                best_c, best_s = c, sc
                        if best_c is None:
                            lo.pop(slot, None)
                        else:
                            lo[slot] = best_c
                # final: best stance for the finished gear
                stance = max(stances, key=lambda st: score(lo, st, spell))
                sc = score(lo, stance, spell)
                if best is None or sc > best["score"]:
                    best = {"loadout": dict(lo), "stance": stance, "spell": spell, "score": sc}
    return best


def rank_prayers(cd, profile, loadout, stance, spell, enemy_ids, extra_mods=(), xp_mods=None, prayers_on=()):
    """Every prayer you've unlocked: XP/hr and damage-taken change it gives on
    its own (with this gear, against these enemies), and its prayer point
    cost per hour (cost x your attacks per hour). Plus the best combination
    that fits your slots."""
    levels = player_levels(profile)
    ok, slots = prayer_options(cd, profile)
    base_s, base_t, base = evaluate(cd, levels, loadout, stance, spell, (), extra_mods, xp_mods, enemy_ids)
    attacks_hr = sum(r["attacks_hr"] for r in base) / len(base) if base else 0
    rows = []
    for pid in ok:
        s, t, _ = evaluate(cd, levels, loadout, stance, spell, (pid,), extra_mods, xp_mods, enemy_ids)
        cost = (cd.prayers[pid].get("Cost") or {}).get("Quantity", 0) * attacks_hr
        rows.append({"prayer": pid, "name": display(cd.prayers[pid]),
                     "slot": strip(cd.prayers[pid]["FitsInSlot"]), "xp_gain": s - base_s,
                     "taken_cut": base_t - t, "points_hr": cost,
                     "xp_per_point": (s - base_s) / cost if cost else 0})
    rows.sort(key=lambda r: -r["xp_gain"])
    # Best combination: try every pair (or single) that fits the slots
    normal = [r["prayer"] for r in rows if r["slot"] == "CombatPrayer"][:8]
    unique = [r["prayer"] for r in rows if r["slot"] == "UniqueCombatPrayer"][:4]
    n_norm = slots.get("CombatPrayer", 1)
    combos = [()]
    from itertools import combinations
    for k in range(1, n_norm + 1):
        combos += list(combinations(normal, k))
    if slots.get("UniqueCombatPrayer"):
        combos += [c + (u,) for c in list(combos) for u in unique]
    best = (base_s, ())
    for c in combos:
        if not c:
            continue
        s, _, _ = evaluate(cd, levels, loadout, stance, spell, c, extra_mods, xp_mods, enemy_ids)
        if s > best[0]:
            best = (s, c)
    return rows, {"prayers": best[1], "xp_hr": best[0], "base_xp_hr": base_s, "slots": slots}


def enemy_table(cd, gd, profile, loadout, stance, spell=None, prayers=(), extra_mods=(), xp_mods=None,
                only_open=True):
    """Every enemy in a combat area (dungeons come later), fought with this
    setup: kill speed, XP/hr, GP/hr from loot, and how dangerous it is."""
    from planner.bonus_engine import condition_met
    levels = player_levels(profile)
    rows = []
    for eid, e in cd.enemies.items():
        areas = cd.enemy_areas.get(eid)
        if not areas:
            continue                                  # dungeon / quest-only enemies
        open_areas = [a for a in areas if area_open(cd, a, profile, gd)]
        reqs_ok = not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is not False
                                     for q in e.get("Requirements") or [])
        unlocked = bool(open_areas) and reqs_ok
        if only_open and not unlocked:
            continue
        area = (open_areas or areas)[0]
        dark = cd.areas[area].get("Darkness") or 0
        pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods, dark)
        en, est = build_enemy(cd, eid)
        r = fight(cd, pl, en, est, xp_mods=xp_mods)
        items, coins, value = loot_per_kill(cd, gd, eid)
        specials = [strip(a["Attack"]) for a in e.get("Attacks") or []]
        rows.append({**r, "enemy": eid, "name": display(e), "area": display(cd.areas[area]),
                     "hp": en.max_hp, "unlocked": unlocked, "danger": danger(r),
                     "gp_hr": value * r["kills_hr"], "loot": items, "coins_per_kill": coins,
                     "specials": [display(cd.attacks.get(a)) or a for a in specials],
                     "has_passives": bool(e.get("Passives")), "darkness": dark,
                     "enemy_style": en.style})
    return rows
