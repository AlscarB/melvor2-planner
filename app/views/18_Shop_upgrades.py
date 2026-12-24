"""
Shop upgrades - every upgrade you haven't bought: what it costs, what it
really does to your rates, which to buy first, and the total shopping list
(how many Iron Bars etc. you need to buy them all). Maths in planner/shop_plan.py.
"""
import pandas as pd
import streamlit as st

from common import page_title, guide_link
from common import (setup_page, sidebar_status, game_data, rates, profile, need_save_note, item_sources, gp,
                    farm_setup, rank_overrides, _save_token, _STAMP, _shop_and_quests, SKILL_EMOJI,
                    art_on, art_for)
from common import icon as pic_of          # 'icon' is used below for emoji, so a different name
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import shop_plan as sp

# Picture column for the tables (only when the game art is switched on: app/common.py)
IMG = {"": st.column_config.ImageColumn(width="small")}


def pic(u):
    """The upgrade's picture column, only when the game art is on (else no column)."""
    return {"": art_for("ShopPurchase", u["id"]) or pic_of(u["name"])} if art_on() else {}



setup_page("Shop upgrades", "🛒")
gd, limited = game_data()
prof = profile()
page_title("Shop upgrades", "🛒", art="Icons/Shop")
guide_link("shop_upgrades", "How this works")
need_save_note()
if not prof:
    st.info("This page checks what you've bought and what's in your bank, so it needs your save. "
            "Load it on the Home page.")
    sidebar_status()
    st.stop()
st.caption("Every shop upgrade you haven't bought yet. **Worth** is what it does to your best XP/hr in that skill "
           "(worked out by adding it to your save and re-running the rates). **Effort** is the hours to make the "
           "items you're missing from scratch, plus earning the GP at your best GP/hr.")

# ---------------------------------------------------------------------
# Work it out once per save (it re-runs the rates for every upgrade)
# ---------------------------------------------------------------------
key = (_save_token(), str(st.session_state.get("loadout_try")), _STAMP["version"])
if st.session_state.get("_shop_key") != key:
    with st.spinner("Rating every upgrade (about 15 seconds the first time)..."):
        sources, _, _, _ = item_sources()
        provides, costs, _ = _shop_and_quests()
        st.session_state["_shop_ups"] = sp.upgrades(gd, prof, provides, costs, sources, rates(), limited,
                                                    farm_setup(), rank_overrides())
        st.session_state["_shop_key"] = key
ups = st.session_state["_shop_ups"]

STATUS = {"buy": "✅ Can buy now", "almost": "🟡 Almost", "locked": "🔒 Locked"}


def pct(x):
    return f"{x:+.1%}" if x is not None else "not rated"


def hrs(h):
    if h is None:
        return "?"
    if h < 0.05:
        return "-"
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:,.1f} hrs" if h < 48 else f"{h / 24:,.1f} days")


def cost_text(u):
    parts = [f"{q:,} {(gd.items.get(i) or {}).get('name', i)}" for i, q in u["items"]]
    if u["gp"]:
        parts.insert(0, gp(u["gp"]))
    if u["other_currency"]:
        parts.append(u["other_currency"])
    return " + ".join(parts) or "Free"


# ---------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------
cats = sorted({u["category"] for u in ups})
a, b = st.columns([3, 1])
pick = a.multiselect("Skills / shop sections", cats, default=[], placeholder="All of them",
                     format_func=lambda c: f"{SKILL_EMOJI.get(c, '')} {c}".strip())
next_only = b.toggle("Next tier only", value=False,
                     help="Only upgrades that don't need another upgrade bought first (the next step on each ladder).")
shown = [u for u in ups if (not pick or u["category"] in pick) and (not next_only or u["next_tier"])]

c = st.columns(4)
c[0].metric("Upgrades left", f"{len(shown):,}")
c[1].metric("✅ Can buy now", sum(u["status"] == "buy" for u in shown))
c[2].metric("🟡 Almost", sum(u["status"] == "almost" for u in shown))
c[3].metric("GP to buy them all", gp(sum(u["gp"] for u in shown)))

# ---------------------------------------------------------------------
# 1. Shopping list
# ---------------------------------------------------------------------
st.header("1. Shopping list")
st.caption("Everything the upgrades above cost, added up. **Time to make** is from scratch (gathering the raw "
           "materials too), and the skills it levels are listed. Click a row to see every way to get the item.")
sources, _, _, _ = item_sources()
items, gp_need = sp.shopping_list(gd, shown, prof, sources)
wallet = prof.get("wallet", {}).get("GoldPieces", 0)
c = st.columns(3)
c[0].metric("🪙 GP needed", gp(gp_need))
c[1].metric("You have", gp(wallet))
c[2].metric("Still to get", gp(max(0, gp_need - wallet)))

group_by = st.segmented_control("Group by", ["Skill that makes it", "Upgrade it's for"],
                                default="Skill that makes it", key="shop_group") or "Skill that makes it"
todo = [r for r in items if r["left"] > 0]
covered = [r for r in items if r["left"] == 0]


def total_time(rs):
    known = [r["hours"] for r in rs if r["hours"]]
    t = sum(known)
    return "" if not known else (f" · ~{t:,.0f} hrs" if t < 48 else f" · ~{t / 24:,.0f} days")


def item_table(rs, key, qty=None):
    """One group's table. qty overrides 'Needed' (for the per-upgrade view)."""
    rs = sorted(rs, key=lambda r: -(r["hours"] or 0))
    df = pd.DataFrame([{
        **({"": pic_of(r["name"])} if art_on() else {}),
        "Item": r["name"], "Needed": qty(r) if qty else r["need"], "You have": r["have"],
        "Still to get": r["left"], "Hours to make": round(r["hours"], 1) if r["hours"] is not None else None,
        "Also levels": ", ".join(s_ for s_ in r["skills"].split(", ") if s_ and s_ != r["made_by"])[:60] or "-",
    } for r in rs])
    ev = st.dataframe(df, hide_index=True, width="stretch", key=key, on_select="rerun",
                      selection_mode="single-row", height=min(38 * (len(df) + 1) + 4, 400),
                      column_config={**IMG, "Needed": st.column_config.NumberColumn(format="localized"),
                                     "You have": st.column_config.NumberColumn(format="localized"),
                                     "Still to get": st.column_config.NumberColumn(format="localized"),
                                     "Hours to make": st.column_config.NumberColumn(
                                         format="%.1f", help="From scratch, at your rates. Click the header to sort.")})
    pick_ = ev.selection.rows if ev and ev.selection else []
    if pick_:
        st.session_state["source_item"] = rs[pick_[0]]["item"]
        st.switch_page("views/3_Item_finder.py")


if not todo:
    st.success("You already have every item these upgrades need. Just the GP to go!")
elif group_by == "Skill that makes it":
    groups = {}
    for r in todo:
        groups.setdefault(r["made_by"], []).append(r)
    for name, rs in sorted(groups.items(), key=lambda kv: -sum(r["hours"] or 0 for r in kv[1])):
        icon = SKILL_EMOJI.get(name, {"Combat drops": "⚔️", "Chests": "🧰", "Shop": "🛒", "Quests": "📜"}.get(name, "📦"))
        with st.expander(f"{icon} {name} · {len(rs)} item{'s' if len(rs) > 1 else ''}{total_time(rs)}",
                         expanded=len(groups) <= 4):
            item_table(rs, key=f"shop_g_{name}")
else:
    cats_ = sorted({c_ for r in todo for c_ in r["used_for"]})
    for cat in cats_:
        rs = [r for r in todo if cat in r["used_for"]]
        icon = SKILL_EMOJI.get(cat, "🛒")
        with st.expander(f"{icon} {cat} upgrades need · {len(rs)} item{'s' if len(rs) > 1 else ''}",
                         expanded=len(cats_) <= 3):
            item_table(rs, key=f"shop_u_{cat}", qty=lambda r, c=cat: r["used_for"][c])
            st.caption("Needed = what this section's upgrades use. You have / Still to get / Hours are for "
                       "all sections together.")
if covered:
    with st.expander(f"✅ Already covered · {len(covered)} item{'s' if len(covered) > 1 else ''} you have enough of"):
        item_table(covered, key="shop_covered")
st.caption("Click an item to see every way to get it. Groups are sorted by total time, biggest first.")

# ---------------------------------------------------------------------
# 2. Recommended
# ---------------------------------------------------------------------
st.header("2. Recommended")
aim = st.segmented_control("Recommend for", ["XP", "GP"], default="XP", key="shop_aim",
                           format_func={"XP": "📈 Faster XP", "GP": "💰 More GP (payback time)"}.get,
                           label_visibility="collapsed") or "XP"


def payback_text(h):
    if h is None:
        return "-"
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} days")


if aim == "GP":
    # Payback = cost (GP + items at their sell price) / the GP/hr it adds to that skill's best method
    # (planner/shop_plan.py adds the upgrade to your save and re-runs the rates)
    st.caption("How fast each upgrade pays for itself: its cost (the GP, plus the items it takes at their sell "
               "price) divided by the GP/hr it adds to that skill's best money method. Quickest first.")
    paying = sorted([u for u in shown if u["payback_hrs"]], key=lambda u: u["payback_hrs"])
    can = [u for u in paying if u["status"] != "locked"]
    if can:
        b = can[0]
        with st.container(border=True):
            st.markdown(f"**💰 Buy this next: {b['name']}** ({b['category']})  \n"
                        f"+{b['gp_gain']:,.0f} GP/hr ({b['gp_before']:,.0f} → {b['gp_after']:,.0f} on your best "
                        f"{b['category']} method) · pays itself back in **{payback_text(b['payback_hrs'])}**"
                        + ("" if b["status"] == "buy" else f" · still short on: "
                           + (", ".join(f"{q:,} {(gd.items.get(i) or {}).get('name', i)}" for i, q in b["short"])
                              or "GP")))
    if paying:
        st.dataframe(pd.DataFrame([{
            **pic(u), "Upgrade": u["name"], "Skill": u["category"], "Status": STATUS[u["status"]],
            "GP/hr added": round(u["gp_gain"]), "Best method GP/hr": f"{u['gp_before']:,.0f} → {u['gp_after']:,.0f}",
            "Costs": cost_text(u), "Cost in GP": round(u["cost_value"]), "Pays back in": payback_text(u["payback_hrs"]),
            "Gives": u["gives"],
        } for u in paying]), hide_index=True, width="stretch", height=min(38 * (len(paying) + 1) + 4, 460),
            column_config={**IMG, "GP/hr added": st.column_config.NumberColumn(format="localized"),
                           "Cost in GP": st.column_config.NumberColumn(
                               format="localized", help="The GP plus the items at their sell price."),
                           "Costs": st.column_config.TextColumn(width="medium"),
                           "Gives": st.column_config.TextColumn(width="large")})
    else:
        st.info("None of the upgrades shown add GP to your best money methods.")
    none_ = [u for u in shown if not u["payback_hrs"]]
    with st.expander(f"💤 {len(none_)} upgrades don't add GP to your best methods"):
        st.caption("They may help XP, other actions, combat or your bank, or be paid in tokens (no GP price).")
        st.dataframe(pd.DataFrame([{"Upgrade": u["name"], "Skill": u["category"], "Status": STATUS[u["status"]],
                                    "XP worth": pct(u["xp_pct"]), "Costs": cost_text(u)} for u in none_]),
                     hide_index=True, width="stretch", height=300)
    aim_gp = True
else:
    aim_gp = False

buy_now = sorted([u for u in shown if u["status"] == "buy" and u["xp_pct"] and u["xp_pct"] > 0],
                 key=lambda u: -u["xp_pct"])
best_next = sorted([u for u in shown if u["status"] == "almost" and u["value"]], key=lambda u: -u["value"])
skip = [u for u in shown if u["xp_pct"] is not None and u["xp_pct"] < 0.01 and (u["effort_hrs"] or 0) > 10]
if not aim_gp:
    t1, t2, t3 = st.tabs([f"✅ Buy now ({len(buy_now)})", f"⭐ Best value next ({len(best_next)})",
                          f"💤 Skip for now ({len(skip)})"])


def mini(us, extra=None):
    if not us:
        st.caption("Nothing here with these filters.")
        return
    st.dataframe(pd.DataFrame([{
        **pic(u), "Upgrade": u["name"], "Skill": u["category"], "Worth": pct(u["xp_pct"]),
        "GP worth": pct(u["gp_pct"]), "Costs": cost_text(u), "Effort": hrs(u["effort_hrs"]),
        "Gives": u["gives"], **(extra(u) if extra else {}),
    } for u in us[:25]]), hide_index=True, width="stretch",
        column_config={"Costs": st.column_config.TextColumn(width="medium"),
                       "Gives": st.column_config.TextColumn(width="large"), **IMG})


if not aim_gp:                     # the XP picks (the GP view is drawn above)
    with t1:
        st.caption("Requirements met and you can afford it today, biggest XP gain first.")
        mini(buy_now)
    with t2:
        st.caption("Requirements met, only short on items or GP. Sorted by XP gain per hour of effort.")
        mini(best_next, lambda u: {"Short on": ", ".join(f"{q:,} {(gd.items.get(i) or {}).get('name', i)}"
                                                           for i, q in u["short"]) or "GP"})
    with t3:
        st.caption("Under 1% better for your current best action, and over 10 hours of effort. Worth it later, "
                   "or for a different action.")
        mini(skip)

# ---------------------------------------------------------------------
# 3. Every upgrade
# ---------------------------------------------------------------------
st.header("3. Every upgrade")
from pins_ui import pin_button                       # noqa: E402
_sa, _sb = st.columns([3, 2])
_up = _sa.selectbox("📌 Pin an upgrade to your To-do (it shows what you still need on Home)", ups,
                    format_func=lambda u: f"{u['name']} ({u['category']})", index=None,
                    placeholder="Pick an upgrade", key="shop_pin_pick")
if _up:
    with _sb:
        st.write("")
        pin_button("shop", _up["id"], key="shop_pin_btn")
order = {"buy": 0, "almost": 1, "locked": 2}
full = sorted(shown, key=lambda u: (order[u["status"]], -(u["xp_pct"] or 0)))
st.dataframe(pd.DataFrame([{
    **pic(u), "Upgrade": u["name"], "Skill": u["category"], "Section": u["sub"], "Status": STATUS[u["status"]],
    "Needs": u["needs"] or "-", "Worth": pct(u["xp_pct"]), "GP worth": pct(u["gp_pct"]),
    "Pays back in": payback_text(u["payback_hrs"]),
    "Costs": cost_text(u), "Effort": hrs(u["effort_hrs"]), "Gives": u["gives"],
} for u in full]), hide_index=True, width="stretch", height=520,
    column_config={"Costs": st.column_config.TextColumn(width="medium"),
                   "Gives": st.column_config.TextColumn(width="large"), **IMG})
st.caption("**Not rated** means it doesn't change your best action's numbers (it may help other actions, "
           "unlock something, or be a bank / combat upgrade). Values use your bonuses today.")

sidebar_status()
