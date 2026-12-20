"""
slayer_plan.py - which Slayer tasks to reroll and which enemies to block.

How the game hands out tasks (Components/SlayerTasks/ActiveSlayerMaster.cs):
  - A new task is set the moment the last one finishes (no waiting), picked
    evenly from the master's enemies you haven't blocked.
  - Coins and Slayer XP come per kill on task (planner.combat.slayer_per_kill),
    there's no bonus for finishing a task.
  - Reroll: pay the master's reroll cost (Slayer coins) for a new random task.
  - Block: pay the block cost to take an enemy out of the master's list, one
    enemy per unlocked block slot.

So the long-run rate for a master is NOT the average of each enemy's rate.
Every task is picked equally often, but slow tasks take longer, so:
    long-run rate = total reward over tasks / total time over tasks
(a time-weighted average). One slow enemy drags the whole master down.

Rerolling: if a task takes t hours and pays c, doing it instead of your
long-run rate R "costs" R x t - c. Reroll when that's more than the reroll
cost. Rerolling bad tasks raises R itself, so R is worked out a few times
until it settles. Tasks you can't do (too risky / can't kill) are always
rerolled.

Blocking: try taking each enemy out and keep the one that raises the rate
most, once per free slot (greedy). Too risky enemies go first.
"""

METRICS = {"coins": "Slayer coins", "xp": "Slayer XP", "guild": "Guild points"}


def _bad(r):
    """A task you'd rather not do at all: too risky or can't be killed."""
    return r["danger"] == "Too risky" or not r.get("task_hrs")


def reward(r, metric):
    """What one average task of this enemy gives."""
    if metric == "xp":
        return r["slayer_xp_hr"] * (r["task_hrs"] or 0)
    if metric == "guild":
        return r["guild"]["points_hr"] * (r["task_hrs"] or 0)
    return r["coins_per_task"]


def pool_rate(rows, metric):
    """Long-run reward per hour if you just do every task you're given
    (too risky / impossible ones are left out, as you'd reroll those)."""
    ok = [r for r in rows if not _bad(r)]
    t = sum(r["task_hrs"] for r in ok)
    return sum(reward(r, metric) for r in ok) / t if t else 0.0


def reroll_plan(rows, reroll_cost, metric="coins"):
    """Which tasks to reroll for the best long-run rate.
    Coins: reroll when the coins of time a task wastes (vs your average) are
    more than the reroll cost.
    XP or guild points: rerolls cost coins, not XP, so a task is rerolled when
    it's clearly slow (under 75% of your average rate).
    Returns {rate (with rerolls), base_rate (no rerolls), reroll: {enemy: why}}."""
    if not rows:
        return {"rate": 0.0, "base_rate": 0.0, "reroll": {}}
    base = pool_rate(rows, metric)
    n = len(rows)
    rate, reroll = base, {}
    for _ in range(8):                               # settles in 2-3 rounds
        reroll = {}
        for r in rows:
            if _bad(r):
                reroll[r["enemy"]] = "Too risky" if r["danger"] == "Too risky" else "Can't kill it"
                continue
            if metric == "coins":
                if rate * r["task_hrs"] - r["coins_per_task"] > reroll_cost:
                    reroll[r["enemy"]] = "Slow for what it gives"
            elif reward(r, metric) / r["task_hrs"] < 0.75 * rate:
                reroll[r["enemy"]] = "Slow for what it gives"
        keep = [r for r in rows if r["enemy"] not in reroll]
        if not keep:
            break
        t = sum(r["task_hrs"] for r in keep)
        # every draw is even: per draw you either keep (reward, time) or pay the reroll
        coins_spent = reroll_cost * (n - len(keep))
        gain = sum(reward(r, metric) for r in keep) - (coins_spent if metric == "coins" else 0)
        new = gain / t if t else 0.0
        if abs(new - rate) < 1e-6:
            rate = new
            break
        rate = new
    return {"rate": rate, "base_rate": base, "reroll": reroll}


def should_reroll_now(task_row, left, rate, reroll_cost, metric="coins"):
    """For a task you have right now (`left` kills to go): reroll or keep?
    Returns (True/False, plain-English reason)."""
    if _bad(task_row):
        return True, ("Too risky with this setup" if task_row["danger"] == "Too risky" else "You can't kill it")
    hrs = left / task_row["kills_hr"] if task_row["kills_hr"] else 0
    per_kill = reward(task_row, metric) / max(1e-9, task_row["task_hrs"] * task_row["kills_hr"])
    loss = rate * hrs - per_kill * left
    if metric == "coins":
        if loss > reroll_cost:
            return True, f"Finishing it costs about {loss:,.0f} coins of time, more than the {reroll_cost:,} reroll"
        return False, "Keep: rerolling costs more than finishing it" if loss > 0 else "Keep: faster than average"
    if loss > 0 and loss / max(rate, 1e-9) > 0.25:
        return True, f"About {loss / rate * 60:.0f} min slower than an average task (reroll costs {reroll_cost:,} coins)"
    return False, "Keep: close to or better than average"


def best_blocks(rows, slots, metric="coins"):
    """Greedy: the enemies to block with `slots` free slots, best first.
    Returns [{enemy, name, why, rate_after}] and the starting rate."""
    pool = list(rows)
    start = pool_rate(pool, metric)
    picks = []
    for _ in range(max(0, slots)):
        if len(pool) <= 1:
            break
        bad = [r for r in pool if _bad(r)]
        if bad:                                     # too risky ones first: you'd only reroll them
            r = max(bad, key=lambda x: x["hp"])
            pool.remove(r)
            picks.append({"enemy": r["enemy"], "name": r["name"],
                          "why": "Too risky" if r["danger"] == "Too risky" else "Can't kill it",
                          "rate_after": pool_rate(pool, metric)})
            continue
        best, best_rate = None, pool_rate(pool, metric)
        for r in pool:
            rest = [x for x in pool if x is not r]
            rr = pool_rate(rest, metric)
            if rr > best_rate:
                best, best_rate = r, rr
        if best is None:
            break                                    # blocking anything would only make it worse
        pool.remove(best)
        picks.append({"enemy": best["enemy"], "name": best["name"], "why": "Slowest for what it gives",
                      "rate_after": best_rate})
    return picks, start
