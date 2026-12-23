"""
hunt_ui.py - the "Hunt for a target" box on the Hunting page.

Pick an animal, the item you want from it and how many: it shows the catches,
traps, bait and time it takes on average and for 9 in 10 players, at your
speed (your trap, bait, journal level and bonuses). The maths is in
planner/hunt_target.py and planner/drop_time.py.
"""
import streamlit as st

from common import item_name, profile
from planner import hunt_target as ht, drop_time as dt
from planner.database import one_in


def _supply_line(label, s):
    """'🪤 Basic Snare: about 1,021 (2,348 for 9 in 10) · you have 400 ⚠️ 621 short'."""
    if not s:
        return None
    text = (f"{label} **{item_name(s['id'])}**: about **{s['avg']:,}**"
            + (f" ({s['n90']:,} to be safe, for 9 in 10 players)" if s["n90"] > s["avg"] else ""))
    if profile():
        text += f" · you have {s['have']:,}"
        if s["short"]:
            text += f" · ⚠️ **{s['short']:,} short** on average"
        elif s["short90"]:
            text += f" · enough on average, {s['short90']:,} short to be safe"
        else:
            text += " · ✓ enough"
    return text


def hunt_target_box(rows):
    """rows = this page's Hunting rate rows (rates() for Hunting)."""
    animals = [r for r in rows if r.get("cycle_ms") and ht.item_options(r)]
    if not animals:
        return
    bank = (profile() or {}).get("bank") or {}
    with st.expander("🎯 Hunt for a target: catches, traps and time to get N of an item"):
        animals.sort(key=lambda r: (not r["can_do"], r["level_req"] or 0, r["name"]))
        c1, c2, c3 = st.columns([2, 3, 1])
        a = c1.selectbox("Animal", range(len(animals)), key="ht_animal",
                         format_func=lambda i: animals[i]["name"] + ("" if animals[i]["can_do"] else " 🔒"))
        rate = animals[a]
        opts = ht.item_options(rate)

        def label(i):
            item, kind, p, _ = opts[i]
            return (f"{item_name(item)} ({ht.KIND_WORDS.get(kind, kind)}"
                    + ("" if p >= 0.999 else f", {one_in(p)} catches") + ")")
        o = c2.selectbox("Item", range(len(opts)), format_func=label, key=f"ht_item_{rate['action_id']}",
                         help="Rarest first. Rare species and survey finds are the long grinds.")
        item = opts[o][0]
        want = c3.number_input("How many", min_value=1, value=1, step=1, key="ht_want")

        pl = ht.plan(rate, item, int(want), bank)
        if not pl:
            return
        if not rate["can_do"]:
            st.warning(f"You can't hunt {rate['name']} yet: {', '.join(rate['missing_short']) or 'locked'}. "
                       "These numbers are for when you can.")
        m = st.columns(4)
        m[0].metric("Catches (avg)", f"{pl['catches_avg']:,.0f}")
        m[1].metric("Time (avg)", dt.fmt_hours(pl["hours_avg"]))
        m[2].metric("Half of players by", dt.fmt_hours(pl["hours_50"]),
                    help=f"{pl['catches_50']:,} catches")
        m[3].metric("9 in 10 players by", dt.fmt_hours(pl["hours_90"]),
                    help=f"{pl['catches_90']:,} catches")

        lines = []
        if pl["chance"] < 0.999:
            if pl["successes"] <= 1:
                lines.append(f"It comes from {one_in(pl['chance'])} catches.")
            else:
                got = f"{pl['per_success']:.1f}".rstrip("0").rstrip(".")
                lines.append(f"It comes from {one_in(pl['chance'])} catches, about {got} each time, so "
                             f"{int(want):,} needs it to turn up **{pl['successes']:,} times**.")
        else:
            lines.append(f"Every catch gives about {pl['per_catch']:.1f}, so there's no luck involved.")
        for lab, s in (("🪤", pl["trap"]), ("🪱", pl["bait"])):
            line = _supply_line(lab, s)
            if line:
                lines.append(line)
        if not pl["trap"] and "trapless" in (rate.get("note") or ""):
            lines.append("🪤 Trapless: no traps needed.")
        # The same animal can often be hunted trapless (no traps, sometimes quicker): say so
        if pl["trap"]:
            twin = next((r for r in rows if r["name"] == f"{rate['name']} (trapless)"), None)
            tw = ht.plan(twin, item, int(want), bank) if twin else None
            if tw and tw["hours_avg"] is not None:
                faster = tw["hours_avg"] <= (pl["hours_avg"] or 1e18)
                lines.append(f"💡 **{twin['name']}** needs no traps"
                             + (f" and is quicker: {dt.fmt_hours(tw['hours_avg'])} on average"
                                if faster else f" ({dt.fmt_hours(tw['hours_avg'])} on average)")
                             + ("" if twin["can_do"] else f", once you can do it ({', '.join(twin['missing_short']) or 'locked'})")
                             + ".")
        st.markdown("  \n".join(lines))
        st.caption(f"At your speed: {rate['note']}, one catch every "
                   f"{rate['cycle_ms'] / 1000:,.0f}s on average. Traps already count your chance to keep "
                   "them, and the extra tries after a miss. Every catch is a fresh roll, so you're never "
                   "\"due\" a rare one.")
        from pins_ui import pin_button
        pin_button("item", item, key=f"ht_pin_{item}")
