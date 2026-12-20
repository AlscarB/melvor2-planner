"""
upgrades.py - bank upgrades that make money.

An item upgrade (ItemUpgrade in the game data) turns items into a better
item, instantly, in the bank: e.g. 100 Amulet of Ranged -> 1 Elite Amulet of
Ranged, or a chest key's two halves -> the full key. If what comes out sells
for more than what goes in, it's free money.

    GP per upgrade = sell value of what you get
                     - sell value of the items you put in
                     - any currency cost (GP)
"""


def upgrade_rows(gd, profile, rank_overrides=None):
    """Every profitable upgrade: what goes in and out, GP per upgrade, whether
    you've met its requirements, how many your bank can do now, and the total."""
    from planner.bonus_engine import check_requirements
    bank = (profile or {}).get("bank", {})
    gp_now = (profile or {}).get("wallet", {}).get("GoldPieces", 0)
    sell = lambda i: (gd.items.get(i) or {}).get("sell_gp", 0)            # noqa: E731
    name = lambda i: (gd.items.get(i) or {}).get("name", i)               # noqa: E731
    rows = []
    for uid, u in (gd.combat.get("ItemUpgrade") or {}).items():
        out_value = sell(u["Item"]) * u["Qty"]
        in_value = sum(sell(i) * q for i, q in u["Items"])
        gp_cost = sum(q for c, q in u["Currencies"] if c == "GoldPieces")
        other_currency = [c for c, _ in u["Currencies"] if c != "GoldPieces"]
        profit = out_value - in_value - gp_cost
        if profit <= 0 or other_currency:
            continue
        allowed, why = True, []
        if u["Requirements"] and profile:
            status, why = check_requirements({"raw": {"Requirements": u["Requirements"]}}, profile, gd,
                                             rank_overrides, short=True)
            allowed = status == "ok"
        can = min([int(bank.get(i, 0) // q) for i, q in u["Items"] if q > 0] or [0])
        if gp_cost:
            can = min(can, int(gp_now // gp_cost))
        rows.append({
            "id": uid, "item": u["Item"], "name": name(u["Item"]), "qty": u["Qty"],
            "inputs": [(i, q) for i, q in u["Items"]], "gp_cost": gp_cost,
            "profit": profit, "allowed": allowed, "needs": ", ".join(why),
            "can": can if allowed else 0, "total": profit * (can if allowed else 0),
            "missing": [i for i, q in u["Items"] if bank.get(i, 0) < q],
            "input_text": " + ".join(f"{q:,} {name(i)}" for i, q in u["Items"])
            + (f" + {gp_cost:,} GP" if gp_cost else ""),
        })
    return sorted(rows, key=lambda r: (-r["total"], -r["profit"]))
