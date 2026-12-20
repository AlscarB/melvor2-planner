"""
afk.py - the AFK plan: what to set running each time you walk away, so
each session sets up the next ("cut logs tonight, fletch them tomorrow").

How a session works (like the game):
  - one action, set and left for the session length
  - gathering runs the whole session
  - processing runs until the session ends or your materials run out
    (the game's "10h 50m until Salmon depleted"); after that it idles
  - what it makes goes into the bank for later sessions

How it picks a session (two-session look-ahead):
  For the best actions you can do, it simulates this session, then the best
  next session after it. A session scores its own levels, PLUS the extra
  levels the next session only gets because of what this one banked. That's
  what makes gather -> process chains appear (logs are worth cutting tonight
  because tomorrow's Fletching needs them), without giving credit to a weak
  session just because a good one happens to come after it.

Levels are counted as fractions (halfway to the next level = 0.5), so a
long session in a high skill still counts for something.

Shop items: if the shop sells an ingredient for GP (no buy limit) and you
have the GP, the plan can buy it before you leave, and says so.
"""
from planner.levelling import xp_for, level_of, _level_needs
from planner.sources import shop_gp_each

MS_HR = 3_600_000
OFFLINE_CAP_HRS = 24                     # base max offline time (OfflineProgressComponent.cs)
KEEP_PER_SKILL = 4                       # best actions per skill kept as options (speed)
TOP = 14                                 # sessions tried in full at each step (speed)


# Item display names for the story (set by plan(): needs the game data)
_NAME = {"f": lambda i: i}


def frac_level(xp):
    """Level with the progress to the next one as a fraction: 42.5 = halfway to 43."""
    lvl = level_of(xp)
    if lvl >= 99:
        return 99.0
    lo, hi = xp_for(lvl), xp_for(lvl + 1)
    return lvl + (xp - lo) / (hi - lo)


def options(rates, gd, sources, include):
    """Actions you could set running, with what they use and make per action.
    Each: skill, name, needs {skill: level}, hours (per action), xp (per
    action), inputs [(item, qty)], outputs {item: qty}, prices {item: GP}
    (shop price for inputs you could buy, if any)."""
    out = []
    for r in rates:
        sk = r["skill"]
        if sk not in include or r["has_limited_input"] or r.get("_used_up"):
            continue
        if not r["cycle_ms"] or r["xp_hr"] <= 0 or sk in ("Farming", "Ranching"):
            continue
        needs = _level_needs(r)
        if needs is None:
            continue
        hrs = r["cycle_ms"] / MS_HR
        prices = {}
        for item, _q in r["inputs"]:
            # Only shop items you're allowed to buy (guild rank etc.)
            p = min((shop_gp_each(s) for s in sources.get(item, []) if s["kind"] == "shop" and s["can_do"]
                     and shop_gp_each(s) is not None), default=None)
            if p is not None:
                prices[item] = p
        out.append({"skill": sk, "name": r["name"], "action_id": r["action_id"], "needs": needs,
                    "hours": hrs, "xp": r["xp_hr"] * hrs, "inputs": list(r["inputs"]),
                    "outputs": {o[0]: o[3] for o in r["outputs"] if o[3] > 0}, "prices": prices,
                    "level_req": r["level_req"] or 1})
    return out


def _usable(a, levels):
    return all(levels.get(s, 1) >= l for s, l in a["needs"].items())


def run(a, hours, xp, bank, gp):
    """Simulate one session of action a. Returns (actions done, hours busy,
    new xp dict, new bank, new gp, {item: bought}, stopped_by) or None if it
    can't run at all. Buys shop ingredients only if bank stock runs short."""
    n = hours / a["hours"]
    bought = {}
    stopped = None
    for item, qty in a["inputs"]:
        have = bank.get(item, 0)
        if a["prices"].get(item) is not None:
            afford = gp / a["prices"][item] if a["prices"][item] > 0 else float("inf")
            have += afford
        if qty > 0 and have / qty < n:
            n = have / qty
            stopped = item
    if n < 1:
        return None
    xp2 = dict(xp)
    xp2[a["skill"]] = xp2.get(a["skill"], 0) + n * a["xp"]
    bank2 = dict(bank)
    gp2 = gp
    for item, qty in a["inputs"]:
        want = n * qty
        from_bank = min(bank2.get(item, 0), want)
        bank2[item] = bank2.get(item, 0) - from_bank
        if want - from_bank > 1e-9:
            bought[item] = want - from_bank
            gp2 -= (want - from_bank) * a["prices"][item]
    for item, q in a["outputs"].items():
        bank2[item] = bank2.get(item, 0) + n * q
    return n, n * a["hours"], xp2, bank2, gp2, bought, stopped


def _gain(xp_before, xp_after):
    return sum(frac_level(xp_after[s]) - frac_level(xp_before.get(s, 0)) for s in xp_after)


def _prune(opts, levels, bank):
    """Keep the options worth simulating: per skill the fastest few you can
    do, plus every processing action you have (or could make) materials for."""
    usable = [a for a in opts if _usable(a, levels)]
    by_skill = {}
    for a in usable:
        by_skill.setdefault(a["skill"], []).append(a)
    keep = []
    for acts in by_skill.values():
        acts.sort(key=lambda a: -a["xp"] / a["hours"])
        keep += acts[:KEEP_PER_SKILL]
        keep += [a for a in acts[KEEP_PER_SKILL:] if a["inputs"]
                 and all(bank.get(i, 0) >= q or i in a["prices"] for i, q in a["inputs"])]
    return keep


def plan(opts, start_xp, bank, gp, session_hrs, sessions, gd=None):
    """The AFK plan: a list of sessions with the story for each."""
    if gd is not None:
        _NAME["f"] = lambda i: (gd.items.get(i) or {}).get("name", i)
    xp, bank = dict(start_xp), {k: v for k, v in (bank or {}).items() if v > 0}
    out = []
    for k in range(sessions):
        levels = {s: level_of(v) for s, v in xp.items()}
        # Every option on its own first (cheap), then the best TOP in full
        singles = []
        for a in _prune(opts, levels, bank):
            r1 = run(a, session_hrs, xp, bank, gp)
            if r1:
                singles.append((_gain(xp, r1[2]), a, r1))
        if not singles:
            break
        singles.sort(key=lambda t: -t[0])
        best = None
        for g1, a, r1 in singles[:TOP]:
            n, busy, xp1, bank1, gp1, bought, stopped = r1
            bonus, nxt = 0.0, None
            if k < sessions - 1:
                # Next session WITH what this one banked, vs WITHOUT it
                without = {i: q for i, q in bank1.items()}
                for i, q in a["outputs"].items():
                    without[i] = without.get(i, 0) - n * q
                with_b, nxt = _best_next(opts, xp1, bank1, gp1, session_hrs)
                without_b, _ = _best_next(opts, xp1, without, gp1, session_hrs)
                bonus = max(0.0, with_b - without_b)
            score = g1 + bonus
            if best is None or score > best[0]:
                best = (score, a, r1, nxt)
        _, a, (n, busy, xp1, bank1, gp1, bought, stopped), nxt = best
        out.append(_story(k + 1, a, n, busy, session_hrs, xp, xp1, bank, bank1, bought, stopped, nxt, opts))
        xp, bank, gp = xp1, bank1, gp1
    return {"sessions": out, "end_xp": xp, "end_bank": bank, "end_gp": gp}


def _best_next(opts, xp, bank, gp, session_hrs):
    """(levels from the best single session from this state, that action)."""
    levels = {s: level_of(v) for s, v in xp.items()}
    best, act = 0.0, None
    for b in _prune(opts, levels, bank):
        r = run(b, session_hrs, xp, bank, gp)
        if r:
            g = _gain(xp, r[2])
            if g > best:
                best, act = g, b
    return best, act


def _story(k, a, n, busy, session_hrs, xp0, xp1, bank0, bank1, bought, stopped, nxt, opts, name=None):
    """One session's numbers plus the plain-English 'why'. name(item id) -> display name."""
    name = _NAME["f"]
    sk = a["skill"]
    l0, l1 = level_of(xp0.get(sk, 0)), level_of(xp1[sk])
    used = {i: n * q for i, q in a["inputs"]}
    made = {i: n * q for i, q in a["outputs"].items()}
    why = []
    if stopped:
        why.append(f"runs until your {name(stopped)} runs out")
    elif a["inputs"] and not bought:
        why.append("uses materials you already have")
    if nxt and nxt is not a and any(i in made for i, _ in nxt["inputs"]):
        why.append(f"banks what session {k + 1} needs ({nxt['name']}, {nxt['skill']})")
    if bought:
        why.append("buy " + ", ".join(f"{q:,.0f} {name(i)}" for i, q in bought.items()) + " from the shop first")
    # Unlocks reached during this session (same skill: faster actions; other skills: new actions)
    unlocks = []
    for o in opts:
        if o is a:
            continue
        need = o["needs"].get(sk)
        if need and l0 < need <= l1:
            unlocks.append((need, o))
    faster = [(lv, o) for lv, o in unlocks if o["skill"] == sk and o["xp"] / o["hours"] > a["xp"] / a["hours"] * 1.1]
    other = [(lv, o) for lv, o in unlocks if o["skill"] != sk]
    if faster:
        lv, o = min(faster, key=lambda t: t[0])
        why.append(f"at {sk} {lv} you unlock {o['name']} "
                   f"({o['xp'] / o['hours'] / (a['xp'] / a['hours']) - 1:+.0%} XP/hr)")
    if other:
        lv, o = min(other, key=lambda t: t[0])
        why.append(f"{sk} {lv} also opens {o['name']} ({o['skill']})")
    return {"n": k, "skill": sk, "action": a["name"], "action_id": a["action_id"], "busy": busy,
            "idle": max(0.0, session_hrs - busy), "from": l0, "to": l1,
            "gain": _gain(xp0, xp1), "used": used, "made": made, "bought": bought,
            "why": why, "next": nxt["name"] if nxt else None}
