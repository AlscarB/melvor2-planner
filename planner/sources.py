"""
sources.py - every way to get an item, and how to make one from scratch.

Two jobs:
  1. all_sources()  For every item: each place it comes from, with how many
                    you get per hour at YOUR rates. Sources are:
                      skill      any skill action (gathering, crafting, Thieving,
                                 Agility obstacles, Hunting...) - from the rates
                                 the Skill rates page already works out
                      enemy      drops, using your kills/hr from combat.py
                      dungeon    end-of-run rewards
                      open       inside a chest or other openable item (its rate
                                 = your best way of getting that chest)
                      shop       bought, with the cost
                      quest      a one-off reward
                    (The game has rare-event drops too, but this version
                    of the game data has none.)
  2. build_chain()  "How do I make N of this?" Picks a source for the item,
                    then for each ingredient that source needs, and so on,
                    down to things you gather. Takes your bank off at each
                    step, and adds up hours, XP per skill and GP.
"""
import math

from planner.mechanics import strip

# Kinds of source that can be repeated as often as you like (a quest can't)
REPEATABLE = {"skill", "enemy", "dungeon", "open", "shop"}
KIND_LABEL = {"skill": "Skill", "enemy": "Enemy", "dungeon": "Dungeon", "open": "Open",
              "shop": "Shop", "quest": "Quest"}


def _openable_raw(gd, item_id):
    """The Openable block of an item (dungeon chests, bird nests...), or None."""
    raw = gd.combat.get("Openable", {}).get(item_id) or gd.combat.get("Equipment", {}).get(item_id)
    return ((raw or {}).get("Capabilities") or {}).get("MelvorBase:Openable")


def openable_contents(gd, item_id):
    """What one opening gives on average: {item: qty}.
    One weighted roll on the drop table + every always-drop."""
    op = _openable_raw(gd, item_id)
    if not op:
        return {}
    out = {}
    table = op.get("DropTable") or []
    tw = sum(e["Weight"] for e in table) or 1
    for e in table:
        i = strip(e["Item"])
        out[i] = out.get(i, 0) + e["Weight"] / tw * _avg(e)
    for e in op.get("AlwaysDrops") or []:
        i = strip(e["Item"])
        out[i] = out.get(i, 0) + _avg(e)
    return out


def _avg(e):
    """Average quantity of a drop entry (some have Quantity, some Min/Max)."""
    if "Quantity" in e:
        return e["Quantity"]
    return (e.get("MinQuantity", 1) + e.get("MaxQuantity", 1)) / 2


def _drop_chances(drops):
    """Chance per kill of getting at least one of each item, for the table
    (the per-hour number uses the average quantity instead)."""
    out = {}
    for d in drops.get("FixedItems") or []:
        out[strip(d["Item"])] = 1.0
    for table in drops.get("ItemTables") or []:
        tw = sum(e["Weight"] for e in table["Table"]) or 1
        for e in table["Table"]:
            i = strip(e["Item"])
            p = table["Chance"] * e["Weight"] / tw
            out[i] = 1 - (1 - out.get(i, 0)) * (1 - p)
    return out


# ---------------------------------------------------------------------
# 1. Every source of every item
# ---------------------------------------------------------------------

def all_sources(gd, rates, shop_rows=(), quest_rows=(), enemy_rows=None, dungeon_rows=None, cd=None):
    """{item_id: [source, ...]}. Each source is a dict:
        kind, key, name, detail, per_hr (None = no rate known), chance,
        can_do, needs (short text), xp_hr, gp_hr, and for the chain
        builder: per_cycle (items per action/kill/run/open), cycle_ms,
        inputs [(item, qty per cycle)], xp {skill: per cycle}, coins (per cycle),
        timer (True = Farming: waits in real time, not your active time).
    rates:        rows from bonus_engine.personal_rates
    enemy_rows:   rows from combat.enemy_table (None = no save / no weapon)
    dungeon_rows: rows from combat.dungeon_table"""
    src = {}

    def add(item, s):
        src.setdefault(item, []).append(s)

    # ---- Skills -----------------------------------------------------
    for r in rates:
        if not r["cycle_ms"]:
            continue
        per_hr = 3_600_000 / r["cycle_ms"]
        farming = r["skill"] == "Farming"
        for item, kind, chance, qty in r["outputs"]:
            if qty <= 0:
                continue
            add(item, {
                "kind": "skill", "key": f"skill:{r['action_id']}", "name": r["name"],
                "skill": "Grain mill" if r["action_id"].startswith("GrainMillRecipe") else r["skill"],
                "detail": r["skill"] + ("" if kind in ("primary", "product") else f" ({kind.replace('_', ' ')})"),
                # Farming: per hour of waiting is meaningless, show per harvest instead
                "per_hr": None if farming else qty * per_hr,
                "per_harvest": qty if farming else None,
                "chance": chance, "can_do": r["can_do"], "needs": ", ".join(r["missing_short"]),
                "xp_hr": None if farming else r["xp_hr"], "gp_hr": None if farming else r["gp_hr"],
                "per_cycle": qty, "cycle_ms": r["cycle_ms"], "inputs": r["inputs"],
                "xp": {r["skill"]: r["xp_per_cycle"]}, "coins": r["coins_per_cycle"],
                "timer": farming, "icon": (r["name"], r["skill"]),
            })

    # ---- Enemies ----------------------------------------------------
    if cd is not None:
        by_enemy = {r["enemy"]: r for r in (enemy_rows or [])}
        for eid, e in cd.enemies.items():
            if eid not in cd.enemy_areas:
                continue                                  # dungeon / quest-only enemies
            drops = e.get("Drops") or {}
            chances = _drop_chances(drops)
            from planner.combat import loot_per_kill, display
            items, _, _ = loot_per_kill(cd, gd, eid)
            row = by_enemy.get(eid)
            for item, per_kill in items.items():
                kills_hr = row["kills_hr"] if row else None
                add(item, {
                    "kind": "enemy", "key": f"enemy:{eid}", "name": display(e),
                    "detail": (row["area"] if row else display(cd.areas[cd.enemy_areas[eid][0]])),
                    "per_hr": per_kill * kills_hr if kills_hr else None,
                    "chance": chances.get(item), "danger": row["danger"] if row else None,
                    "can_do": bool(row and row["unlocked"] and row["danger"] != "Too risky"),
                    "needs": "" if row and row["unlocked"] else ("Area locked" if row else ""),
                    "xp_hr": row["combat_xp_hr"] if row else None, "gp_hr": row["gp_hr"] if row else None,
                    "per_cycle": per_kill,
                    "cycle_ms": 3_600_000 / kills_hr if kills_hr else None,
                    "inputs": [], "coins": row["coins_per_kill"] if row else 0,
                    "xp": {k: v / kills_hr for k, v in row["xp_hr"].items()} if kills_hr else {},
                    "timer": False, "icon": (display(e), "Combat"),
                })

    # ---- Dungeons ---------------------------------------------------
    for d in dungeon_rows or []:
        for item, qty in d["rewards"].items():
            runs = d["runs_hr"]
            add(item, {
                "kind": "dungeon", "key": f"dungeon:{d['dungeon']}", "name": d["name"],
                "detail": f"{d['run_min']:.1f} min a run" if d["run_min"] else "Dungeon",
                "per_hr": qty * runs if runs else None, "chance": min(1.0, qty),
                "danger": d["worst"],
                "can_do": d["unlocked"] and d["worst"] != "Too risky" and bool(runs),
                "needs": ", ".join(d["blocked_by"]),
                "xp_hr": d["combat_xp_hr"], "gp_hr": d["gp_hr"],
                "per_cycle": qty, "cycle_ms": 3_600_000 / runs if runs else None,
                "inputs": [], "coins": d["coins"], "xp": {}, "timer": False,
                "icon": (d["name"], "Combat"),
            })

    # ---- Shop and quests ---------------------------------------------
    for s in shop_rows:
        add(s["item_id"], {
            "kind": "shop", "key": f"shop:{s['purchase_id']}", "name": s["name"],
            "detail": s["cost_text"], "per_hr": None, "chance": None,
            "can_do": s.get("can_afford", True) and s.get("allowed", True),
            "needs": s.get("locked_by") if not s.get("allowed", True)
            else ("" if s.get("can_afford", True) else "Can't afford"),
            "xp_hr": None, "gp_hr": None,
            "per_cycle": s["qty"], "cycle_ms": 0, "inputs": s["item_costs"], "coins": -s["gp_cost"],
            "xp": {}, "timer": False, "limit": s.get("buy_limit"), "icon": (s["name"], None),
        })
    for q in quest_rows:
        add(q["item_id"], {
            "kind": "quest", "key": f"quest:{q['quest_id']}", "name": q["name"], "detail": "One-off reward",
            "per_hr": None, "chance": None, "can_do": True, "needs": "", "xp_hr": None, "gp_hr": None,
            "per_cycle": q["qty"], "cycle_ms": None, "inputs": [], "coins": 0, "xp": {}, "timer": False,
            "icon": (q["name"], None),
        })

    # ---- Inside chests (needs the rates above, so it goes last) --------
    best_rate = {i: max((s["per_hr"] for s in lst if s["per_hr"] and s["can_do"]), default=None)
                 for i, lst in src.items()}
    openables = set(gd.combat.get("Openable", {})) | {
        i for i, raw in gd.combat.get("Equipment", {}).items()
        if "MelvorBase:Openable" in ((raw or {}).get("Capabilities") or {})}
    for chest in openables:
        contents = openable_contents(gd, chest)
        op = _openable_raw(gd, chest)
        table = op.get("DropTable") or []
        tw = sum(e["Weight"] for e in table) or 1
        chance = {strip(e["Item"]): e["Weight"] / tw for e in table}
        chance.update({strip(e["Item"]): 1.0 for e in op.get("AlwaysDrops") or []})
        chest_name = (gd.items.get(chest) or {}).get("name", chest)
        chest_hr = best_rate.get(chest)
        for item, qty in contents.items():
            add(item, {
                "kind": "open", "key": f"open:{chest}", "name": chest_name,
                "detail": "Open it", "per_hr": qty * chest_hr if chest_hr else None,
                "chance": chance.get(item), "can_do": bool(chest_hr), "needs": "" if chest_hr else f"Get {chest_name}",
                "xp_hr": None, "gp_hr": None,
                "per_cycle": qty, "cycle_ms": 0, "inputs": [(chest, 1.0)], "coins": 0, "xp": {},
                "timer": False, "icon": (chest_name, None),
            })
    return src


def real_rate(s):
    """Items per hour for comparing sources. Farming plots and the grain
    mill run on their own, so for them it's per hour of real time (per plot)."""
    if s["per_hr"]:
        return s["per_hr"]
    if s["timer"] and s["cycle_ms"]:
        return s["per_cycle"] * 3_600_000 / s["cycle_ms"]
    return None


def shop_gp_each(s):
    """GP per item for a shop source that costs only GP (else None).
    Shop items with a buy limit (starter packs, upgrades) don't count."""
    if s["kind"] != "shop" or s["inputs"] or s.get("limit") or not s["per_cycle"]:
        return None
    return -s["coins"] / s["per_cycle"]


def best_source(sources, prefer_shop=True, exclude=()):
    """The default way to get an item:
      1. (prefer_shop) the cheapest shop buy that only costs GP and you can afford
      2. otherwise the fastest source you can use now (real_rate)
      3. otherwise one you can do with no rate, then anything at all."""
    ok = [s for s in sources if s["kind"] in REPEATABLE and s["key"] not in exclude]
    if prefer_shop:
        shop = [s for s in ok if s["can_do"] and shop_gp_each(s) is not None]
        if shop:
            return min(shop, key=shop_gp_each)
    timed = [s for s in ok if s["can_do"] and real_rate(s)]
    if timed:
        return max(timed, key=real_rate)
    doable = [s for s in ok if s["can_do"]]
    if doable:
        return doable[0]
    return ok[0] if ok else None


# ---------------------------------------------------------------------
# 2. Make N of an item from scratch
# ---------------------------------------------------------------------

def build_chain(gd, sources, item, qty, bank=None, choices=None, use_bank=True, prefer_shop=True):
    """The full tree for making `qty` of `item`.
    choices:  {item_id: source key} to force a route for an item
              (default = best_source).
    Returns {"steps": [...], "totals": {...}}. Each step:
        item, need (after your bank), have_used, source (dict or None),
        cycles (actions / kills / runs / opens), hours (active time),
        grow (Farming harvests needed, real time instead of active time),
        xp {skill: XP}, depth, note."""
    stock = dict(bank or {}) if use_bank else {}
    choices = choices or {}
    steps = []
    totals = {"hours": 0.0, "xp": {}, "coins": 0.0, "harvests": {}, "leaves": {}, "bank_used": {}}

    def visit(it, amount, depth, path):
        if amount <= 1e-9:
            return
        have = stock.get(it, 0)
        take = min(have, amount)
        if take:
            stock[it] = have - take
            if depth > 0:      # ingredients from your bank (not finished items)
                totals["bank_used"][it] = totals["bank_used"].get(it, 0) + take
        need = amount - take
        step = {"item": it, "asked": amount, "have_used": take, "need": need, "depth": depth,
                "source": None, "cycles": 0.0, "hours": 0.0, "grow": None, "xp": {}, "note": ""}
        steps.append(step)
        if need <= 1e-9:
            step["note"] = "In your bank"
            return
        if it in path:
            step["note"] = "Loop: this item needs itself further up, so stopped here"
            return
        options = sources.get(it, [])
        forced = choices.get(it)
        src = next((s for s in options if s["key"] == forced), None) if forced else None
        src = src or best_source(options, prefer_shop)
        if src is None:
            step["note"] = "No known source"
            totals["leaves"][it] = totals["leaves"].get(it, 0) + need
            return
        step["source"] = src
        step["options"] = options
        if not src["can_do"]:
            why = src["needs"] or (f"{src['danger']} for you" if src.get("danger") else "locked")
            step["note"] = f"No source you can use yet. Showing {src['name']} ({why})"
        cycles = need / src["per_cycle"] if src["per_cycle"] else math.inf
        step["cycles"] = cycles
        if src["timer"]:
            harvests = math.ceil(cycles - 1e-9)
            step["grow"] = {"harvests": harvests, "hours_each": src["cycle_ms"] / 3_600_000}
            totals["harvests"][it] = step["grow"]
        elif src["cycle_ms"] is None and src["kind"] not in ("shop", "open"):
            step["note"] = "No rate (no save loaded, or you can't fight it yet)"
        else:
            step["hours"] = cycles * (src["cycle_ms"] or 0) / 3_600_000
            totals["hours"] += step["hours"]
        for sk, x in src["xp"].items():
            step["xp"][sk] = x * cycles
            totals["xp"][sk] = totals["xp"].get(sk, 0) + x * cycles
        totals["coins"] += src["coins"] * cycles
        if not src["inputs"] and src["kind"] != "shop":
            # Something you gather/loot yourself (for "sell it raw instead?")
            totals["leaves"][it] = totals["leaves"].get(it, 0) + need
        for ing, q in src["inputs"]:
            visit(ing, q * cycles, depth + 1, path | {it})

    visit(item, qty, 0, frozenset())
    sell = lambda i: (gd.items.get(i) or {}).get("sell_gp") or 0  # noqa: E731
    # Only the ones you actually make (any already in your bank aren't new)
    totals["made"] = steps[0]["need"] if steps else 0
    totals["made_value"] = totals["made"] * sell(item)
    # What everything you'd use up would sell for as it is: the things you
    # gather yourself plus the ingredients taken from your bank
    totals["raw_value"] = sum(q * sell(i) for i, q in totals["leaves"].items()) + \
        sum(q * sell(i) for i, q in totals["bank_used"].items())
    return {"steps": steps, "totals": totals}


# ---------------------------------------------------------------------
# Shop rows (from the database tables) in the shape all_sources wants
# ---------------------------------------------------------------------

def shop_rows(provides, costs, gd, profile=None):
    """provides: [{purchase_id, name, buy_limit, item_id, qty}]
    costs:    [{purchase_id, cost_id, is_currency, qty}]
    Adds the cost as text, the items it costs (for the chain builder),
    the GP part, whether you can afford one right now, and whether you've
    met its requirements (e.g. Basic Snares need the Skilled Hunter guild rank)."""
    from planner.bonus_engine import check_requirements
    by_pid = {}
    for c in costs:
        by_pid.setdefault(c["purchase_id"], []).append(c)
    bank = (profile or {}).get("bank", {})
    wallet = (profile or {}).get("wallet", {})
    out = []
    for p in provides:
        cs = by_pid.get(p["purchase_id"], [])
        parts, item_costs, gp_cost, afford = [], [], 0, True
        for c in cs:
            if c["is_currency"]:
                name = {"GoldPieces": "GP", "SlayerCoins": "Slayer coins"}.get(c["cost_id"], c["cost_id"])
                if c["cost_id"] == "GoldPieces":
                    gp_cost += c["qty"]
                if profile and wallet.get(c["cost_id"], 0) < c["qty"]:
                    afford = False
            else:
                name = (gd.items.get(c["cost_id"]) or {}).get("name", c["cost_id"])
                item_costs.append((c["cost_id"], c["qty"]))     # per purchase
                if profile and bank.get(c["cost_id"], 0) < c["qty"]:
                    afford = False
            parts.append(f"{c['qty']:,} {name}")
        reqs = (gd.combat.get("ShopReqs") or {}).get(p["purchase_id"])
        allowed, why = True, []
        if reqs and profile:
            status, why = check_requirements({"raw": {"Requirements": reqs}}, profile, gd, short=True)
            allowed = status == "ok"
        out.append({**p, "cost_text": "Costs " + ", ".join(parts) if parts else "Free",
                    "item_costs": item_costs, "gp_cost": gp_cost, "can_afford": afford,
                    "allowed": allowed, "locked_by": ", ".join(why)})
    return out
