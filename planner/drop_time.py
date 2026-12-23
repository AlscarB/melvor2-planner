"""
drop_time.py - how long until a drop turns up.

Every kill is its own roll with the same chance p, so the number of kills to
get the first drop follows a "geometric distribution":

  - On average it takes 1 / p kills (e.g. 1 in 500 -> 500 kills).
  - The chance you've had it by n kills is 1 - (1 - p) ** n.
  - Flipped round, the kills needed to have an X% chance is
    log(1 - X) / log(1 - p), rounded up.

The average is longer than the "half of players" number because a few very
unlucky runs pull it up. And there's no "due": a kill after 1,000 dry kills
has the same 1 in 500 chance as the very first one.

Times are kills divided by your kills per hour (from the combat model).
"""
import math


def kills_for(p, share):
    """Kills needed for a `share` (e.g. 0.9) chance of at least one drop."""
    if not p or p <= 0:
        return None
    if p >= 1:
        return 1
    return max(1, math.ceil(math.log(1 - share) / math.log(1 - p)))


def chance_by(p, kills):
    """Chance of at least one drop within `kills` kills (0 to 1)."""
    if not p or p <= 0 or kills <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    return 1 - (1 - p) ** kills


def avg_kills(p):
    return 1 / p if p and p > 0 else None


def hours(kills, kills_hr):
    """Kills -> hours at your kill speed (None if either is missing)."""
    if kills is None or not kills_hr:
        return None
    return kills / kills_hr


def fmt_hours(h):
    """Short readable time: '45 min', '2h 32m', '3.5 days'."""
    if h is None:
        return "-"
    m = int(round(h * 60))
    if m < 1:
        return "under 1 min"
    if m < 60:
        return f"{m} min"
    if m < 48 * 60:
        return f"{m // 60}h {m % 60:02d}m"
    return f"{h / 24:.1f} days"


def columns(p, kills_hr=None):
    """Table columns for one drop: average kills, and (with a kill speed)
    the average time and the times by which half / 9 in 10 players have it.
    Only for drops rarer than 1 in 2 kills: anything commoner turns up almost
    straight away, so its row is left blank. Everything is text so blanks stay blank."""
    if not p or p >= 0.5:
        return {"Kills (avg)": "", "Time (avg)": "", "50% by": "", "90% by": ""}
    out = {"Kills (avg)": f"{avg_kills(p):,.0f}", "Time (avg)": "", "50% by": "", "90% by": ""}
    if kills_hr:
        out["Time (avg)"] = fmt_hours(hours(avg_kills(p), kills_hr))
        out["50% by"] = fmt_hours(hours(kills_for(p, 0.5), kills_hr))
        out["90% by"] = fmt_hours(hours(kills_for(p, 0.9), kills_hr))
    return out


def dry_streak(p, done, kills_hr=None):
    """How unlucky you are after `done` kills without the drop, and what's next.

    Returns {share, next_share, kills_left, hours_left}: `share` of players
    would have it by now; `next_share` is the next milestone (50/75/90/99%)
    you haven't passed, and the kills (and hours) until you reach it."""
    share = chance_by(p, done)
    next_share = next((m for m in (0.5, 0.75, 0.9, 0.99) if m > share), None)
    left = None
    if next_share:
        left = max(0, kills_for(p, next_share) - done)
    return {"share": share, "next_share": next_share, "kills_left": left,
            "hours_left": hours(left, kills_hr) if left is not None else None,
            "avg_left_hours": hours(avg_kills(p), kills_hr)}    # same as from scratch: no "due"


# ---------------------------------------------------------------------
# More than one: "how many tries to get N of them?"
# ---------------------------------------------------------------------

def _chance_at_least(n, p, k):
    """Chance of at least k successes in n tries (each with chance p).
    Adds up the chances of 0..k-1 successes and takes that away from 1.
    Worked in logs (math.lgamma) so big numbers don't overflow."""
    if n < k:
        return 0.0
    log_p, log_q = math.log(p), math.log1p(-p)
    below = 0.0
    for j in range(k):
        log_choose = math.lgamma(n + 1) - math.lgamma(j + 1) - math.lgamma(n - j + 1)
        below += math.exp(log_choose + j * log_p + (n - j) * log_q)
    return max(0.0, 1 - below)


def tries_for(p, k, share):
    """Tries needed for a `share` chance of at least k successes.
    k = 1 is the same as kills_for. Exact up to 400 successes (a binary
    search over the number of tries); above that a bell-curve estimate,
    which is very close by then."""
    if k <= 0:
        return 0
    if not p or p <= 0:
        return None
    if p >= 1:
        return k
    if k == 1:
        return kills_for(p, share)
    if k > 400:
        mean, sd = k / p, math.sqrt(k * (1 - p)) / p
        z = {0.5: 0.0, 0.75: 0.674, 0.9: 1.2816, 0.99: 2.3263}.get(share, 1.2816)
        return math.ceil(mean + z * sd)
    lo, hi = k, max(k + 1, int(k / p))
    while _chance_at_least(hi, p, k) < share:       # widen until it's high enough
        hi *= 2
    while lo < hi:                                   # then narrow down to the first that works
        mid = (lo + hi) // 2
        if _chance_at_least(mid, p, k) >= share:
            hi = mid
        else:
            lo = mid + 1
    return lo
