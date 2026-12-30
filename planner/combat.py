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

def avg_qty(e):
    """Average quantity of a drop entry: (min + max) / 2, or a fixed 'Quantity'."""
    if "MinQuantity" in e:
        return (e["MinQuantity"] + e.get("MaxQuantity", e["MinQuantity"])) / 2
    return e.get("Quantity", 1)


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
    Keeps 'Component' bonuses (the ones that change your stats). Bonuses
    with a Condition ("while on a Slayer task", "in a Slayer area"...) are
    kept with the condition attached; build_player decides if they count."""
    out = []
    if isinstance(bonus_block, dict):
        templates = bonus_block.get("Component") or []
        templates = templates + (bonus_block.get("Global") or [])
    else:
        templates = bonus_block or []
    for b in templates:
        if "Stat" not in b:
            continue
        ctx = {k: strip(v) for k, v in (b.get("LocalContext") or {}).items()
               if k != "Component" and isinstance(v, str)}
        out.append({"stat": b["Stat"]["Name"], "type": strip(b["Stat"].get("StatsType")),
                    "value": b["Value"], "ctx": ctx, "source": source, "cond": b.get("Condition")})
    return out


# The situational conditions combat bonuses can have (Conditions/*.cs in the
# game code). Anything else is treated as "not met", so it never inflates rates.
COND_TYPES = {"FightingSlayerTask", "CombatInArea", "PrayerActive", "CharacterUsingCombatStyle",
              "CharacterUsingStance", "EquipmentSlotEquipped", "UsingSpell"}


def cond_met(cond, here):
    """Does a bonus's condition hold in this fight?
    here = {"style", "stance", "spell", "prayers", "slots", "on_task", "area", "area_category"}"""
    if not cond:
        return True
    t, d = strip(cond.get("Type") or ""), cond.get("Data") or {}
    if t == "FightingSlayerTask":
        return bool(here.get("on_task"))
    if t == "CombatInArea":
        if d.get("Area"):
            return strip(d["Area"]) == here.get("area")
        return strip(d.get("Category") or "") == here.get("area_category")
    if t == "PrayerActive":                 # no Prayer named = any prayer active
        return bool(here.get("prayers")) if not d.get("Prayer") else strip(d["Prayer"]) in here.get("prayers", ())
    if t == "CharacterUsingCombatStyle":
        return strip(d.get("Style") or "") == here.get("style")
    if t == "CharacterUsingStance":
        return strip(d.get("Stance") or "") == here.get("stance")
    if t == "EquipmentSlotEquipped":
        return strip(d.get("Slot") or "") in here.get("slots", ())
    if t == "UsingSpell":
        return strip(d.get("Spell") or "") == here.get("spell")
    return False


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
    enemy_id: str = ""               # enemies only: to look up their special attacks
    crit_chance: float = 0.0
    crit_mult: float = 1.5


def build_player(cd, levels, loadout, stance, spell=None, prayers=(), extra_mods=(), darkness=0, where=None):
    """Your numbers for one loadout.
    levels   {skill: level}       loadout {slot: item id}
    stance   attack stance id     spell   spell id (magic) or None
    prayers  prayer ids           extra_mods  bonuses from Astrology, pets... (already in our format)
    darkness the area's darkness (your light from gear is taken off here)
    where    {"on_task": bool, "area": id, "area_category": id} for the
             situational bonuses (Slayer gear only counts on task, etc.)"""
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
    # Situational bonuses: keep only the ones whose condition holds here
    here = {"style": style, "stance": stance, "spell": spell, "prayers": tuple(prayers),
            "slots": tuple(k for k, v in loadout.items() if v in cd.items), **(where or {})}
    mods = [m for m in mods if cond_met(m.get("cond"), here)]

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
                   armour=stats.get("Armour", 0), ward=stats.get("MaximumWard", 0), enemy_id=enemy_id), stances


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
# What an enemy does to you each turn (normal + special attacks)
# ---------------------------------------------------------------------

def _hit_damage(formula, avg_normal, max_normal, max_hp):
    """One damage entry of an attack hit -> (average, biggest) before your
    resistance. Entities/Combat/*DamageFormula.cs:
      NormalDamage x%     a normal damage roll times x
      MaxHit x%           x of the attacker's max hit, every time
      CurrentHitpoints x% x of your current HP (counted at half your max HP on average)"""
    t, pct = strip(formula["Type"]), (formula.get("Data") or {}).get("Percent", 1.0)
    if t == "MaxHit":
        return max_normal * pct, max_normal * pct
    if t == "CurrentHitpoints":
        return max_hp * 0.5 * pct, max_hp * pct
    return avg_normal * pct, max_normal * pct


def armour_kept(armour, e_max, mult, hits_per_fight):
    """How much of your armour counts on average over one fight, and whether
    a hit can ever break it. CharacterComponent.cs: armour comes off each hit
    until one hit, AFTER armour, still does at least your armour (so a hit of
    2x your armour before armour). Then it's broken until the next enemy
    spawns (PlayerComponent.OnStartFighting resets it).
      p = chance one landed hit breaks it (rolls are 1..max hit, even odds)
      hits with armour, on average = (1 - (1-p)^N) / p   (N = hits that land per fight)
    Returns (armour to use for an average hit, armour for the biggest hit)."""
    if armour <= 0:
        return 0.0, 0.0
    need = math.ceil(2 * armour / mult) if mult > 0 else float("inf")   # roll that breaks it
    p = max(0.0, (e_max - need + 1) / e_max) if e_max else 0.0
    if p <= 0:
        return armour, armour                       # nothing it does can break it
    n = max(1.0, hits_per_fight)
    kept = (1 - (1 - p) ** n) / p
    return armour * min(1.0, kept / n), 0.0         # its biggest hit lands on broken armour


def enemy_attacks(cd, player, enemy, enemy_stances, turns_per_fight=None):
    """Expected damage you take per enemy turn, the biggest single turn
    (all of one attack's hits landing at max), damage over time, and turns
    you lose to stuns. Each special attack has its own chance to be used;
    the normal attack is used the rest of the time.
    turns_per_fight = its turns before it dies, for working out when your
    armour breaks (None = armour counts on every hit)."""
    raw = cd.enemies.get(enemy.enemy_id, {})
    specials = [(cd.attacks.get(strip(a["Attack"])), a["Chance"]) for a in raw.get("Attacks") or []]
    specials = [(a, c) for a, c in specials if a]
    normal_share = max(0.0, 1 - sum(c for _, c in specials))
    tot_w = sum(w for _, w in enemy_stances) or 1
    out = {"per_turn": 0.0, "burst": 0, "hit_chance": 0.0, "dot_per_turn": 0.0,
           "stun_ms_per_turn": 0.0, "self_stun_turns": 0.0, "effects": [], "unmodelled": set()}
    sit = Situation(style=player.style, stance=player.stance, element=player.element)
    for est, w in enemy_stances:
        share_st = w / tot_w
        ef = Fighter(**{**enemy.__dict__, "stance": est, "style": strip(cd.stances[est]["CombatStyle"])})
        e_hit = hit_chance(accuracy(cd, ef, est), evasion(cd, player, est))
        e_max = max_hit(cd, ef, player=False)
        tri = sum(m["value"] for m in cd.triangle.get((player.style, ef.style), []) if m["stat"] == "ResistanceCombatTriangle")
        mult = (1 - resistance(cd, player, enemy.power, tri)) * (1 + total(player.mods, "PercentDamageTaken", sit))
        avg_norm = (1 + e_max) / 2
        out["hit_chance"] += share_st * e_hit
        # your armour, until a big enough hit breaks it
        if turns_per_fight is None:
            arm, arm_max = player.armour, player.armour
        else:
            arm, arm_max = armour_kept(player.armour, e_max, mult, turns_per_fight * e_hit)
        # normal attack: one avoidable hit
        normal_avg = e_hit * avg_damage(1, e_max, mult, arm)
        out["per_turn"] += share_st * normal_share * normal_avg
        out["burst"] = max(out["burst"], max(1, int(e_max * mult - arm_max)))
        for atk, chance in specials:
            avoidable = atk.get("IsAvoidable", True)
            land = e_hit if avoidable else 1.0
            turn_avg, turn_max = 0.0, 0.0
            landed_hits = 0.0
            for h in atk.get("Hits") or []:
                n = h.get("Count", 1)
                a_sum = m_sum = 0.0
                for d in h.get("Damage") or []:
                    if d.get("Character") != "Attacker" and strip(d["Formula"]["Type"]) != "CurrentHitpoints":
                        continue
                    a, mx_ = _hit_damage(d["Formula"], avg_norm, e_max, player.max_hp)
                    a_sum += a
                    m_sum += mx_
                if a_sum or m_sum:
                    turn_avg += n * land * max(1.0, a_sum * mult - arm)
                    turn_max += n * max(1.0, m_sum * mult - arm_max)
                landed_hits += n * land
            out["per_turn"] += share_st * chance * turn_avg
            out["burst"] = max(out["burst"], int(turn_max))
            # Effects. Two lists (Attack data): PreHitEffects apply whenever the attack is
            # used, OnHitEffects only for hits that land. AppliesTo "Target" = on you,
            # "Self" = on the enemy itself.
            used = share_st * chance                      # chance per enemy turn this attack is used
            for lst in ("PreHitEffects", "OnHitEffects"):
                for eff in atk.get(lst) or []:
                    etype = strip(eff["Effect"]["Type"])
                    edata = eff["Effect"].get("Data") or {}
                    on = "you" if eff.get("AppliesTo", "Target") == "Target" else "it"
                    p_eff = eff.get("Chance", 1.0) * used * (1.0 if lst == "PreHitEffects" else landed_hits)
                    if on == "you" and etype == "DamageOverTime":
                        rec = cd.gd.combat.get("DamageOverTimeEffect", {}).get(strip(edata.get("Effect")), {})
                        per = rec.get("DamagePerProc") or {}
                        a, _ = _hit_damage(per.get("Formula") or {"Type": "MaxHit", "Data": {"Percent": 0}},
                                           avg_norm, e_max, player.max_hp)
                        dot = a * rec.get("ProcCount", 0)
                        out["per_turn"] += p_eff * dot
                        out["dot_per_turn"] += p_eff * dot
                    elif etype == "Stun":
                        rec = cd.gd.combat.get("StunEffect", {}).get(strip(edata.get("Effect")), {})
                        turns = rec.get("DefaultTurns", 1)
                        if on == "you":
                            out["stun_ms_per_turn"] += p_eff * turns * player.interval
                        else:                             # it stuns itself (after a big attack)
                            out["self_stun_turns"] += p_eff * turns
                    elif etype in ("TurnCounting", "Stacking", "EndOfTurnDamage"):
                        # worked out per fight in effect_adjustments()
                        out["effects"].append({"type": etype, "id": strip(edata.get("Effect")), "on": on,
                                               "q": p_eff, "pre": lst == "PreHitEffects",
                                               "config": edata.get("Configuration") or {},
                                               "avg_norm": avg_norm, "e_max": e_max})
                    else:
                        out["unmodelled"].add(etype)
    out["unmodelled"] = sorted(out["unmodelled"])
    return out


# ---------------------------------------------------------------------
# One fight: you vs an enemy
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# Effects that last a few turns, build up, or hurt at the end of a turn
# ---------------------------------------------------------------------
# How the game runs them (Components/CombatEffects/*.cs):
#   TurnCounting  lasts N of the affected character's own turns. Applying it
#                 again while it's running does nothing (no refresh, no stack).
#                 Put on during its own turn (an enemy buffing itself), that
#                 turn doesn't count.
#   Stacking      each application adds stacks, up to a cap. Stacks never
#                 wear off during a fight.
#   EndOfTurnDamage  once on you, hurts you at the end of each of your turns
#                 for the rest of the fight.
#   Everything is cleared when the next enemy spawns.
# The planner can't play out every fight, so it uses averages over one fight:
#   uptime = share of the fight a turn-counting effect is on, from how often
#            it's applied (q per enemy turn) and how long it lasts,
#   stacks = average stack count over a fight as long as your kill time.

HUGE_EVASION = 10_000          # "can't be hit" buffs (Vanished: +69,420 evasion)


def _uptime(lasts_ms, wait_ms, fight_ms):
    """Share of a fight an effect is on. On average it's on for lasts_ms, then
    off for wait_ms until it's put on again (no refresh while it's on). In a
    short fight it may only come on late, hence the fight_ms part."""
    if lasts_ms <= 0 or wait_ms == float("inf"):
        return 0.0
    u = lasts_ms / (lasts_ms + wait_ms)
    return u * fight_ms / (fight_ms + wait_ms) if fight_ms else u


def _avg_stacks(stacks_per_ms, cap, fight_ms):
    """Average stacks over a fight when they build up at a steady rate and never drop."""
    if stacks_per_ms <= 0 or fight_ms <= 0:
        return 0.0
    full = stacks_per_ms * fight_ms
    if full <= cap:
        return full / 2
    return cap - cap * cap / (2 * stacks_per_ms * fight_ms)


def effect_adjustments(cd, player, enemy, effects, kill_ms):
    """Turn the enemy's effects into changes for one average fight.
    Returns (player', enemy', adj, counted, unmodelled):
      player'/enemy'  copies with the changes in (bonus lists, attack speed,
                      protection, power)
      adj  {"dmg_factor": your damage x this (lost max hit),
            "hit_factor": your hit chance x this ("can't be hit" turns),
            "taken_per_fight": extra damage you take each fight (end-of-turn damage),
            "reflect": share of your damage sent back at you}
      counted  [{"name", "on", "kind", "amount"}] for the Combat page
      unmodelled  effect parts that still aren't worked out"""
    C = cd.gd.combat
    merged = {}
    for e in effects:                                    # the same effect from several attacks
        k = (e["type"], e["id"], e["on"])
        m = merged.setdefault(k, {**e, "q": 0.0})
        m["q"] += e["q"]
    p_mods, e_mods = list(player.mods), list(enemy.mods)
    p_int, e_int = player.interval, enemy.interval
    p_prot, e_prot, e_pow = player.protection, enemy.protection, enemy.power
    p_int_pct = e_int_pct = p_prot_pct = e_prot_pct = 0.0
    adj = {"dmg_factor": 1.0, "hit_factor": 1.0, "taken_per_fight": 0.0, "reflect": 0.0,
           "lifesteal": 0.0, "stun_factor": 1.0}
    e_arm, e_ward = enemy.armour, enemy.ward
    counted, unmodelled = [], set()

    def apply(on, stat, value, src, cstat=None):
        """One stat change, already scaled by uptime or average stacks.
        cstat = which combat stat a FlatCombatStatValue change is for."""
        nonlocal p_int_pct, e_int_pct, p_prot_pct, e_prot_pct, p_prot, e_prot, e_pow, e_arm, e_ward
        mods = p_mods if on == "you" else e_mods
        rec = lambda name, v: mods.append({"stat": name, "type": "Character", "value": v, "ctx": {},
                                           "source": src, "cond": None})
        if stat == "PercentAttackInterval":
            if on == "you":
                p_int_pct += value
            else:
                e_int_pct += value
        elif stat in ("PercentAccuracyRating", "PercentEvasionRating", "FlatEvasionRating", "PercentResistance"):
            rec(stat, value)
        elif stat == "MinHitBasedOnMaxHit" and on == "you":   # enemy hits are rolled from 1 here
            rec(stat, value)
        elif stat == "PercentMaxHit":
            if on == "you":
                # a turn with max hit cut by v does (1 + v) of the damage (never below 0)
                adj["dmg_factor"] *= 1 + value
            else:
                rec(stat, value)
        elif stat == "FlatProtectionRating":
            if on == "you":
                p_prot += value
            else:
                e_prot += value
        elif stat == "PercentProtectionRating":
            if on == "you":
                p_prot_pct += value
            else:
                e_prot_pct += value
        elif stat == "FlatPowerRating" and on == "it":
            e_pow += value
        elif stat == "PercentCombatStatValue" and on == "you":
            p_prot_pct += value                          # mostly hits your protection
        elif stat == "PercentAttackReflect" and on == "it":
            adj["reflect"] += value
        elif stat == "FlatCombatStatValue" and on == "it" and cstat == "Armour":
            e_arm += value
        elif stat == "FlatCombatStatValue" and on == "it" and cstat == "MaximumWard":
            e_ward += value
        elif stat == "FlatCombatStatValue" and on == "it" and cstat == "Lifesteal":
            adj["lifesteal"] += value                    # heals a share of the damage it does to you
        else:
            return False
        return True

    for (etype, eid, on), e in merged.items():
        q = min(0.95, e["q"])
        if q <= 0:
            continue
        if etype == "TurnCounting":
            rec = C.get("TurnCountingEffect", {}).get(eid) or {}
            turns = (e["config"] or {}).get("Turns") or rec.get("DefaultTurns", 1)
            if on == "you":                              # counts down on your turns
                lasts = turns * p_int
            else:                                        # its own turns; put on before the hit = one more
                lasts = (turns + (1 if e["pre"] else 0)) * e_int
            wait = e_int / q
            u = _uptime(lasts, wait, kill_ms)
            name = rec.get("DisplayName") or eid
            done = True
            for mm in rec.get("Modifiers") or []:
                stype, stat, v = strip(mm["Stat"]["StatsType"]), mm["Stat"]["Name"], mm["Value"]
                ctx = mm.get("LocalContext") or {}
                if (stype == "CombatEffect" and stat == "AvoidanceChance" and on == "you"
                        and strip(ctx.get("Effect")) == "Stun" and v >= 1):
                    adj["stun_factor"] *= 1 - u          # can't be stunned while it's on
                    continue
                if stype == "CombatEffect":              # e.g. "more bleed damage"
                    unmodelled.add(f"{name} ({stat})")
                    done = False
                    continue
                if stat == "FlatEvasionRating" and v >= HUGE_EVASION and on == "it":
                    adj["hit_factor"] *= 1 - u           # you can't hit it while it's on
                    continue
                if stat == "PercentMaxHit" and on == "you":
                    v = max(-1.0, v)
                    adj["dmg_factor"] *= 1 + u * v
                    continue
                if not apply(on, stat, u * v, name, strip(ctx.get("CombatStat"))):
                    unmodelled.add(f"{name} ({stat})")
                    done = False
            counted.append({"name": name, "on": on, "kind": "turns", "amount": u, "full": done})
        elif etype == "Stacking":
            rec = C.get("StackingEffect", {}).get(eid) or {}
            add = (e["config"] or {}).get("StacksToAdd") or rec.get("DefaultStacksToAdd", 1)
            stacks = _avg_stacks(q * add / e_int, rec.get("MaxStacks", 1), kill_ms)
            name = rec.get("DisplayName") or eid
            done = True
            for mm in rec.get("Modifiers") or []:
                stype, stat, v = strip(mm["Stat"]["StatsType"]), mm["Stat"]["Name"], mm["Value"]
                cs = strip((mm.get("LocalContext") or {}).get("CombatStat"))
                if stype == "CombatEffect" or not apply(on, stat, stacks * v, name, cs):
                    unmodelled.add(f"{name} ({stat})")
                    done = False
            counted.append({"name": name, "on": on, "kind": "stacks", "amount": stacks, "full": done})
        elif etype == "EndOfTurnDamage":
            rec = C.get("EndOfTurnDamageEffect", {}).get(eid) or {}
            per = (rec.get("DamagePerTurn") or {}).get("Formula") or {"Type": "MaxHit", "Data": {"Percent": 0}}
            dmg, _ = _hit_damage(per, e["avg_norm"], e["e_max"], player.max_hp)
            first = e_int / q                            # when it lands, on average
            your_turns = max(0.0, kill_ms - first) / p_int if p_int else 0
            adj["taken_per_fight"] += dmg * your_turns
            counted.append({"name": rec.get("DisplayName") or eid, "on": on, "kind": "damage",
                            "amount": dmg * your_turns, "full": True})

    p2 = Fighter(**{**player.__dict__, "mods": p_mods,
                    "interval": max(250.0, p_int * (1 + p_int_pct)),
                    "protection": max(1, p_prot * (1 + p_prot_pct))})
    e2 = Fighter(**{**enemy.__dict__, "mods": e_mods,
                    "interval": max(250.0, e_int * (1 + e_int_pct)),
                    "protection": max(1, e_prot * (1 + e_prot_pct)), "power": e_pow,
                    "armour": e_arm, "ward": e_ward})
    return p2, e2, adj, counted, unmodelled


def fight(cd, player, enemy, enemy_stances, spawn_ms=SPAWN_MS, xp_mods=None):
    """Everything about farming one enemy with this setup.
    Returns kill time, kills/hr, XP/hr per skill, damage you take, etc.
    Runs twice: once to get how long a fight lasts, then again with the
    enemy's effects (debuffs on you, its buffs, stacks, end-of-turn damage)
    worked out for a fight that long (effect_adjustments)."""
    first = _fight_core(cd, player, enemy, enemy_stances, spawn_ms, xp_mods)
    if not first["_effects"]:
        first["effects_counted"] = []
        return first
    p2, e2, adj, counted, unmodelled = effect_adjustments(cd, player, enemy, first["_effects"],
                                                          first["kill_s"] * 1000)
    # Lifesteal: it heals a share of what it does to you, so it has that much more HP
    taken_per_fight = first["taken_hr"] / first["kills_hr"] if first["kills_hr"] else 0
    adj["extra_hp"] = adj["lifesteal"] * taken_per_fight
    out = _fight_core(cd, p2, e2, enemy_stances, spawn_ms, xp_mods, adj)
    out["effects_counted"] = counted
    out["unmodelled_effects"] = sorted(set(out["unmodelled_effects"]) | unmodelled)
    return out


def _fight_core(cd, player, enemy, enemy_stances, spawn_ms=SPAWN_MS, xp_mods=None, adj=None):
    """One pass of fight(). adj = changes from the enemy's effects (see effect_adjustments)."""
    adj = {"dmg_factor": 1.0, "hit_factor": 1.0, "taken_per_fight": 0.0, "reflect": 0.0,
           "stun_factor": 1.0, "extra_hp": 0.0, **(adj or {})}
    # ---- You hitting it
    acc = accuracy(cd, player, player.stance)
    eva = evasion(cd, enemy, player.stance)
    psit = Situation(style=player.style, stance=player.stance, element=player.element)
    hit = hit_chance(acc, eva, total(player.mods, "FlatHitChance", psit)) * adj["hit_factor"]
    mx = max_hit(cd, player, enemy.style, enemy.element)
    mn = min_hit(player, mx)
    res = resistance(cd, enemy, player.power)
    mult = (1 + total(player.mods, "PercentDamageDealt", psit)) * (1 - res) * adj["dmg_factor"]
    # Armour: removed for the rest of the fight once a hit beats it
    breaks = enemy.armour and avg_damage(mn, mx, mult) >= enemy.armour
    per_hit = avg_damage(mn, mx, mult, 0 if breaks else enemy.armour, player.crit_chance, player.crit_mult)
    # Ward: soaks a share of each hit; each hit knocks 1 point off it
    hp = enemy.max_hp + adj["extra_hp"]               # + what it heals back (lifesteal)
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

    # ---- It hitting you: normal attack + special attacks + their effects
    enemy_side = enemy_attacks(cd, player, enemy, enemy_stances,
                               turns_per_fight=kill_ms / enemy.interval if enemy.interval else 1)
    # Stuns: you lose turns, so kills take longer (time lost per ms of fighting)
    stun_rate = min(0.9, enemy_side["stun_ms_per_turn"] * adj["stun_factor"] / enemy.interval)
    kill_ms = kill_ms / (1 - stun_rate)
    cycle_ms = kill_ms + spawn_ms
    kills_hr = 3_600_000 / cycle_ms if cycle_ms else 0
    # It stunning itself (after some big attacks): those turns it doesn't attack
    lost = enemy_side["self_stun_turns"] / (1 + enemy_side["self_stun_turns"])
    taken_hr = enemy_side["per_turn"] * (1 - lost) / enemy.interval * kill_ms * kills_hr   # only while it's alive
    # end-of-turn damage, and damage it reflects back (a share of what you deal: its HP)
    taken_hr += (adj["taken_per_fight"] + adj["reflect"] * enemy.max_hp) * kills_hr
    worst_max = enemy_side["burst"]
    e_hit_avg = enemy_side["hit_chance"]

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
            "player_max_hp": player.max_hp, "attacks_hr": attacks * kills_hr,
            # the HP where auto-eat kicks in (CombatFoodStats.cs: 25% + Auto Eat Threshold, 0-100%)
            "eat_at": round(min(1.0, max(0.0, 0.25 + total(player.mods, "FlatAutoEatThreshold", Situation())))
                            * player.max_hp),
            # its attacks on you per hour (only while it's alive), for evade tasks
            "enemy_attacks_hr": kill_ms / enemy.interval * kills_hr if enemy.interval else 0,
            "unmodelled_effects": enemy_side["unmodelled"], "dot_hr": enemy_side["dot_per_turn"] / enemy.interval
            * kill_ms * kills_hr, "stun_share": stun_rate, "_effects": enemy_side["effects"]}


def danger(result, has_food=True):
    """Safe / Needs food / Too risky.
    Auto-eat is always on (Components/CombatFood/FoodComponent.cs): any hit
    that leaves you at or below your eating point (25% of max HP, more with
    Auto Eat Threshold) makes you eat back up to full. So you can only die
    from one hit (or one turn's hits) that takes you from just above that
    point to 0: the enemy's biggest turn has to be MORE than your HP there.
      Safe        you barely take damage (max hit under 30% of your HP and
                  under 2x your HP an hour), so food hardly matters
      Needs food  its biggest turn can't kill you through auto-eat, and you
                  have food in your bank (see the food columns for how much)
      Too risky   one turn can kill you before you get to eat, or you'd need
                  food and have none"""
    hp = result["player_max_hp"]
    if result["enemy_max_hit"] < hp * 0.3 and result["taken_hr"] <= hp * 2:
        return "Safe"
    eat_at = result.get("eat_at")
    if eat_at is None:                                   # old results without it: the old rule
        eat_at = round(0.25 * hp)
    if result["enemy_max_hit"] <= eat_at and has_food:
        return "Needs food"
    return "Too risky"


def food_plan(cd, profile, taken_hr, mods=()):
    """Your best food in the bank: how many you'd eat per hour and how long
    your stack lasts. Healing = BaseHealing x (1 + %) + flat
    (Components/CombatFood/CombatFoodStats.cs)."""
    if not profile:
        return None
    sit = Situation()
    pct, flat = total(mods, "PercentHealing", sit), total(mods, "FlatHealing", sit)
    # Auto-eat heals the food's healing x Auto Eat Efficiency (base 100%), CombatFoodStats.cs
    eff = max(0.01, 1.0 + total(mods, "FlatAutoEatEfficiency", sit))
    foods = cd.gd.combat.get("Food", {})
    bank = profile.get("bank", {})

    def plan(fid):
        heal = max(1, int(foods[fid]["Capabilities"]["MelvorBase:Food"]["BaseHealing"] * (1 + pct) + flat))
        heal = max(1, int(heal * eff))
        return {"food": fid, "heal": heal, "have": bank.get(fid, 0)}

    # The food you have equipped for combat (from the save), if you still have some
    eq = profile.get("combat_food")
    if eq in foods and bank.get(eq, 0) > 0:
        best = plan(eq)
    else:
        # Otherwise the stack that heals the most in total (heal x how many you have),
        # not the single strongest food: 1,300 Lobsters beat 4 Apple Pies
        best = None
        for fid in foods:
            if bank.get(fid, 0) <= 0:
                continue
            p_ = plan(fid)
            if best is None or p_["heal"] * p_["have"] > best["heal"] * best["have"]:
                best = p_
    if not best:
        return None
    best["per_hr"] = taken_hr / best["heal"]
    best["lasts_hr"] = best["have"] / best["per_hr"] if best["per_hr"] else None
    # what that food would sell for: the GP you give up by eating it
    best["gp_hr"] = best["per_hr"] * (cd.gd.items.get(best["food"]) or {}).get("sell_gp", 0)
    return best


# =====================================================================
# Supplies: ammo and runes used up per hour
# =====================================================================
#
# From the game code:
#   Ranged (PlayerComponent.OnAttack): every attack uses 1 ammo of the type the
#     weapon needs, unless a roll against AmmoPreservationChance saves it.
#     Misses use ammo too. Boomerangs are thrown: the weapon is its own ammo.
#   Magic (MagicSpellsComponent.TryConsumeAttackRuneCosts): every cast uses the
#     spell's RuneCosts, unless ONE roll against RunePreservationChance saves
#     the whole cast. Staves and wands lower a rune's cost with FlatRuneCost,
#     but never below 1 (MagicSpellStats.ModifyRuneCosts).
# Saving chances come from gear, the toolbelt (Gold Quiver, potions) and
# your other bonuses (profile_mods keeps them).

def _supply_total(mods, stat, ammo_type="", spell="", element="", rune=""):
    """Sum a saving / rune-cost bonus whose context matches this ammo, spell,
    element or rune. A bonus for a different one doesn't count."""
    want = {"AmmoType": ammo_type, "Spell": spell, "Element": element, "Rune": rune}
    t = 0.0
    for m in mods:
        if m["stat"] != stat:
            continue
        if all(k in want and want[k] == v for k, v in m["ctx"].items()):
            t += m["value"]
    return t


def ammo_item(cd, loadout):
    """(item it uses up, ammo type) for a ranged weapon, else (None, "").
    The item is None if nothing that fits is equipped."""
    w = cd.items.get(loadout.get("Weapon"))
    need = strip(weapon_of(w).get("RequiredAmmoType") or "") if w else ""
    if not need:
        return None, ""
    a = loadout.get("Ammo")
    if a in cd.items and strip(equipment_of(cd.items[a]).get("AmmoType") or "") == need:
        return a, need
    if strip(equipment_of(w).get("AmmoType") or "") == need:
        return loadout["Weapon"], need                 # thrown (boomerangs)
    return None, need


def rune_costs(cd, spell, mods):
    """{rune id: runes per cast} after staff/wand discounts (min 1 each)."""
    sp = cd.spells[spell]
    el = strip(sp.get("Element") or "")
    out = {}
    for rc in sp.get("RuneCosts") or []:
        rid = strip(rc["Item"])
        cut = _supply_total(mods, "FlatRuneCost", spell=spell, element=el, rune=rid)
        out[rid] = max(1, rc["Quantity"] + int(cut))
    return out


def supplies(cd, profile, loadout, spell, mods, attacks_hr):
    """What this setup uses up besides food, per hour.
    Returns a list of {item, kind, per_attack, save, per_hr, have, lasts_hr,
    gp_hr}. mods = the Fighter's mods (gear + your other bonuses)."""
    bank = (profile or {}).get("bank") or {}
    rows = []

    def row(item, kind, per_attack, save):
        per_hr = attacks_hr * per_attack * (1 - save)
        have = bank.get(item, 0) if item else 0
        # worn ammo (in the Ammo slot) isn't in the bank: count the stack you're wearing too
        for slot in ("Ammo", "Weapon"):
            eq = ((profile or {}).get("equipment") or {}).get(slot) or {}
            if item and eq.get("item") == item:
                have += max(0, eq.get("qty", 0) or 0)
        rows.append({"item": item, "kind": kind, "per_attack": per_attack, "save": save, "per_hr": per_hr,
                     "have": have, "lasts_hr": have / per_hr if per_hr else None,
                     "gp_hr": per_hr * ((cd.gd.items.get(item) or {}).get("sell_gp", 0) if item else 0)})

    item, need = ammo_item(cd, loadout)
    if need:
        save = min(1.0, max(0.0, _supply_total(mods, "AmmoPreservationChance", ammo_type=need)))
        row(item, "Ammo", 1, save)
    if spell and spell in cd.spells:
        el = strip(cd.spells[spell].get("Element") or "")
        save = min(1.0, max(0.0, _supply_total(mods, "RunePreservationChance", spell=spell, element=el)))
        for rid, q in rune_costs(cd, spell, mods).items():
            row(rid, "Rune", q, save)
    return rows


def supply_summary(rows):
    """(GP per hour, hours until the first one runs out or None)."""
    gp = sum(r["gp_hr"] for r in rows)
    lasts = [r["lasts_hr"] for r in rows if r["lasts_hr"] is not None]
    return gp, (min(lasts) if lasts else None)


def average_fight(cd, profile, loadout, stance, spell, prayers, extra_mods, xp_mods, enemy_ids):
    """Fight each enemy in enemy_ids with this setup and average the results.
    Returns {xp_hr, kills_hr, attacks_hr, taken_hr, supplies, supply_gp_hr,
    supply_lasts_hr} or None if none of them can be fought."""
    levels = player_levels(profile)
    tasks = task_enemies(profile)
    tot = {"xp_hr": 0.0, "kills_hr": 0.0, "attacks_hr": 0.0, "taken_hr": 0.0}
    mods_seen, n = None, 0
    for eid in enemy_ids:
        areas = cd.enemy_areas.get(eid) or []
        if not areas:
            continue
        area = areas[0]
        pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods,
                             cd.areas[area].get("Darkness") or 0, where_for(cd, area, eid in tasks))
        en, est = build_enemy(cd, eid)
        r = fight(cd, pl, en, est, xp_mods=xp_mods)
        tot["xp_hr"] += r["combat_xp_hr"]
        for k in ("kills_hr", "attacks_hr", "taken_hr"):
            tot[k] += r[k]
        mods_seen, n = pl.mods, n + 1
    if not n:
        return None
    out = {k: v / n for k, v in tot.items()}
    out["supplies"] = supplies(cd, profile, loadout, spell, mods_seen, out["attacks_hr"])
    out["supply_gp_hr"], out["supply_lasts_hr"] = supply_summary(out["supplies"])
    return out


def spell_table(cd, gd, profile, loadout, stance, prayers=(), extra_mods=(), xp_mods=None, enemy_ids=()):
    """Every spell you can cast with this weapon, fought against enemy_ids
    (averaged): XP/hr, kills/hr, runes per hour, what they'd sell for, and
    how long your runes last. Sorted by XP/hr."""
    out = []
    for sp in spells_for(cd, loadout.get("Weapon"), profile):
        a = average_fight(cd, profile, loadout, stance, sp, prayers, extra_mods, xp_mods, enemy_ids)
        if a:
            out.append({"spell": sp, "name": display(cd.spells[sp]),
                        "element": strip(cd.spells[sp].get("Element") or ""), **a})
    out.sort(key=lambda r: -r["xp_hr"])
    return out


def loot_per_kill(cd, gd, enemy_id):
    """Expected items and coins from one kill (fixed drops + weighted tables)."""
    drops = cd.enemies[enemy_id].get("Drops") or {}
    items = {}
    for d in drops.get("FixedItems") or []:
        i = strip(d["Item"])
        items[i] = items.get(i, 0) + avg_qty(d)
    for table in drops.get("ItemTables") or []:
        tw = sum(e["Weight"] for e in table["Table"]) or 1
        for e in table["Table"]:
            i = strip(e["Item"])
            items[i] = items.get(i, 0) + table["Chance"] * e["Weight"] / tw * avg_qty(e)
    coins = sum(avg_qty(c) for c in drops.get("FixedCurrencies") or []
                if strip(c["Currency"]) == "GoldPieces")
    value = coins + sum(q * chest_value(gd, i) for i, q in items.items())
    return items, coins, value


# =====================================================================
# Using your save: what you own, what you can reach, your bonuses
# =====================================================================

def player_levels(profile):
    return {k: profile["skills"].get(k, {}).get("level", 1) for k in COMBAT_SKILLS} if profile else \
        {k: (10 if k == "Hitpoints" else 1) for k in COMBAT_SKILLS}


# Global stat groups -> the CombatFood stat they add to (Components/CombatFood/CombatFoodStats.cs)
FOOD_GROUPS = {"GlobalFlatAutoEatThreshold": "FlatAutoEatThreshold",
               "GlobalFlatAutoEatEfficiency": "FlatAutoEatEfficiency",
               "GlobalFlatAutoEatLimit": "FlatAutoEatLimit"}


def profile_mods(gd, profile, rank_overrides=None):
    """Your combat bonuses that aren't from gear (Astrology, pets, shop,
    guild ranks...), in this module's format, plus XP bonuses per skill."""
    from planner import bonus_engine as be
    if not profile:
        return [], {}
    mods, xp = [], {}
    for b, mult, label in be.active_bonuses(gd, profile, rank_overrides):
        if b["source_type"] == "equipment":
            continue                                   # gear is handled by the loadout itself
        if b["condition_json"] and strip(b["condition_json"].get("Type") or "") not in COND_TYPES:
            continue                                   # a condition we can't check: leave it out
        # Character/Target change the fight; AmmoConsumption/MagicSpell change what you use up
        # Auto-eat bonuses come as Global groups with no stat name (Astrology, shop...)
        if not b["stat_name"] and b["stat_group"] in FOOD_GROUPS:
            mods.append({"stat": FOOD_GROUPS[b["stat_group"]], "type": "CombatFood", "value": b["value"] * mult,
                         "ctx": {}, "source": label, "cond": b["condition_json"]})
            continue
        if b["stats_type"] in ("Character", "Target", "AmmoConsumption", "MagicSpell", "CombatFood"):
            ctx = {k: v for k, v in (b["ctx_json"] or {}).items() if isinstance(v, str)}
            mods.append({"stat": b["stat_name"], "type": b["stats_type"], "value": b["value"] * mult,
                         "ctx": ctx, "source": label, "cond": b["condition_json"]})
    for skill in COMBAT_SKILLS + ("Slayer",):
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


def saved_stance(cd, profile, weapon):
    """The stance you last picked in the game for this weapon's type (the save
    keeps one per weapon type: Scimitar -> Slash, Bow -> Accurate...), or the
    weapon's first stance when the save has none for it."""
    stances = cd.weapon_stances(weapon) if weapon in cd.items else []
    if not stances:
        return None
    wt = strip(weapon_of(cd.items[weapon]).get("Type"))
    pick = ((profile or {}).get("stances") or {}).get("by_weapon_type", {}).get(wt)
    return pick if pick in stances else stances[0]


def saved_prayers(cd, profile):
    """The prayers you have switched on in your save (that you've unlocked),
    up to the number of prayer slots you have. () without a save."""
    if not profile:
        return ()
    ok, slots = prayer_options(cd, profile)
    on = [p for p in ((profile.get("prayers") or {}).get("on") or []) if p in ok and p in cd.prayers]
    return tuple(on[:max(1, sum(slots.values()))])


# =====================================================================
# Ranking enemies, gear and prayers
# =====================================================================

def evaluate(cd, levels, loadout, stance, spell, prayers, extra_mods, xp_mods, enemy_ids, gd=None, train=None,
             tasks=frozenset()):
    """Average XP/hr over these enemies (and the per-enemy results).
    train = one skill (e.g. 'Defence') to count only its XP; None = all
    combat skills (Hitpoints XP isn't counted either way)."""
    out = []
    for eid in enemy_ids:
        dark = max((cd.areas[a].get("Darkness") or 0) for a in cd.enemy_areas.get(eid, [])) \
            if cd.enemy_areas.get(eid) else 0
        area = (cd.enemy_areas.get(eid) or [""])[0]
        pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods, dark,
                             where_for(cd, area, eid in tasks))
        en, est = build_enemy(cd, eid)
        r = fight(cd, pl, en, est, xp_mods=xp_mods)
        r["_mods"], r["_enemy"] = pl.mods, eid      # for supplies / loot in setup_metrics
        out.append(r)
    key = (lambda r: r["xp_hr"].get(train, 0)) if train else (lambda r: r["combat_xp_hr"])
    score = sum(key(r) for r in out) / len(out) if out else 0
    taken = sum(r["taken_hr"] for r in out) / len(out) if out else 0
    return score, taken, out


def stance_trains(cd, stance):
    """Skills a stance gives XP to (not Hitpoints, which every stance trains)."""
    return [strip(g["Component"]["Entity"]) for g in cd.stances[stance].get("ExperienceGain") or []
            if strip(g["Component"]["Entity"]) != "Hitpoints"]


# Optimiser goals. Every goal is scored over a session of `session_hrs`:
# you stop when the first of your ammo, runes or food runs out, so a setup
# that is 10% faster but runs dry after 2 minutes loses to one that lasts.
GOALS = {
    "balanced": "Balanced (whole session)",
    "xp": "Most XP per hour",
    "profit": "Most profit",
    "afk": "Best AFK (up to 24h)",
    "tank": "Least damage taken",
}
AFK_CAP_HRS = 24          # no point lasting longer than the offline cap


def setup_metrics(cd, profile, levels, loadout, stance, spell, prayers, extra_mods, xp_mods, enemy_ids,
                  train=None, food=None, loot=None, session_hrs=8.0):
    """Everything the goals need for one setup, averaged over enemy_ids:
    xp (per hour), taken, profit (per hour), lasts (hours until something
    runs out; inf = never), session_xp_hr / session_profit_hr (per hour of
    the session, counting the time you'd sit stopped).
    food = food_plan(..., 1.0) once (which food, heals, how many)
    loot = {enemy: GP value per kill} once."""
    xp, taken, out = evaluate(cd, levels, loadout, stance, spell, prayers, extra_mods, xp_mods, enemy_ids,
                              train=train, tasks=task_enemies(profile))
    if not out:
        return None
    n = len(out)
    attacks = sum(r["attacks_hr"] for r in out) / n
    gp = sum((loot or {}).get(r["_enemy"], 0) * r["kills_hr"] for r in out) / n
    sup = supplies(cd, profile, loadout, spell, out[0]["_mods"], attacks)
    sup_gp, sup_lasts = supply_summary(sup)
    food_lasts = food_gp = None
    if food and taken > 0:
        per_hr = taken / food["heal"]
        food_lasts = food["have"] / per_hr
        food_gp = per_hr * (cd.gd.items.get(food["food"]) or {}).get("sell_gp", 0)
    lasts = min([x for x in (sup_lasts, food_lasts) if x is not None], default=float("inf"))
    profit = gp - sup_gp - (food_gp or 0)
    share = min(1.0, lasts / session_hrs) if session_hrs else 1.0   # share of the session you're fighting
    return {"xp": xp, "taken": taken, "gp": gp, "profit": profit, "supplies": sup, "supply_lasts": sup_lasts,
            "food_lasts": food_lasts, "lasts": lasts, "session_xp_hr": xp * share,
            "session_profit_hr": profit * share if profit > 0 else profit}


def goal_key(goal, m):
    """Sort key for a goal (bigger is better)."""
    if goal == "tank":
        return (-m["taken"], m["xp"])
    if goal == "balanced":
        return (m["session_xp_hr"], m["xp"], -m["taken"])
    if goal == "profit":
        return (m["session_profit_hr"], m["xp"])
    if goal == "afk":
        # total XP from one offline run: fast AND long-lasting, so a setup that
        # barely kills anything can't win just by using nothing up
        return (m["xp"] * min(m["lasts"], AFK_CAP_HRS), m["xp"])
    return (m["xp"], -m["taken"])


POOLS = {
    "owned": "Gear I own",
    "wearable": "Any gear I can wear now",
    "all": "Best in the game (any level)",
}
PRUNE = 8                 # with big pools, only the strongest few per slot are tried in full


def optimise(cd, profile, style, enemy_ids, goal="balanced", prayers=(), extra_mods=(), xp_mods=None,
             passes=2, progress=None, train=None, session_hrs=8.0, pool="owned", obtainable=None):
    """Best gear you own for `style` against `enemy_ids`, for a goal in GOALS.
    train = only count XP for this skill (and only use stances that train it).
    Method: for every weapon you own of that style (with each sensible ammo
    or spell), fill the other slots one at a time with whatever scores best,
    then repeat the whole pass so slots can react to each other.
    Also keeps the pure fastest setup, so the page can show what the goal
    traded away ("fastest" and "tradeoffs" in the result)."""
    levels = player_levels(profile)
    owned = owned_items(cd, profile)
    # What's being worn now: on a tie the optimiser keeps it (no pointless swaps)
    worn = {sl: v["item"] for sl, v in ((profile or {}).get("equipment") or {}).items() if v.get("item") in cd.items}
    # The pool of gear to pick from:
    #   owned    = your bank + what you're wearing (that you meet the requirements for)
    #   wearable = anything in the game you meet the requirements for (best-in-slot for now)
    #   all      = anything in the game, any level (true best-in-slot)
    if pool == "owned":
        have = owned
        candidates = [i for i in have if can_wear(cd, i, profile)]
    else:
        have = {i: max(2, owned.get(i, 0)) for i in cd.items}        # assume you could get two (rings)
        candidates = [i for i in cd.items if pool == "all" or can_wear(cd, i, profile)]
        # only gear you can actually get (some items have no source in the game yet), or already own
        if obtainable is not None:
            candidates = [i for i in candidates if i in owned or i in obtainable]
        # how long ammo / food last isn't known for gear you don't have, so score on XP (or safety)
        if goal in ("balanced", "profit", "afk"):
            goal = "xp"
    by_type = {}
    for i in candidates:
        by_type.setdefault(cd.slot_type(i), []).append(i)
    weapons = [i for i in by_type.get("Weapon", []) if cd.weapon_style(i) == style]
    usable_slots = open_slots(cd, profile)
    food = food_plan(cd, profile, 1.0, extra_mods)
    loot = {e: loot_per_kill(cd, cd.gd, e)[2] for e in enemy_ids}
    bank = (profile or {}).get("bank") or {}

    def pref(slot, c):
        """Tie-breaker when two options score the same: 2 = what you're wearing,
        1 = any item, 0 = nothing. So gear that doesn't hurt is never taken off."""
        return 2 if c is not None and worn.get(slot) == c else (1 if c is not None else 0)

    def metrics(lo, stance, spell):
        return setup_metrics(cd, profile, levels, lo, stance, spell, prayers, extra_mods, xp_mods, enemy_ids,
                             train, food, loot, session_hrs)

    def score(lo, stance, spell):
        m = metrics(lo, stance, spell)
        return goal_key(goal, m) if m else (float("-inf"),)

    # Big pools: try only the strongest weapons, and per slot the strongest few
    # pieces (scored on their own with a good weapon), plus what you're wearing
    if pool != "owned":
        def alone(lo_):
            m_ = metrics(lo_, max(cd.weapon_stances(lo_["Weapon"]), key=lambda st_: score(lo_, st_, None)), None)
            return goal_key(goal, m_) if m_ else (float("-inf"),)
        if style != "Magic" and len(weapons) > PRUNE:
            ranged_ok = [w for w in weapons if not weapon_of(cd.items[w]).get("RequiredAmmoType")
                         or by_type.get("Ammo") or strip(equipment_of(cd.items[w]).get("AmmoType") or "")]
            weapons = sorted(ranged_ok, key=lambda w: alone({"Weapon": w}), reverse=True)[:PRUNE]
        elif len(weapons) > PRUNE:
            weapons = weapons[:PRUNE * 2]
        if weapons:
            base = {"Weapon": weapons[0]}
            for stype, items in list(by_type.items()):
                if stype in ("Weapon", "Ammo") or len(items) <= PRUNE:
                    continue
                slot = next((sl for sl in usable_slots if SLOT_TYPE.get(sl, sl) == stype), None)
                if not slot:
                    continue
                keep = sorted(items, key=lambda c: alone({**base, slot: c}), reverse=True)[:PRUNE]
                keep += [w for w in worn.values() if w in items and w not in keep]
                by_type[stype] = keep

    best = fastest = None
    tradeoffs = {}            # slot -> what the fastest pick would have been, when the goal chose otherwise
    for wi, weapon in enumerate(weapons):
        if progress:
            progress(wi / max(1, len(weapons)), display(cd.items[weapon]))
        wcap, weq = weapon_of(cd.items[weapon]), equipment_of(cd.items[weapon])
        blocked = {strip(x) for x in weq.get("OccupiesSlots") or []}
        ammo_opts = [None]
        if wcap.get("RequiredAmmoType") and strip(weq.get("AmmoType") or "") == strip(wcap["RequiredAmmoType"]):
            pass                                           # thrown weapon (boomerangs): it's its own ammo
        elif wcap.get("RequiredAmmoType"):
            need = strip(wcap["RequiredAmmoType"])
            fits = [a for a in by_type.get("Ammo", []) if strip(equipment_of(cd.items[a]).get("AmmoType")) == need]
            if not fits:
                continue                                   # no ammo for it in the bank
            strongest = sorted(fits, key=lambda a: _stats_block(equipment_of(cd.items[a]).get("Stats"))[0]
                               .get("RangedStrengthBonus", 0), reverse=True)
            # the 2 strongest, plus (for goals that care about running out) the 2 you have most of
            ammo_opts = strongest[:2]
            if goal != "xp":
                ammo_opts += [a for a in sorted(fits, key=lambda a: -bank.get(a, 0))[:2] if a not in ammo_opts]
        spell_opts = spells_for(cd, weapon, profile) if style == "Magic" else [None]
        if style == "Magic":
            spell_opts = spell_opts[:2] if goal == "xp" else spell_opts[:5]
            if not spell_opts:
                continue
        stances = cd.weapon_stances(weapon)
        if train:
            stances = [st for st in stances if train in stance_trains(cd, st)]
            if not stances:
                continue                                   # this weapon can't train that skill
        for ammo in ammo_opts:
            for spell in spell_opts:
                lo = {"Weapon": weapon}
                if ammo:
                    lo["Ammo"] = ammo
                # stance: whichever scores best with just the weapon
                stance = max(stances, key=lambda st: score(lo, st, spell))
                slot_notes = {}
                for pass_no in range(passes):
                    for slot in usable_slots:
                        if slot in ("Weapon",) or slot in blocked or (slot == "Ammo" and ammo):
                            continue
                        stype = SLOT_TYPE.get(slot, slot)
                        cands = [None] + [c for c in by_type.get(stype, [])
                                          if not (stype == "Ring" and c in lo.values() and have.get(c, 0) < 2
                                                  and lo.get(slot) != c)]
                        if stype == "Ammo":                # ammo that does nothing for this weapon
                            cands = [None]
                        best_c, best_s, fast_c, fast_m, all_m = lo.get(slot), None, None, None, {}
                        for c in cands:
                            trial = dict(lo)
                            if c is None:
                                trial.pop(slot, None)
                            else:
                                trial[slot] = c
                            m = metrics(trial, stance, spell)
                            if not m:
                                continue
                            all_m[c] = m
                            sc = (goal_key(goal, m), pref(slot, c))
                            if best_s is None or sc > best_s:
                                best_c, best_s = c, sc
                            if fast_m is None or (goal_key("xp", m), pref(slot, c)) > \
                                    (goal_key("xp", fast_m), pref(slot, fast_c)):
                                fast_c, fast_m = c, m
                        if best_c is None:
                            lo.pop(slot, None)
                        else:
                            lo[slot] = best_c
                        # last pass: note where the goal picked something slower than the fastest
                        if pass_no == passes - 1 and fast_c != best_c and best_c in all_m \
                                and fast_m["xp"] > all_m[best_c]["xp"] * 1.001:   # only real XP trade-offs
                            slot_notes[slot] = {"fastest": fast_c, "picked": best_c,
                                                "fast": fast_m, "pick": all_m[best_c]}
                # final: best stance for the finished gear
                stance = max(stances, key=lambda st: score(lo, st, spell))
                m = metrics(lo, stance, spell)
                sc = goal_key(goal, m)
                if best is None or sc > best["score"]:
                    best = {"loadout": dict(lo), "stance": stance, "spell": spell, "score": sc, "metrics": m}
                    tradeoffs = slot_notes
                if fastest is None or m["xp"] > fastest["metrics"]["xp"]:
                    fastest = {"loadout": dict(lo), "stance": stance, "spell": spell, "metrics": m}
    if best:
        best["goal"] = goal
        best["fastest"] = fastest
        best["tradeoffs"] = tradeoffs
        best["pool"] = pool
        best["not_owned"] = [i for i in best["loadout"].values() if i not in owned]
    return best


def rank_prayers(cd, profile, loadout, stance, spell, enemy_ids, extra_mods=(), xp_mods=None, prayers_on=()):
    """Every prayer you've unlocked: XP/hr and damage-taken change it gives on
    its own (with this gear, against these enemies), and its prayer point
    cost per hour (cost x your attacks per hour). Plus the best combination
    that fits your slots."""
    levels = player_levels(profile)
    ok, slots = prayer_options(cd, profile)
    tasks = task_enemies(profile)
    base_s, base_t, base = evaluate(cd, levels, loadout, stance, spell, (), extra_mods, xp_mods, enemy_ids,
                                    tasks=tasks)
    attacks_hr = sum(r["attacks_hr"] for r in base) / len(base) if base else 0
    rows = []
    for pid in ok:
        s, t, _ = evaluate(cd, levels, loadout, stance, spell, (pid,), extra_mods, xp_mods, enemy_ids, tasks=tasks)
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
        s, _, _ = evaluate(cd, levels, loadout, stance, spell, c, extra_mods, xp_mods, enemy_ids, tasks=tasks)
        if s > best[0]:
            best = (s, c)
    return rows, {"prayers": best[1], "xp_hr": best[0], "base_xp_hr": base_s, "slots": slots}


def task_enemies(profile):
    """Enemies you're on a Slayer task for right now (any master)."""
    out = set()
    for t in ((profile or {}).get("slayer") or {}).values():
        if t.get("task") and t.get("progress", 0) < t.get("length", 0):
            out.add(t["task"])
    return out


def where_for(cd, area, on_task):
    """The 'where' build_player needs for situational bonuses."""
    a = cd.areas.get(area) or {}
    return {"on_task": on_task, "area": area, "area_category": strip(a.get("Category") or "")}


def enemy_table(cd, gd, profile, loadout, stance, spell=None, prayers=(), extra_mods=(), xp_mods=None,
                only_open=True, on_task=None, guild=True):
    """Every enemy in a combat area (dungeons come later), fought with this
    setup: kill speed, XP/hr, GP/hr from loot, and how dangerous it is.
    on_task: None = your current Slayer tasks count as on task (from the
    save); "all" = every enemy counts as on task (the Slayer tab)."""
    from planner.bonus_engine import condition_met
    from planner import combat_guild as cg
    levels = player_levels(profile)
    tasks = task_enemies(profile)
    # Unfinished combat Mastery Guild tasks: each row gets guild points/hr
    g_tasks = cg.open_tasks(gd, profile) if (guild and profile) else []
    has_food = any(f in ((profile or {}).get("bank") or {}) for f in cd.gd.combat.get("Food", {}))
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
        here = where_for(cd, area, on_task == "all" or eid in tasks)
        pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods, dark, here)
        en, est = build_enemy(cd, eid)
        r = fight(cd, pl, en, est, xp_mods=xp_mods)
        r["on_task"] = here["on_task"]
        r["guild"] = cg.guild_progress(g_tasks, cg.fight_context(
            cd, eid, pl.style, pl.stance, here["on_task"], en, prayers, r["attacks_hr"], has_food), r) \
            if g_tasks else {"points_hr": 0.0, "by_skill": {}, "next": None, "count": 0, "tasks": []}
        r["supplies"] = supplies(cd, profile, loadout, spell, pl.mods, r["attacks_hr"])
        r["supply_gp_hr"], r["supply_lasts_hr"] = supply_summary(r["supplies"])
        items, coins, value = loot_per_kill(cd, gd, eid)
        specials = [strip(a["Attack"]) for a in e.get("Attacks") or []]
        rows.append({**r, "enemy": eid, "name": display(e), "area": display(cd.areas[area]),
                     "hp": en.max_hp, "unlocked": unlocked, "danger": danger(r, has_food),
                     "gp_hr": value * r["kills_hr"], "loot": items, "coins_per_kill": coins,
                     "specials": [display(cd.attacks.get(a)) or a for a in specials],
                     "has_passives": bool(e.get("Passives")), "darkness": dark,
                     "enemy_style": en.style})
    return rows



# =====================================================================
# Slayer
# =====================================================================

def slayer_per_kill(hp):
    """Components/SlayerTasks/SlayerTasksStats.cs: what each kill ON TASK gives.
      Slayer XP = enemy HP / 8 + 4
      coins     = 0.1 x HP ^ 1.15 (at least 1)"""
    return hp / 8 + 4, max(1, int(0.1 * hp ** 1.15))


def slayer_table(cd, gd, profile, loadout, stance, spell=None, prayers=(), extra_mods=(), xp_mods=None):
    """Every Slayer Master: can you use them, what they can assign (from
    their areas, minus your blocks), and per task: kills, time, coins and
    Slayer XP with this setup. Tasks are picked evenly from that list;
    length = random between the base and base + 3 x your Slayer level."""
    from planner.bonus_engine import condition_met
    xp_mods = xp_mods or {}
    slayer_lvl = (profile or {}).get("skills", {}).get("Slayer", {}).get("level", 1)
    saved = (profile or {}).get("slayer", {})
    # Every enemy here is fought as a task, so Slayer gear counts
    fights = {r["enemy"]: r for r in enemy_table(cd, gd, profile, loadout, stance, spell, prayers,
                                                extra_mods, xp_mods, only_open=False, on_task="all")}
    masters = []
    for mid, m in cd.gd.combat.get("SlayerMaster", {}).items():
        unlocked = not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is not False
                                      for q in m.get("UnlockRequirements") or [])
        blocked = set(saved.get(mid, {}).get("blocked", []))
        enemies, blocked_rows = [], []
        for a in m.get("Areas") or []:
            for e in cd.areas.get(strip(a), {}).get("Enemies") or []:
                eid = strip(e)
                if eid in fights and eid not in [x["enemy"] for x in enemies + blocked_rows]:
                    (blocked_rows if eid in blocked else enemies).append(fights[eid])
        lo_len = m["BaseTaskLength"]
        hi_len = m["BaseTaskLength"] + 3 * slayer_lvl
        avg_len = (lo_len + hi_len) / 2
        def task_row(f, is_blocked):
            sxp, coins = slayer_per_kill(f["hp"])
            sxp *= 1 + xp_mods.get("Slayer", 0)
            hrs = avg_len / f["kills_hr"] if f["kills_hr"] else None
            return {**f, "slayer_xp_hr": sxp * f["kills_hr"], "coins_hr": coins * f["kills_hr"],
                    "coins_per_task": coins * avg_len, "task_hrs": hrs, "blocked": is_blocked}
        rows = [task_row(f, False) for f in enemies]
        blocked_rows = [task_row(f, True) for f in blocked_rows]
        n = len(rows) or 1
        # Block slots you've unlocked (by tasks done with this master / guild rank)
        slots_open = sum(1 for b in m.get("BlockSlots") or []
                         if not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd)
                                               is True for q in b.get("UnlockRequirements") or []))
        # Long-run rates: time-weighted (slow tasks take longer, so they count for more)
        ok = [r for r in rows if r["task_hrs"] and r["danger"] != "Too risky"]
        ok_t = sum(r["task_hrs"] for r in ok) or 1
        cur = saved.get(mid, {})
        current = None
        if cur.get("task"):
            f = fights.get(cur["task"])
            left = max(0, cur["length"] - cur["progress"])
            sxp, coins = slayer_per_kill(f["hp"]) if f else (0, 0)
            current = {"enemy": cur["task"], "name": f["name"] if f else cur["task"], "progress": cur["progress"],
                       "length": cur["length"], "left": left,
                       "hrs_left": left / f["kills_hr"] if f and f["kills_hr"] else None,
                       "coins_left": coins * left, "danger": f["danger"] if f else "?",
                       "row": next((r for r in rows + blocked_rows if r["enemy"] == cur["task"]), None)}
        masters.append({"master": mid, "name": display(m), "unlocked": unlocked, "rows": rows,
                        "task_len": (lo_len, hi_len), "current": current,
                        "avg_task_hrs": sum(r["task_hrs"] or 0 for r in rows) / n,
                        "avg_coins_task": sum(r["coins_per_task"] for r in rows) / n,
                        "avg_slayer_xp_hr": sum(r["slayer_xp_hr"] * r["task_hrs"] for r in ok) / ok_t,
                        "avg_coins_hr": sum(r["coins_per_task"] for r in ok) / ok_t,
                        "blocked_rows": blocked_rows, "block_slots": len(m.get("BlockSlots") or []),
                        "block_slots_open": slots_open,
                        "block_cost": (m.get("BlockCost") or {}).get("Quantity", 0),
                        "extend_cost": (m.get("ExtensionCost") or {}).get("Quantity", 0),
                        "risky": sum(1 for r in rows if r["danger"] == "Too risky"),
                        "reroll_cost": (m.get("RerollCost") or {}).get("Quantity", 0)})
    return masters


# =====================================================================
# Dungeons
# =====================================================================

def dungeon_table(cd, gd, profile, loadout, stance, spell=None, prayers=(), extra_mods=(), xp_mods=None):
    """Every dungeon: one full run = every enemy in order (a 3 s gap
    between them). Enemies don't drop loot in dungeons, you get the
    dungeon's rewards at the end. Danger = the worst enemy inside, plus
    the total damage you take in one run (you can still eat)."""
    from planner.bonus_engine import condition_met
    levels = player_levels(profile)
    out = []
    for did, d in cd.gd.combat.get("Dungeon", {}).items():
        reqs = (d.get("UnlockRequirements") or [])
        unlocked = not profile or all(condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is not False
                                      for q in reqs)
        blocked_by = []
        if profile:
            from planner.bonus_engine import _describe
            blocked_by = [_describe(strip(q["Type"]), q.get("Data") or {}) for q in reqs
                          if condition_met(strip(q["Type"]), q.get("Data") or {}, profile, gd) is False]
        dark = d.get("Darkness") or 0
        run_ms, xp, taken, kills = 0.0, {}, 0.0, 0
        worst, worst_name, unmodelled, enemies = "Safe", "", set(), []
        order = {"Safe": 0, "Needs food": 1, "Too risky": 2}
        ok = True
        for group in d.get("Enemies") or []:
            tw = sum(e["Weight"] for e in group["Enemies"]) or 1
            for e in group["Enemies"]:
                eid = strip(e["Enemy"])
                if eid not in cd.enemies:
                    continue
                share = group["Count"] * e["Weight"] / tw
                here = {"on_task": False, "area": did, "area_category": "Dungeons"}
                pl, _ = build_player(cd, levels, loadout, stance, spell, prayers, extra_mods, dark, here)
                en, est = build_enemy(cd, eid)
                f = fight(cd, pl, en, est, xp_mods=xp_mods)
                if not f["kills_hr"] or f["kill_s"] > 3600:
                    ok = False
                per_kill_ms = 3_600_000 / f["kills_hr"] if f["kills_hr"] else 0
                run_ms += share * per_kill_ms
                for k, v in f["xp_hr"].items():
                    xp[k] = xp.get(k, 0) + share * (v / f["kills_hr"] if f["kills_hr"] else 0)
                taken += share * (f["taken_hr"] / f["kills_hr"] if f["kills_hr"] else 0)
                kills += share
                dg = danger(f)
                if order[dg] > order[worst]:
                    worst, worst_name = dg, display(cd.enemies[eid])
                unmodelled |= set(f["unmodelled_effects"])
                enemies.append({"name": display(cd.enemies[eid]), "count": share, "hp": en.max_hp,
                                "kill_s": f["kill_s"], "danger": dg, "max_hit": f["enemy_max_hit"]})
        items, coins, value = _rewards(gd, d.get("Rewards") or {})
        runs_hr = 3_600_000 / run_ms if run_ms and ok else 0
        out.append({"dungeon": did, "name": display(d), "unlocked": unlocked, "blocked_by": blocked_by,
                    "run_min": run_ms / 60000 if ok else None, "runs_hr": runs_hr,
                    "combat_xp_hr": sum(v for k, v in xp.items() if k != "Hitpoints") * runs_hr,
                    "hp_xp_hr": xp.get("Hitpoints", 0) * runs_hr, "gp_per_run": value, "gp_hr": value * runs_hr,
                    "rewards": items, "coins": coins, "taken_per_run": taken,
                    "player_max_hp": build_player(cd, levels, loadout, stance, spell, prayers, extra_mods)[0].max_hp,
                    "worst": worst, "worst_enemy": worst_name, "enemies": enemies, "kills": kills,
                    "darkness": dark, "unmodelled": sorted(unmodelled)})
    return out


def chest_value(gd, item_id, depth=0):
    """What an openable item (dungeon chest) is worth on average: its drop
    table (one weighted roll) + always-drops, at bank sell prices. Falls back
    to its own sell price for anything that isn't openable."""
    raw = gd.combat.get("Equipment", {}).get(item_id) or _openables(gd).get(item_id)
    op = ((raw or {}).get("Capabilities") or {}).get("MelvorBase:Openable")
    if not op or depth > 2:
        return (gd.items.get(item_id) or {}).get("sell_gp", 0)
    v = 0.0
    tw = sum(e["Weight"] for e in op.get("DropTable") or []) or 1
    for e in op.get("DropTable") or []:
        v += e["Weight"] / tw * avg_qty(e) * chest_value(gd, strip(e["Item"]), depth + 1)
    for e in op.get("AlwaysDrops") or []:
        v += avg_qty(e) * chest_value(gd, strip(e["Item"]), depth + 1)
    return v


def _openables(gd):
    return gd.combat.get("Openable", {})


def _rewards(gd, drops):
    """Expected items + coins from a drops block (same shape as enemy drops).
    Chests are valued by what's inside them."""
    items = {}
    for d in drops.get("FixedItems") or []:
        i = strip(d["Item"])
        items[i] = items.get(i, 0) + avg_qty(d)
    for table in drops.get("ItemTables") or []:
        tw = sum(e["Weight"] for e in table["Table"]) or 1
        for e in table["Table"]:
            i = strip(e["Item"])
            items[i] = items.get(i, 0) + table["Chance"] * e["Weight"] / tw * avg_qty(e)
    coins = sum(avg_qty(c) for c in drops.get("FixedCurrencies") or []
                if strip(c["Currency"]) == "GoldPieces")
    value = coins + sum(q * chest_value(gd, i) for i, q in items.items())
    return items, coins, value
