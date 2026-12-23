"""
money.py - every way to make GP, ranked, for the Money making page.

Three kinds of money:
  active    things you do: skill actions, enemies, dungeons, and crafting
            chains (gather everything yourself, then sell the finished item)
  passive   things that run on their own while you do something else:
            farming plots, the grain mill and your ranch
  combo     your best active method + all your passive income together

Two ways to count (the "Count my bank" switch):
  sustainable (default)  Crafting is only counted as a full chain from
                         gathering, so the GP/hr is what you'd keep making
                         forever. Crafting from items you already own isn't
                         listed (it's one-off money).
  use my bank            Crafting actions are listed on their own: sell what
                         you make minus what the ingredients would sell for.

All prices are the game's own sell prices (there's no player market).
"""
from planner.sources import build_chain, best_source, shop_gp_each

MS_HR = 3_600_000

PASSIVE_SKILLS = {"Farming", "Ranching"}          # plus the grain mill (a Farming action)


def _is_passive(r):
    return r["skill"] in PASSIVE_SKILLS


def _strip(x):
    return x.split(":", 1)[1] if x and ":" in x else x


def _trigger_fits(trig, raw):
    """Does a toolbelt item's ConsumesOn trigger fire on this action?
    Each optional field (Recipe, Category, RecipeType...) must match if set."""
    d = trig.get("Data") or {}
    if d.get("Recipe") and _strip(d["Recipe"]) != raw["Id"]:
        return False
    if d.get("Category") and _strip(d["Category"]) != _strip(raw.get("Category")):
        return False
    if d.get("RecipeType") and _strip(d["RecipeType"]) != _strip(raw.get("RecipeType")):
        return False
    return True


def used_up_tools(gd, action_raw, rate_row):
    """Toolbelt items this action NEEDS and uses up: e.g. Golden Fallen Star
    eats a Golden Starfall Sightings Log on every hit, chests eat a Lockpick
    per attempt. Returns [(item_id, uses_per_hour)].
    Only required items count (optional potions etc. are already bonuses).
    For "either A or B" requirements the first one is used (e.g. Lockpick
    rather than the one-off chest key)."""
    uses = (gd.combat.get("ToolbeltUse") or {})
    reqs = (action_raw.get("Requirements") or []) + (action_raw.get("AccessRequirements") or [])
    out = []
    for q in reqs:
        if q.get("Type") != "MelvorBase:ToolbeltItemEquipped" or (q.get("Data") or {}).get("IsOr"):
            continue
        item = _strip(q["Data"]["Item"])
        info = uses.get(item)
        if not info:
            continue                                  # needed but never used up (an axe, gloves)
        fits = [t for t in info["ConsumesOn"] if _trigger_fits(t, action_raw)]
        if not fits or not rate_row["cycle_ms"]:
            continue
        chance = fits[0]["Data"].get("Chance")
        chance = 1.0 if chance is None else chance
        # Mining triggers fire per HIT; everything else once per action
        per_cycle = rate_row["extra"].get("hits_per_ore", 1) if fits[0]["Type"].endswith("MiningMineRock") else 1
        out.append((item, per_cycle * chance * MS_HR / rate_row["cycle_ms"]))
    return out


def _stock(profile, item):
    """How many of an item you have: on your toolbelts + in the bank."""
    if not profile:
        return 0
    n = profile.get("bank", {}).get(item, 0)
    for slots in (profile.get("toolbelt") or {}).values():
        for v in slots.values():
            if v.get("item") == item and v.get("qty", 0) > 0:
                n += v["qty"]
    return n


def skill_rows(gd, rates, sources, profile=None, can_do_only=True, use_bank=False):
    """Active skill actions that make money.
    Sustainable: only actions with no ingredients (gathering, Thieving...).
    Use my bank: crafting actions too (their GP/hr is already output minus inputs).
    Actions that use up a toolbelt item: if the shop sells it for GP, its cost
    comes off the GP/hr. If not (Sightings Logs only drop from random events,
    Lockpicks from pickpocketing) the row is marked `limited` with how long
    your stock lasts, because it isn't income you can keep up forever."""
    raws = {a["action_id"]: a["raw"] for a in gd.actions}
    out = []
    for r in rates:
        if _is_passive(r) or (can_do_only and not r["can_do"]) or r["gp_hr"] <= 0:
            continue
        if r["inputs"] and not use_bank:
            continue
        gp, notes, limited, lasts = r["gp_hr"], [], False, None
        bought = []                                   # (item, per hour, price each) bought from the shop
        if r["inputs"]:
            notes.append("uses ingredients from your bank")
        for item, per_hr in used_up_tools(gd, raws.get(r["action_id"]) or {}, r):
            name = (gd.items.get(item) or {}).get("name", item)
            price = min((shop_gp_each(s) for s in sources.get(item, [])
                         if shop_gp_each(s) is not None and s["can_do"]), default=None)
            if price is not None:
                gp -= per_hr * price
                bought.append((item, per_hr, price))
                notes.append(f"buys ~{per_hr:,.0f} {name}/hr from the shop")
                continue
            limited = True
            have = _stock(profile, item)
            hrs = have / per_hr if per_hr else 0
            lasts = hrs if lasts is None else min(lasts, hrs)
            top = best_source(sources.get(item, []), prefer_shop=False)
            where = f" (more from {top['name']})" if top and top["kind"] in ("skill", "enemy") else ""
            notes.append(f"uses ~{per_hr:,.0f} {name}/hr: your {have:,} last {hrs:.1f} hrs{where}")
        if gp <= 0:
            continue
        out.append({"method": r["name"], "type": "Skill", "detail": r["skill"], "gp_hr": round(gp),
                    "xp_hr": r["xp_hr"], "xp_skill": r["skill"], "needs": ", ".join(r["missing_short"]),
                    "can_do": r["can_do"], "link": ("action", r["action_id"]),
                    "limited": limited, "lasts_hrs": lasts, "note": "; ".join(notes),
                    "_rate": r, "_bought": bought})            # for planner/money_explain.py
    return out


def combat_rows(enemies, dungeons, can_do_only=True, risk=("Safe",), food=None, sell=None):
    """Enemies and dungeons: loot sold + coins per hour, MINUS the food you'd
    eat (at its sell price), like the Combat page's Net GP/hr.
    food = combat.food_plan(..., 1.0) (which food, how much it heals);
    sell = item -> sell price."""
    out = []

    def food_gp_hr(taken_hr):
        if not food or not taken_hr or not sell:
            return 0.0
        return taken_hr / food["heal"] * sell(food["food"])

    for e in enemies or []:
        if (can_do_only and not e["unlocked"]) or e["danger"] not in risk or not e["gp_hr"]:
            continue
        net = e["gp_hr"] - food_gp_hr(e.get("taken_hr"))
        if net <= 0:
            continue
        out.append({"method": e["name"], "type": "Combat", "detail": e["area"], "gp_hr": net, "_enemy": e,
                    "xp_hr": e["combat_xp_hr"], "xp_skill": "Combat", "needs": "" if e["unlocked"] else "Area locked",
                    "can_do": e["unlocked"], "link": ("enemy", e["enemy"]),
                    "note": f"{e['danger']}" + (f", takes ~{e['taken_hr']:,.0f} HP/hr" if e.get("taken_hr") else "")})
    for d in dungeons or []:
        if (can_do_only and not d["unlocked"]) or d["worst"] not in risk or not d["gp_hr"]:
            continue
        taken_hr = (d.get("taken_per_run") or 0) * (d.get("runs_hr") or 0)
        net = d["gp_hr"] - food_gp_hr(taken_hr)
        if net <= 0:
            continue
        out.append({"method": d["name"], "type": "Dungeon", "detail": f"{d['run_min']:.1f} min a run",
                    "gp_hr": net, "_dungeon": d, "_taken_hr": taken_hr, "xp_hr": d["combat_xp_hr"], "xp_skill": "Combat",
                    "needs": ", ".join(d["blocked_by"]), "can_do": d["unlocked"],
                    "link": ("dungeon", d["dungeon"]),
                    "note": d["worst"] + (f", takes ~{d['taken_per_run'] * d['runs_hr']:,.0f} HP/hr"
                                          if d.get("taken_per_run") and d.get("runs_hr") else "")})
    return out


def chain_rows(gd, sources, can_do_only=True, qty=100):
    """Crafted items made from scratch: GP per hour of ACTIVE time for the
    whole chain (gathering every ingredient yourself), selling the result.
    Only items whose best route is crafting (anything gathered directly is
    already a skill row). Waiting time (farming, the mill) isn't active time,
    so chains that need it are flagged."""
    out = []
    for item, srcs in sources.items():
        top = best_source(srcs, prefer_shop=True)
        if not top or top["kind"] != "skill" or not top["inputs"] or top["timer"]:
            continue
        ch = build_chain(gd, sources, item, qty, None, None, use_bank=False, prefer_shop=True)
        tot = ch["totals"]
        if tot["hours"] <= 0:
            continue
        blocked = [s for s in ch["steps"] if s["source"] and not s["source"]["can_do"]]
        unknown = [s for s in ch["steps"] if s["need"] > 1e-9 and (s["source"] is None
                                                                  or s["note"].startswith("No rate"))]
        if unknown or (can_do_only and blocked):
            continue
        gain = tot["made_value"] + min(0.0, tot["coins"])     # shop costs come off
        gp_hr = gain / tot["hours"]
        if gp_hr <= 0:
            continue
        # The skills involved, leaves first: "Mining → Smithing"
        skills = []
        for s in reversed(ch["steps"]):
            sk = s["source"] and (s["source"].get("skill") or s["source"]["kind"].capitalize())
            if sk and sk not in skills:
                skills.append(sk)
        waits = [g["harvests"] * g["hours_each"] for g in tot["harvests"].values()]
        note = f"also waits {max(waits):.1f} hrs growing (per {qty})" if waits else ""
        out.append({"method": (gd.items.get(item) or {}).get("name", item), "type": "Chain",
                    "detail": " → ".join(skills), "gp_hr": round(gp_hr),
                    "xp_hr": round(sum(tot["xp"].values()) / tot["hours"]),
                    "xp_skill": ", ".join(tot["xp"]), "needs": ", ".join(s["source"]["name"] + " locked"
                                                                       for s in blocked),
                    "can_do": not blocked, "link": ("item", item), "note": note,
                    "_chain": {"item": item, "qty": qty, "totals": tot, "steps": ch["steps"]}})
    return out


def plot_counts(gd):
    """Plots per plot type in the game, and how many are free (no cost)."""
    total, free = {}, {}
    for p in (gd.combat.get("FarmingPlot") or {}).values():
        cat = _strip(p["Category"])
        total[cat] = total.get(cat, 0) + 1
        costs = p.get("Costs") or {}
        if not (costs.get("Items") or costs.get("Currencies")):
            free[cat] = free.get(cat, 0) + 1
    return total, free


def passive_rows(rates, ranch=None):
    """Farming (per plot, per hour of real time), the grain mill, the ranch."""
    farm, mill = [], []
    for r in rates:
        if r["skill"] != "Farming" or not r["can_do"]:
            continue
        row = {"method": r["name"], "gp_hr": r["gp_hr"], "xp_hr": r["xp_hr"],
               "grow_hrs": r["cycle_ms"] / 3_600_000, "category": r["category"], "link": ("action", r["action_id"])}
        (mill if r["action_id"].startswith("GrainMillRecipe") else farm).append(row)
    # Best crop per plot type (Allotments, Herbs, Trees...)
    best_farm = {}
    for f in farm:
        if f["gp_hr"] > best_farm.get(f["category"], {"gp_hr": float("-inf")})["gp_hr"]:
            best_farm[f["category"]] = f
    best_mill = max(mill, key=lambda m: m["gp_hr"], default=None)
    ranch_gp = (ranch or {}).get("totals", {}).get("gp_hr") if ranch else None
    return {"farm": sorted(farm, key=lambda f: -f["gp_hr"]), "best_farm": best_farm,
            "mill": sorted(mill, key=lambda m: -m["gp_hr"]), "best_mill": best_mill, "ranch_gp_hr": ranch_gp}


def combo(best_active, passive, plots):
    """Best active method + every passive source at once.
    plots: {plot type: how many you have}. Each plot type grows its best crop."""
    farm = sum(max(0, f["gp_hr"]) * plots.get(cat, 0) for cat, f in passive["best_farm"].items()
              )
    mill = max(0, passive["best_mill"]["gp_hr"]) if passive["best_mill"] else 0
    ranch = max(0, passive["ranch_gp_hr"] or 0)
    active = best_active["gp_hr"] if best_active else 0
    return {"active": active, "farm": farm, "mill": mill, "ranch": ranch,
            "total": active + farm + mill + ranch}
