"""
shop_plan.py - every shop upgrade you haven't bought: what it costs in items
and GP, what it actually does to your rates, and the total shopping list.

  Upgrades = shop purchases with a buy limit that give a bonus or unlock
  rather than items (Firemaking fire pits, Crafting stations, Sprinklers...).

  Worth: the upgrade is added to a copy of your save and that skill's rates
  are worked out again; the change in your best XP/hr and GP/hr is the gain.
  (So tool tiers like axes, which work through the game's own mechanics, are
  rated too. If nothing changes, it's "not rated".)

  Effort: hours to make the items it costs from scratch (the Item finder's
  chain maths) + hours to earn the GP at your best GP/hr.
  Value: % XP gained per hour of effort.
"""
import copy

from planner.bonus_engine import check_requirements, personal_rates
from planner.levelling import InputCost


def _best(rows, key):
    ok = [r for r in rows if r["can_do"] and not r["has_limited_input"] and r[key] > 0]
    return max((r[key] for r in ok), default=0.0)


def upgrades(gd, profile, provides, costs, sources, rates, limited=None, farm_setup=None, rank_overrides=None):
    """[{id, name, skill, category, gives, gp, items [(item, qty)], status,
    needs, xp_pct, gp_pct, effort_hrs, value, gp_gain, cost_value, payback_hrs, ...}]
    for every upgrade not bought. payback_hrs = cost (GP + items at sell price) / GP/hr it adds."""
    gives_items = {p["purchase_id"] for p in provides}
    shop_q = {p: q for p, q in ((profile or {}).get("shop") or {}).items()}
    bank = (profile or {}).get("bank", {})
    wallet = (profile or {}).get("wallet", {}).get("GoldPieces", 0)
    subs = gd.combat.get("ShopSub") or {}
    reqs_all = gd.combat.get("ShopReqs") or {}
    cost_of = {}
    for c in costs:
        cost_of.setdefault(c["purchase_id"], []).append(c)
    bonus_of = {}
    for b in gd.bonuses:
        if b["source_type"] == "shop":
            bonus_of.setdefault(b["source_id"], []).append(b)
    skills = {r["skill"] for r in rates}
    gp_hr = _best(rates, "gp_hr")
    make = InputCost(gd, sources)

    from planner.db import connect
    con = connect()
    with con.cursor() as cur:
        cur.execute("SELECT purchase_id, name, subcategory, description, buy_limit FROM shop_purchase")
        purchases = cur.fetchall()
    con.close()

    base_cache = {}

    def base(skill):
        if skill not in base_cache:
            rows = [r for r in rates if r["skill"] == skill]
            base_cache[skill] = (_best(rows, "xp_hr"), _best(rows, "gp_hr"))
        return base_cache[skill]

    out = []
    for p in purchases:
        pid, name, sub, desc, limit = (p["purchase_id"], p["name"], p["subcategory"], p["description"],
                                       p["buy_limit"]) if isinstance(p, dict) else p
        if pid in gives_items or not limit:
            continue
        if shop_q.get(pid, 0) >= limit:
            continue                                            # already bought
        info = subs.get(sub) or {}
        category = info.get("CategoryName", sub or "")
        gp = sum(c["qty"] for c in cost_of.get(pid, []) if c["is_currency"] and c["cost_id"] == "GoldPieces")
        other_cur = [c for c in cost_of.get(pid, []) if c["is_currency"] and c["cost_id"] != "GoldPieces"]
        items = [(c["cost_id"], c["qty"]) for c in cost_of.get(pid, []) if not c["is_currency"]]

        # Status: requirements, then can you afford it
        status, needs = "buy", []
        if reqs_all.get(pid) and profile:
            st_, needs = check_requirements({"raw": {"Requirements": reqs_all[pid]}}, profile, gd, rank_overrides,
                                            short=True)
            if st_ != "ok":
                status = "locked"
        short_items = [(i, q - bank.get(i, 0)) for i, q in items if bank.get(i, 0) < q]
        if status == "buy" and (short_items or wallet < gp or other_cur):
            status = "almost"
        next_tier = not any("Shop:" in n or "Buy " in n for n in needs)

        # Effort: make the missing items yourself + earn the missing GP
        effort, unknown = 0.0, False
        for i, q in short_items:
            c = make.get(i)
            if c is None:
                unknown = True
            else:
                effort += q * c["hours"]
        effort += max(0, gp - wallet) / gp_hr if gp_hr else 0.0

        # Worth: what it does to your best XP/hr and GP/hr in its skill
        skill = category if category in skills else None
        xp_pct = gp_pct = None
        gp_before = gp_after = None
        if skill and profile:
            pv = copy.copy(profile)
            pv["shop"] = {**shop_q, pid: shop_q.get(pid, 0) + 1}
            rows = personal_rates(gd, pv, rank_overrides, only_skill=skill, limited=limited, farm_setup=farm_setup)
            bx, bg = base(skill)
            nx, ng = _best(rows, "xp_hr"), _best(rows, "gp_hr")
            xp_pct = (nx - bx) / bx if bx else None
            gp_pct = (ng - bg) / bg if bg else None
            gp_before, gp_after = bg, ng                       # best GP/hr in that skill, before and after
            if xp_pct is not None and abs(xp_pct) < 1e-6 and (gp_pct is None or abs(gp_pct) < 1e-6):
                xp_pct = gp_pct = None                          # changes nothing we can measure
        gives = "; ".join(_bonus_text(b) for b in bonus_of.get(pid, [])) or _first_line(desc)

        # Payback (for GP): what it costs in GP terms (the GP plus the items at their sell
        # price, since selling them is what you give up), divided by the GP/hr it adds.
        # Not for upgrades paid in tokens etc. (no GP price to pay back).
        cost_value = gp + sum(q * ((gd.items.get(i) or {}).get("sell_gp") or 0) for i, q in items)
        gp_gain = (gp_after - gp_before) if gp_before is not None and gp_after is not None else None
        payback_hrs = (cost_value / gp_gain if gp_gain and gp_gain > 0.5 and not other_cur else None)
        value = (xp_pct / effort if effort > 0 else xp_pct * 1000) if xp_pct and not unknown else None
        out.append({"id": pid, "name": name, "category": category, "sub": info.get("Name", sub), "skill": skill,
                    "gives": gives, "gp": gp, "items": items, "short": short_items, "status": status,
                    "needs": ", ".join(needs), "next_tier": next_tier, "xp_pct": xp_pct, "gp_pct": gp_pct,
                    "effort_hrs": None if unknown else effort, "value": value,
                    "gp_before": gp_before, "gp_after": gp_after, "gp_gain": gp_gain,
                    "cost_value": cost_value, "payback_hrs": payback_hrs,
                    "other_currency": ", ".join(f"{c['qty']:,} {c['cost_id']}" for c in other_cur)})
    return out


def made_by(sources, item):
    """The group an item goes in: the skill that makes it, or Combat drops,
    Chests, Shop, Quests. Uses the same best source as the Item finder."""
    from planner.sources import best_source
    src = best_source(sources.get(item, []), prefer_shop=True)
    if not src:
        return "Other"
    kind = src["kind"]
    if kind == "skill":
        return src.get("skill") or "Other"
    return {"enemy": "Combat drops", "dungeon": "Combat drops", "open": "Chests", "shop": "Shop",
            "quest": "Quests"}.get(kind, "Other")


def shopping_list(gd, ups, profile, sources):
    """Total items (and GP) for a set of upgrades: needed, have, still to make,
    and the hours to make the rest from scratch (with the skills that levels),
    plus the group it belongs to (made_by) and which upgrade sections need it."""
    bank = (profile or {}).get("bank", {})
    need, used_for = {}, {}
    for u in ups:
        for i, q in u["items"]:
            need[i] = need.get(i, 0) + q
            used_for.setdefault(i, {})
            used_for[i][u["category"]] = used_for[i].get(u["category"], 0) + q
    make = InputCost(gd, sources)
    rows = []
    for i, q in need.items():
        left = max(0, q - bank.get(i, 0))
        c = make.get(i) if left else None
        rows.append({"item": i, "name": (gd.items.get(i) or {}).get("name", i), "need": q, "have": bank.get(i, 0),
                     "left": left, "hours": left * c["hours"] if c else (0.0 if not left else None),
                     "skills": ", ".join(sorted(c["xp"])) if c else "",
                     "made_by": made_by(sources, i), "used_for": used_for[i]})
    gp_need = sum(u["gp"] for u in ups)
    return sorted(rows, key=lambda r: -(r["hours"] or 0)), gp_need


def _first_line(desc):
    import re
    if not desc:
        return ""
    text = re.sub(r"\[/?[a-z]+(=[^\]]*)?\]", "", desc)
    return text.split(". ")[0][:140]


def _bonus_text(b):
    v, n = b["value"], b["stat_name"] or b.get("stat_group") or ""
    pct = "Chance" in n or "Percent" in n or ("Interval" not in n and abs(v) < 1)
    val = (f"{v * 100:+.3f}".rstrip("0").rstrip(".") + "%") if pct else f"{v:+g}"
    import re
    nice = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n.replace("Flat", "").replace("Percent", "").replace("Increased", ""))
    where = b["ctx_skill"] or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", (b["stats_type"] or "").replace("Action", ""))
    return f"{val} {nice.strip()} ({where})"
