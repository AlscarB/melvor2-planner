"""
visualisers.py - "How it works" pictures for game mechanics that are easy to
get wrong. Each one is filled in from your save, with sliders to try other
values, and draws the chances as a tree (like the one players made for
Priority Angler on Reddit) plus the sums behind them.

So far:
  priority_angler - Fishing's priority fish + Junk Reroll Chance
                    (the maths is planner/mechanics.fishing_chances, the same
                    code the rates tables use, so the picture and the tables agree)
"""
import streamlit as st

from common import game_data, profile, rates
from planner import mechanics as M
from planner import bonus_engine as be

GREEN, RED, GREY = "#22a35a", "#d64545", "#8a93a3"


# ---------------------------------------------------------------------
# Drawing: boxes joined by elbow lines (plain SVG, so it needs no extra library)
# ---------------------------------------------------------------------

def _box(x, y, w, h, title, big=None, small=None, colour=GREY):
    fill = {GREEN: "#1b2a20", RED: "#2b1c1c"}.get(colour, "#23262c")
    out = [f'<rect x="{x - w / 2}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" '
           f'stroke="{colour}" stroke-width="2"/>',
           f'<text x="{x}" y="{y + 30}" text-anchor="middle" fill="#e8e8e8" font-size="19">{title}</text>']
    if big:
        out.append(f'<text x="{x}" y="{y + 64}" text-anchor="middle" fill="{colour if colour != GREY else "#e8e8e8"}" '
                   f'font-size="28" font-weight="700">{big}</text>')
    if small:
        out.append(f'<text x="{x}" y="{y + (90 if big else 58)}" text-anchor="middle" fill="#cfcfcf" '
                   f'font-size="15">{small}</text>')
    return "".join(out)


def _branch(x0, y0, x1, y1, label, colour):
    """An elbow line from a box's bottom middle to another box's top middle, with its chance."""
    mid = (y0 + y1) / 2
    # The chance sits beside the line's second half, clear of the box below
    return (f'<path d="M{x0},{y0} V{mid} H{x1} V{y1}" fill="none" stroke="{colour}" stroke-width="3"/>'
            f'<text x="{x1 + (12 if x1 >= x0 else -12)}" y="{(mid + y1) / 2 + 7}" '
            f'text-anchor="{"start" if x1 >= x0 else "end"}" fill="{colour}" font-size="20" '
            f'font-weight="600">{label}</text>')


def _pct(v):
    return f"{v * 100:.2f}%".replace(".00%", "%")


def _svg(parts, h):
    return (f'<svg viewBox="0 0 900 {h}" width="100%" style="max-width:900px" '
            f'xmlns="http://www.w3.org/2000/svg" font-family="sans-serif">{"".join(parts)}</svg>')


# ---------------------------------------------------------------------
# Priority Angler + Junk Reroll Chance (Fishing)
# ---------------------------------------------------------------------

def priority_angler(key="pa"):
    """The priority fish tree for one fishing zone, with your numbers."""
    gd, _ = game_data()
    prof = profile()
    st.markdown(
        "**Priority Angler** (Skilled Angler rank in the Fishing Mastery Guild) lets you pick a priority fish. "
        "Each catch: roll as normal. If you got the priority fish, done. If you got **anything else, junk or "
        "a different fish**, you straight away get a second, normal attempt. **Junk Reroll Chance** gives that "
        "normal attempt (and every normal attempt) another chance to be a fish instead of junk.")
    zones = [r for r in rates() if r["skill"] == "Fishing" and r.get("cycle_ms")]
    if not zones:
        return
    zones.sort(key=lambda r: (not r["can_do"], r["level_req"] or 0))
    c1, c2 = st.columns(2)
    can = [i for i, z in enumerate(zones) if z["can_do"]]
    start = max(can, key=lambda i: zones[i]["gp_hr"]) if can else 0
    zi = c1.selectbox("Fishing spot", range(len(zones)), index=start, key=f"{key}_zone",
                      format_func=lambda i: zones[i]["name"] + ("" if zones[i]["can_do"] else " 🔒"))
    zone = zones[zi]
    action = next(a for a in gd.actions if a["action_id"] == zone["action_id"])
    total = sum(p["Weight"] for p in action["raw"]["RandomProducts"]) or 1
    shares = {}
    for p in action["raw"]["RandomProducts"]:
        i = M.strip(p["Item"])
        shares[i] = shares.get(i, 0) + p["Weight"] / total
    name = lambda i: (gd.items.get(i) or {}).get("name", i)
    best = max(shares, key=lambda i: (gd.items.get(i) or {}).get("sell_gp", 0))
    fish_ids = sorted(shares, key=lambda i: -(gd.items.get(i) or {}).get("sell_gp", 0))
    pri = c2.selectbox("Priority fish", ["(none)"] + fish_ids, index=1 + fish_ids.index(best), key=f"{key}_pri_{zi}",
                       format_func=lambda i: i if i == "(none)" else f"{name(i)} ({shares[i]:.0%} of fish)")
    pri = None if pri == "(none)" else pri

    ex = zone.get("extra") or {}
    s1, s2 = st.columns(2)
    f = s1.slider("Fish chance", 0.0, 1.0, float(round(ex.get("fish_chance", action["raw"]["FishChance"]), 2)),
                  0.01, key=f"{key}_f_{zi}", format="%.2f",
                  help="This spot's chance to catch a fish rather than junk, with your bonuses.")
    rr = s2.slider("Junk Reroll Chance", 0.0, 1.0, float(round(ex.get("junk_reroll", 0.0), 2)), 0.01,
                   key=f"{key}_r_{zi}", format="%.2f", help="Chance a would-be junk catch becomes a fish.")
    if prof:
        ok = be._priority_unlocked(gd, prof)
        st.caption("✓ You have Priority Angler." if ok else
                   "🔒 You don't have Priority Angler yet: it comes with the Skilled Angler rank in the Fishing "
                   "Mastery Guild. The tables on this site only use it once you do.")

    fish, junk = M.fishing_chances(f, rr, shares, pri)
    plain, plain_junk = M.fishing_chances(f, rr, shares, None)
    s_norm = 1 - (1 - f) * (1 - rr)          # a normal attempt gives a fish

    parts = []
    if pri:
        w = shares[pri]
        first = f * w
        parts.append(_box(450, 10, 260, 50, "Each catch", colour=GREY))
        parts.append(_branch(450, 60, 220, 150, _pct(first), GREEN))
        parts.append(_branch(450, 60, 680, 150, _pct(1 - first), RED))
        parts.append(_box(220, 150, 340, 110, f"Got {name(pri)}", _pct(first), "done, no second roll", GREEN))
        other = "junk or another fish" if w < 1 else "junk"
        parts.append(_box(680, 150, 340, 110, f"Got {other}", "Reroll!", "a second, normal attempt", RED))
        parts.append(_branch(680, 260, 470, 360, _pct(s_norm), GREEN))
        parts.append(_branch(680, 260, 800, 360, _pct(1 - s_norm), RED))
        fish_txt = name(pri) if w >= 1 else "a fish"
        parts.append(_box(470, 360, 300, 110, f"Catch {fish_txt}", _pct((1 - first) * s_norm),
                         ("" if w >= 1 else f"{name(pri)}: {_pct((1 - first) * s_norm * w)}"), GREEN))
        parts.append(_box(800, 360, 190, 110, "Junk", _pct(junk), None, RED))
        st.markdown(_svg(parts, 480), unsafe_allow_html=True)
    else:
        parts.append(_box(450, 10, 260, 50, "Each catch", colour=GREY))
        parts.append(_branch(450, 60, 260, 150, _pct(s_norm), GREEN))
        parts.append(_branch(450, 60, 680, 150, _pct(1 - s_norm), RED))
        parts.append(_box(260, 150, 320, 110, "Catch a fish", _pct(s_norm), "one roll only", GREEN))
        parts.append(_box(680, 150, 260, 110, "Junk", _pct(1 - s_norm), None, RED))
        st.markdown(_svg(parts, 270), unsafe_allow_html=True)

    # The results, with and without the priority fish
    rows = "".join(
        f"<tr><td>{name(i)}{' ⭐' if i == pri else ''}</td><td>{_pct(plain[i])}</td><td><b>{_pct(fish[i])}</b></td></tr>"
        for i in fish_ids)
    st.markdown(
        f"<table style='width:100%;max-width:640px'><tr><th align=left>Each catch gives</th><th align=left>No priority</th>"
        f"<th align=left>{'With ' + name(pri) + ' as priority' if pri else 'Now'}</th></tr>{rows}"
        f"<tr><td>Junk</td><td>{_pct(plain_junk)}</td><td><b>{_pct(junk)}</b></td></tr></table>",
        unsafe_allow_html=True)
    if pri:
        w = shares[pri]
        st.caption(
            f"The sum: {name(pri)} = {_pct(f)} × {_pct(w)} (first roll) + {_pct(1 - f * w)} × {_pct(s_norm)} × "
            f"{_pct(w)} (second roll) = {_pct(fish[pri])}. A normal attempt is a fish {_pct(s_norm)} of the time: "
            f"1 − (1 − {_pct(f)}) × (1 − {_pct(rr)}). Junk = {_pct(1 - f * w)} × {_pct(1 - s_norm)}. "
            "XP is the same for every catch, fish or junk, so this helps GP, not XP. Special items are rolled "
            "once per catch, separately.")
