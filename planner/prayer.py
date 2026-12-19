"""
prayer.py - Prayer points: where to get them, what they cost to use, and
Prayer XP. All the formulas come from the game's own code:

Getting points
  Burying (Components/ItemBurying/ItemBuryingStats.cs):
      points per bury = int(item points x (1 + % bonus) + flat bonus)
      The only bonus right now is Prayer Mastery Guild rank 4: +25%.
  Firemaking: blessed logs / cores give Prayer points per burn
      (FiremakingRecipe CurrencyReward). Burning takes time, so a method
      that gives blessed logs also costs Firemaking time.

Spending points
  Each prayer costs its points every attack turn (Prayer.ConsumesOn):
  defensive prayers on the ENEMY's turn, offensive ones on YOURS.

Prayer XP (Components/Prayers/PrayerExperienceStats.cs, CombatPrayerComponent.cs)
  Every hit that does damage while any prayer is on gives
      sqrt(3 + 0.2 x damage x total cost of your active prayers)
  so XP grows with the SQUARE ROOT of cost: cheap prayers give the most
  XP per point, dear ones give more XP per hour.
"""
import math

MS_HR = 3_600_000


# ---------------------------------------------------------------------
# Getting points
# ---------------------------------------------------------------------

def bury_points(gd):
    """{item id: base points per bury}, from the loader's Buryable records."""
    return {i: v["Points"] for i, v in (gd.combat.get("Buryable") or {}).items()}


def bury_bonus(gd, profile, rank_overrides=None):
    """(% bonus, flat bonus, [where from]) for burying, from your save."""
    if not profile:
        return 0.0, 0.0, []
    from planner.bonus_engine import active_bonuses
    pct = flat = 0.0
    where = []
    for b, mult, label in active_bonuses(gd, profile, rank_overrides):
        if b["stats_type"] != "ItemBurying":
            continue
        if b["stat_name"] == "PercentReward":
            pct += b["value"] * mult
            where.append(f"+{b['value'] * mult:.0%} ({label})")
        elif b["stat_name"] == "FlatReward":
            flat += b["value"] * mult
            where.append(f"+{b['value'] * mult:g} each ({label})")
    return pct, flat, where


def per_bury(base, pct, flat):
    """The game truncates to a whole number."""
    return max(0, int(base * (1 + pct) + flat))


def burn_table(gd, rates):
    """Blessed logs / cores you can burn for points:
    {item id: {"pp": points per burn, "use": logs used per burn (after
    preservation), "burn_ms", "xp": Firemaking XP per burn, "can_do", "name"}}"""
    raws = {a["action_id"]: a["raw"] for a in gd.actions}
    out = {}
    for r in rates:
        if r["skill"] != "Firemaking" or not r["inputs"]:
            continue
        reward = (raws.get(r["action_id"]) or {}).get("CurrencyReward") or {}
        if not (reward.get("Currency") or "").endswith("PrayerPoints"):
            continue
        item, use = r["inputs"][0]
        per_hr = MS_HR / r["cycle_ms"]
        out[item] = {"pp": reward["Quantity"], "use": use, "burn_ms": r["cycle_ms"], "xp": r["xp_hr"] / per_hr,
                     "can_do": r["can_do"], "name": r["name"], "level": r["level_req"]}
    return out


def value_items(gd, items_hr, bury, burn, pct, flat):
    """What a stream of items is worth in Prayer points.
    items_hr: {item: qty per hour}. Buryable items are buried (instant);
    blessed logs are burned (takes Firemaking time). Returns a dict with
    points/hr, extra burning hours per hour, Firemaking XP/hr, the sell value
    you give up, and a short "what drops" text."""
    pp = burn_hrs = fm_xp = given_up = 0.0
    what = []
    for item, q in items_hr.items():
        if q <= 0:
            continue
        sell = (gd.items.get(item) or {}).get("sell_gp", 0)
        name = (gd.items.get(item) or {}).get("name", item)
        if item in bury:
            pp += q * per_bury(bury[item], pct, flat)
            given_up += q * sell
            what.append(f"{name} {q:,.1f}/hr")
        elif item in burn:
            b = burn[item]
            burns = q / b["use"]
            pp += burns * b["pp"]
            burn_hrs += burns * b["burn_ms"] / MS_HR
            fm_xp += burns * b["xp"]
            given_up += q * sell
            what.append(f"{name} {q:,.2f}/hr (burn)" + ("" if b["can_do"] else f", needs Firemaking {b['level']}"))
    return {"pp_hr": pp, "burn_hrs": burn_hrs, "fm_xp_hr": fm_xp, "given_up_hr": given_up, "what": what}


def methods(gd, rates, enemies, profile=None, rank_overrides=None, can_do_only=True, risk=("Safe",)):
    """Every way to get Prayer points, per hour of ACTIVE time.
    Enemies: bones/ashes/dust/blessed logs from loot. Skill actions:
    Thieving and Hunting outputs (Carpenter's Blessed Logs, Phantom's Magic
    Dust...). Burning blessed logs adds Firemaking time, so points are
    spread over the farming time plus the burning time."""
    bury = bury_points(gd)
    burn = burn_table(gd, rates)
    pct, flat, _ = bury_bonus(gd, profile, rank_overrides)
    wanted = set(bury) | set(burn)
    out = []

    def add(row, items_hr, base_gp_hr, own_xp_hr, xp_skill):
        v = value_items(gd, items_hr, bury, burn, pct, flat)
        if v["pp_hr"] <= 0:
            return
        hours = 1 + v["burn_hrs"]                      # 1 hr farming + time to burn what it gave
        out.append({**row, "pp_hr": v["pp_hr"] / hours,
                    "gp_hr": (base_gp_hr - v["given_up_hr"]) / hours,     # selling everything else
                    "gp_per_pp": v["given_up_hr"] / v["pp_hr"],
                    "xp_hr": own_xp_hr / hours, "xp_skill": xp_skill,
                    "fm_xp_hr": v["fm_xp_hr"] / hours, "drops": ", ".join(v["what"])})

    for e in enemies or []:
        if (can_do_only and not e["unlocked"]) or e["danger"] not in risk:
            continue
        items_hr = {i: q * e["kills_hr"] for i, q in e["loot"].items() if i in wanted}
        add({"method": e["name"], "type": "Combat", "detail": e["area"], "danger": e["danger"],
             "can_do": e["unlocked"], "needs": "" if e["unlocked"] else "Area locked",
             "link": ("enemy", e["enemy"])}, items_hr, e["gp_hr"], e["combat_xp_hr"], "Combat")

    for r in rates:
        if r["skill"] == "Firemaking" or (can_do_only and not r["can_do"]):
            continue
        per_hr = MS_HR / r["cycle_ms"] if r["cycle_ms"] else 0
        items_hr = {o[0]: o[3] * per_hr for o in r["outputs"] if o[0] in wanted}
        if not items_hr:
            continue
        add({"method": r["name"], "type": "Skill", "detail": r["skill"], "danger": "-",
             "can_do": r["can_do"], "needs": ", ".join(r["missing_short"]), "link": ("action", r["action_id"])},
            items_hr, r["gp_hr"], r["xp_hr"], r["skill"])
    return sorted(out, key=lambda r: -r["pp_hr"])


def bank_plan(gd, rates, profile, rank_overrides=None):
    """Everything in your bank that turns into points, cheapest first
    (least sell value given up per point), with running totals. Burning
    is only counted if you have the Firemaking level."""
    if not profile:
        return []
    bury = bury_points(gd)
    burn = burn_table(gd, rates)
    pct, flat, _ = bury_bonus(gd, profile, rank_overrides)
    rows = []
    for item, qty in profile.get("bank", {}).items():
        if qty <= 0:
            continue
        info = gd.items.get(item) or {}
        sell = info.get("sell_gp", 0)
        if item in bury:
            each, how, mins = per_bury(bury[item], pct, flat), "Bury", 0.0
        elif item in burn and burn[item]["can_do"]:
            b = burn[item]
            each, how = b["pp"] / b["use"], "Burn (Firemaking)"
            mins = qty / b["use"] * b["burn_ms"] / 60_000
        else:
            continue
        if each <= 0:
            continue
        rows.append({"item": item, "name": info.get("name", item), "how": how, "qty": qty, "pp_each": each,
                     "pp": qty * each, "sell_each": sell, "gp_per_pp": sell / each, "mins": mins})
    rows.sort(key=lambda r: r["gp_per_pp"])
    run_pp = run_gp = 0.0
    for r in rows:
        run_pp += r["pp"]
        run_gp += r["qty"] * r["sell_each"]
        r["total_pp"], r["total_gp"] = run_pp, run_gp
    return rows


# ---------------------------------------------------------------------
# Spending points, and Prayer XP
# ---------------------------------------------------------------------

def prayer_cost(cd, pid):
    """(points per turn, 'Player' or 'Enemy': whose attack turn it charges on)."""
    p = cd.prayers[pid]
    who = ((p.get("ConsumesOn") or {}).get("Data") or {}).get("Character", {}).get("Component", "Player")
    return (p.get("Cost") or {}).get("Quantity", 0), who


def turns_hr(result, enemy_interval_ms):
    """(your attack turns per hour, the enemy's attack turns per hour).
    The enemy only attacks while it's alive (not during the respawn gap)."""
    mine = result["attacks_hr"]
    alive_ms_hr = result["kill_s"] * 1000 * result["kills_hr"]
    theirs = alive_ms_hr / enemy_interval_ms if enemy_interval_ms else 0
    return mine, theirs


def drain_hr(cd, prayers, result, enemy_interval_ms):
    """Prayer points used per hour by this set of prayers in this fight."""
    mine, theirs = turns_hr(result, enemy_interval_ms)
    total = 0.0
    for pid in prayers:
        cost, who = prayer_cost(cd, pid)
        total += cost * (theirs if who == "Enemy" else mine)
    return total


def prayer_xp_hr(cd, prayers, result, xp_bonus=0.0):
    """Prayer XP per hour: every damaging hit gives sqrt(3 + 0.2 x damage x
    total prayer cost). Uses the average hit (close enough: the square root
    is gentle)."""
    if not prayers:
        return 0.0
    cost = sum(prayer_cost(cd, p)[0] for p in prayers)
    hits_hr = result["attacks_hr"] * result["hit_chance"]
    return hits_hr * math.sqrt(3 + 0.2 * result["avg_hit"] * cost) * (1 + xp_bonus)
