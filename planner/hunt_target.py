"""
hunt_target.py - "how many catches, traps and how long for N of an item?"

Builds on one Hunting rate row from the bonus engine (planner/mechanics.py
hunting()), which already works out, per catch:
  - outputs: (item, kind, chance per catch, average amount per catch)
    kind is "primary" (normal products), "rare" (rare species extras) or
    "survey" (survey finds)
  - inputs:  the trap (after your preservation chance) then bait, if used.
    Trapless animals have no trap input.
  - cycle_ms: how long one catch takes on average

The luck part (how many catches until 9 in 10 players have N) is
planner/drop_time.tries_for.
"""
import math

from planner import drop_time as dt

KIND_WORDS = {"primary": "product", "rare": "rare species", "survey": "survey find"}


def item_options(rate):
    """[(item, kind, chance, avg_per_catch)] you can get from this animal,
    rarest first (those are what people hunt for)."""
    opts = [o for o in rate.get("outputs") or [] if o[2] > 0 and o[3] > 0]
    return sorted(opts, key=lambda o: o[2])


def _trap_and_bait(rate):
    """(trap (id, per catch) or None, bait (id, per catch) or None).
    mechanics.hunting adds the trap first, then bait; trapless animals only
    have bait (if any)."""
    inputs = list(rate.get("inputs") or [])
    trapless = "trapless" in (rate.get("note") or "")
    trap = None if trapless or not inputs else inputs.pop(0)
    bait = inputs[0] if inputs else None
    return trap, bait


def plan(rate, item, want, bank=None):
    """Everything for "I want `want` of `item` from this animal".

    Returns {catches_avg, catches_50, catches_90, hours_avg, hours_50, hours_90,
             chance, per_catch, per_success, successes, trap, bait} where trap and
    bait are {id, per_catch, avg, n90, have, short} (or None)."""
    bank = bank or {}
    out = next((o for o in rate.get("outputs") or [] if o[0] == item), None)
    if not out or want <= 0:
        return None
    _, kind, p, per_catch = out
    p = min(1.0, p)
    per_success = per_catch / p if p else 0           # average amount each time it drops
    successes = max(1, math.ceil(want / per_success)) if per_success else None

    if p >= 0.999:
        # Every catch gives some: the amount per catch varies a little (size
        # score) but there's no real luck, so all three are the same
        c_avg = c50 = c90 = math.ceil(want / per_catch)
    else:
        c_avg = want / per_catch
        c50 = dt.tries_for(p, successes, 0.5)
        c90 = dt.tries_for(p, successes, 0.9)

    hrs = lambda c: c * rate["cycle_ms"] / 3_600_000 if c is not None and rate.get("cycle_ms") else None

    def supply(entry):
        if not entry:
            return None
        sid, per = entry
        avg, n90 = math.ceil(c_avg * per), math.ceil((c90 or c_avg) * per)
        have = int(bank.get(sid, 0))
        return {"id": sid, "per_catch": per, "avg": avg, "n90": n90, "have": have,
                "short": max(0, avg - have), "short90": max(0, n90 - have)}

    trap, bait = _trap_and_bait(rate)
    return {"kind": kind, "chance": p, "per_catch": per_catch, "per_success": per_success,
            "successes": successes, "catches_avg": c_avg, "catches_50": c50, "catches_90": c90,
            "hours_avg": hrs(c_avg), "hours_50": hrs(c50), "hours_90": hrs(c90),
            "trap": supply(trap), "bait": supply(bait)}


def caught_from(rates, item, bank=None, want=1):
    """Every Hunting animal that gives `item`, with the plan for `want` of it,
    quickest first. For the Database item page and pins."""
    rows = []
    for r in rates or []:
        if r.get("skill") != "Hunting" or not r.get("cycle_ms"):
            continue
        if not any(o[0] == item and o[2] > 0 and o[3] > 0 for o in r.get("outputs") or []):
            continue
        pl = plan(r, item, want, bank)
        if pl:
            rows.append({"rate": r, "plan": pl})
    rows.sort(key=lambda x: (not x["rate"]["can_do"], x["plan"]["hours_avg"] or 1e18))
    return rows
