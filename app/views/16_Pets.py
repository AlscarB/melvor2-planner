"""
Pets - every pet, whether you have it, your odds so far, and how long a 50%
or 90% chance takes at your best XP rate. Maths in planner/pets.py.
"""
import pandas as pd
import streamlit as st

from common import page_title, guide_link
from common import (setup_page, sidebar_status, game_data, rates, profile, need_save_note, item_sources,
                    pretty_stat, SKILL_EMOJI, art_on, icon)
from skill_page import mark_used_up, limited
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import pets as pe

setup_page("Pets", "🐾")
gd, _ = game_data()
prof = profile()
page_title("Pets", "🐾", art="Woody")
guide_link("pets", "How this works")
need_save_note()
st.caption("Every skill has a pet. Each time you gain XP in that skill the game rolls a chance of "
           "**XP gained ÷ 13,034,431** (the XP for level 99), so on average a pet takes one level 99's worth "
           "of XP. The roll has no memory: a missing pet always needs about **9.0M more XP for a 50% chance** "
           "and **30M for 90%**, however much XP you already have.")


def bonus_text(bs):
    """'Woodcutting: On Hit Item Chance +0.025%' from the pet's bonus rows."""
    out = []
    for b in bs:
        v, name = b["value"], b["stat_name"]
        pct = "Chance" in name or "Percent" in name or ("Interval" not in name and abs(v) < 1)
        if pct:
            val = f"{v * 100:+.3f}".rstrip("0").rstrip(".") + "%"     # +1%, +0.025%, +10%
        else:
            val = f"{v / 1000:+g} s" if "Interval" in name else f"{v:+g}"
        where = b["ctx_skill"] or pretty_stat(b["stats_type"].replace("Action", ""))
        out.append(f"{where}: {pretty_stat(name.replace('Flat', '').replace('Percent', ''))} {val}")
    return "; ".join(out) or "No bonus yet"


# Your best XP rate per skill: skilling from the rates, combat from your best enemy
best = {}
for r in mark_used_up(gd, rates()):
    if r["unlock"] in ("ok", "equip") and not limited(r) and r["xp_hr"] > best.get(r["skill"], (0, ""))[0]:
        best[r["skill"]] = (r["xp_hr"], r["name"])
_, combat_note, enemies, _ = item_sources()
for e in enemies or []:
    if e["unlocked"] and e["danger"] in ("Safe", "Needs food"):
        for sk, x in e["xp_hr"].items():
            if x > best.get(sk, (0, ""))[0]:
                best[sk] = (x, e["name"])

rows = pe.pet_rows(gd, prof, best)
normal = [r for r in rows if not r["master"]]
master = [r for r in rows if r["master"]]

if prof:
    have = sum(1 for r in normal if r["found"])
    soon = min((r for r in normal if not r["found"] and r["hrs50"]), key=lambda r: r["hrs50"], default=None)
    c = st.columns(3)
    c[0].metric("Pets found", f"{have} / {len(normal)}")
    c[1].metric("Most likely next", f"{soon['name']} ({soon['skill']})" if soon else "-",
                f"50% chance in {soon['hrs50']:.0f} hrs" if soon else None, delta_color="off")
    c[2].metric("Master pets", f"{sum(1 for r in master if r['found'])} / {len(master)}")


def hrs(h):
    if h is None:
        return "-"
    return f"{h:,.0f} hrs" if h < 48 else f"{h / 24:,.1f} days"


def table(rs):
    rs = sorted(rs, key=lambda r: (bool(r["found"]), r["hrs50"] if r["hrs50"] else 1e12))
    return pd.DataFrame([{
        **({"": icon(r["name"])} if art_on() else {}),          # the pet's picture, when the game art is on
        "Pet": r["name"], "Skill": f"{SKILL_EMOJI.get(r['skill'], '')} {r['skill']}",
        "Found": "✅" if r["found"] else ("❌" if r["found"] is False else "?"),
        "Bonus": bonus_text(r["bonus"]),
        "Your XP": round(r["xp"]), "Chance by now": f"{r['odds']:.1%}",
        "Best XP/hr": f"{r['rate']:,.0f}" if r["rate"] else "-", "Using": r["how"] or "-",
        "50% in": "got it" if r["found"] else hrs(r["hrs50"]),
        "90% in": "got it" if r["found"] else hrs(r["hrs90"]),
    } for r in rs])


st.dataframe(table(normal), hide_index=True, width="stretch", height=36 * (len(normal) + 1) + 4,
             column_config={"Your XP": st.column_config.NumberColumn(format="localized"),
                            "Bonus": st.column_config.TextColumn(width="large"),
                            "": st.column_config.ImageColumn(width="small")})
_left = [r for r in normal if not r["found"]]
if _left:
    from pins_ui import pin_button
    pa, pb = st.columns([3, 2])
    _pick = pa.selectbox("📌 Pin a pet to your To-do", _left, format_func=lambda r: f"{r['name']} ({r['skill']})",
                         index=None, placeholder="Pick a pet", key="pet_pin_pick")
    if _pick:
        with pb:
            st.write("")
            pin_button("pet", _pick["id"], key="pet_pin_btn")
st.caption("Sorted by the quickest chance first. **Chance by now** assumes every XP in your save counted "
           "toward the roll. Combat skills use your best Safe or Needs food enemy with your current gear. "
           + (combat_note or ""))

# "How it works" pictures for combat (app/visualisers.py)
import visualisers as viz  # noqa: E402
with st.expander("🔍 How it works: pet chance"):
    viz.show(viz.for_skill("Pets"), key="hiw_Pets", skill="Pets")

if master:
    with st.expander(f"Master pets ({len(master)}): 8× rarer, no bonus yet"):
        st.caption("The game data has a Master pet for each gathering and artisan skill. They roll the same way, "
                   "but with 104,273,167 instead of 13,034,431, so they're 8 times rarer. They don't have names "
                   "or bonuses yet, so they look unfinished.")
        st.dataframe(table(master).drop(columns=["Bonus"]), hide_index=True, width="stretch",
                     column_config={"Your XP": st.column_config.NumberColumn(format="localized")})

sidebar_status()
