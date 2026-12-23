"""
money_explain.py - where a Money making row's GP per hour comes from.

Every row on the Money making page gets a breakdown:
    income: [{"what", "kind", "per_hr", "each", "gp_hr"}]
        kind = "coins" (GP dropped/paid straight to you) or "sell"
        (items you'd sell at their bank sell price)
    costs:  [{"what", "kind", "per_hr", "each", "gp_hr"}]
        ingredients used, tools bought from the shop, food eaten
    total:  income - costs (matches the row's GP/hr)
    notes:  plain-English extras (chests valued by their contents, time
            spent gathering in a chain, ...)

summary(bd) turns it into the one-line "Where the GP comes from" column.

How each kind of row is worked out:
  Skill    the action's outputs and inputs per cycle (bonus_engine rates)
           x cycles per hour, at sell prices, plus coins it pays, minus
           shop-bought tools it uses up.
  Combat   one kill's average drops and coins (combat.loot_per_kill) x kills
           per hour. Chests count at the average value of what's inside.
           Minus the food you'd eat for the damage you take.
  Dungeon  the end-of-run rewards x runs per hour, minus food.
  Chain    sells the finished items; shop costs come off; per hour of the
           whole chain (gathering every ingredient yourself).
"""
from planner import combat as cb


def _sell(gd, item):
    return (gd.items.get(item) or {}).get("sell_gp", 0)


def _name(gd, item):
    return (gd.items.get(item) or {}).get("name", item)


def _line(what, kind, per_hr, each):
    return {"what": what, "kind": kind, "per_hr": per_hr, "each": each, "gp_hr": per_hr * each}


def _finish(income, costs, notes=()):
    income = sorted((x for x in income if x["gp_hr"] > 0.005), key=lambda x: -x["gp_hr"])
    costs = sorted((x for x in costs if x["gp_hr"] > 0.005), key=lambda x: -x["gp_hr"])
    gross = sum(x["gp_hr"] for x in income)
    for x in income:
        x["share"] = x["gp_hr"] / gross if gross else 0
    return {"income": income, "costs": costs, "gross": gross,
            "total": gross - sum(x["gp_hr"] for x in costs), "notes": list(notes)}


def skill(gd, row):
    """A skill action row from money.skill_rows."""
    r = row["_rate"]
    cph = 3_600_000 / r["cycle_ms"] if r["cycle_ms"] else 0
    made = {}
    for item, _, _, q in r["outputs"]:
        made[item] = made.get(item, 0) + q * cph
    income = [_line(_name(gd, i), "sell", q, _sell(gd, i)) for i, q in made.items()]
    if r.get("coins_per_cycle"):
        income.append(_line("GP stolen" if r["skill"] == "Thieving" else "GP paid to you", "coins",
                            r["coins_per_cycle"] * cph, 1))
    costs = [_line(f"{_name(gd, i)} (ingredient)", "use", q * cph, _sell(gd, i)) for i, q in r["inputs"]]
    costs += [_line(f"{_name(gd, i)} (bought from the shop)", "buy", per_hr, price)
              for i, per_hr, price in row.get("_bought") or []]
    notes = []
    # Anything the rates count that isn't listed as an output: Thieving's bonus
    # steals from other targets in the same area (mostly their GP)
    listed = sum(x["gp_hr"] for x in income) - sum(x["gp_hr"] for x in costs if x["kind"] == "use")
    extra = r["gp_hr"] - listed
    if extra > 1:
        income.append(_line("Bonus steals from other targets in the area", "coins", extra, 1))
        notes.append("Thieving: some bonuses let you also steal from the other targets in the same area.")
    if r["inputs"]:
        notes.append("Ingredients count at what you could have sold them for: the GP you give up by using them.")
    return _finish(income, costs, notes)


def _food_line(gd, food, taken_hr):
    if not food or not taken_hr:
        return []
    return [_line(f"{_name(gd, food['food'])} (food eaten)", "food", taken_hr / food["heal"],
                  _sell(gd, food["food"]))]


def combat(gd, cd, row, food):
    """An enemy row: drops and coins per kill x kills/hr, minus food."""
    e = row["_enemy"]
    items, coins, _ = cb.loot_per_kill(cd, gd, e["enemy"])
    k = e["kills_hr"]
    income, notes = [], []
    for i, q in items.items():
        each = cb.chest_value(gd, i)
        what = _name(gd, i)
        if each != _sell(gd, i):
            what += " (opened: average contents)"
            notes.append(f"{_name(gd, i)} counts at the average value of what's inside "
                         f"({each:,.0f} GP), not its own sell price.")
        income.append(_line(what, "sell", q * k, each))
    if coins:
        income.append(_line("GP dropped", "coins", coins * k, 1))
    notes.append(f"Based on {k:,.0f} kills per hour with your gear.")
    return _finish(income, _food_line(gd, food, e.get("taken_hr")), notes)


def dungeon(gd, row, food):
    """A dungeon row: end-of-run rewards x runs/hr, minus food."""
    d = row["_dungeon"]
    runs = d.get("runs_hr") or 0
    income = []
    for i, q in (d.get("rewards") or {}).items():
        each = cb.chest_value(gd, i)
        income.append(_line(_name(gd, i) + (" (opened: average contents)" if each != _sell(gd, i) else ""),
                            "sell", q * runs, each))
    if d.get("coins"):
        income.append(_line("GP reward", "coins", d["coins"] * runs, 1))
    notes = ["Enemies inside dungeons don't drop loot: everything comes from the rewards at the end.",
             f"Based on {runs:.1f} runs per hour."]
    return _finish(income, _food_line(gd, food, row.get("_taken_hr")), notes)


def chain(gd, row):
    """A crafting chain row: sells the finished items, per hour of the whole chain."""
    c = row["_chain"]
    tot, hrs = c["totals"], c["totals"]["hours"]
    income = [_line(_name(gd, c["item"]), "sell", c["qty"] / hrs, _sell(gd, c["item"]))]
    costs = []
    extra_note = ""
    if tot["coins"] < 0:
        costs.append(_line("Shop purchases along the way", "buy", 1, -tot["coins"] / hrs))
    elif tot["coins"] > 0:
        # the ranking leaves this out to stay on the safe side, so the breakdown does too
        extra_note = (f"Some steps also pay about {tot['coins'] / hrs:,.0f} GP/hr along the way. That isn't "
                      "counted above, so the real figure is a bit better.")
    # time per step, so you can see where the hours go
    steps = [s for s in c["steps"] if s["source"] and s["hours"] > 0]
    split = ", ".join(f"{_name(gd, s['item'])} {s['hours'] / hrs:.0%}" for s in
                      sorted(steps, key=lambda s: -s["hours"])[:4])
    notes = [f"You gather and make every ingredient yourself: {c['qty']} {_name(gd, c['item'])} take "
             f"{hrs:.1f} hrs of your time in total.",
             f"Where the time goes: {split}." if split else "", extra_note]
    return _finish(income, costs, [n for n in notes if n])


def explain(gd, cd, row, food):
    """Breakdown for any Money making row (None if we can't explain it)."""
    try:
        if "_rate" in row:
            return skill(gd, row)
        if "_enemy" in row:
            return combat(gd, cd, row, food)
        if "_dungeon" in row:
            return dungeon(gd, row, food)
        if "_chain" in row:
            return chain(gd, row)
    except Exception:          # noqa: BLE001 - an odd row shouldn't break the page
        return None
    return None


def summary(bd):
    """One line for the table: what the money mostly is."""
    if not bd or not bd["income"]:
        return ""
    coins = sum(x["share"] for x in bd["income"] if x["kind"] == "coins")
    sold = [x for x in bd["income"] if x["kind"] != "coins"]
    parts = []
    if sold:
        top = sold[0]["what"].replace(" (opened: average contents)", "")
        more = f" + {len(sold) - 1} more" if len(sold) > 1 else ""
        parts.append(f"Selling {top}{more} {1 - coins:.0%}")
    if coins >= 0.005:
        parts.append(f"GP dropped/paid {coins:.0%}")
    costs = bd["costs"]
    if costs:
        parts.append(f"minus {', '.join(c['kind'] if c['kind'] != 'use' else 'ingredients' for c in costs[:2])}")
    return " · ".join(parts)
