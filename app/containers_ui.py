"""
containers_ui.py - the Containers view on the Database page: every chest,
geode, nest, gift, reward box and shop pack, what it's worth opened against
its sale price, and what's inside. The maths is in planner/containers.py.
"""
import pandas as pd
import streamlit as st

from common import game_data, combat_data, profile, query, rates, icon
from planner import containers as ct, database as dbx


@st.cache_data(ttl=3600, show_spinner=False)
def _shop_cost(version):
    """{pack item: (cost id, qty, is GP)} for containers the shop sells."""
    df = query("SELECT p.item_id, s.cost_id, s.is_currency, s.qty FROM shop_provides p "
               "JOIN shop_cost s ON s.purchase_id = p.purchase_id")
    out = {}
    for r in df.itertuples():
        out.setdefault(r.item_id, (r.cost_id, int(r.qty), bool(r.is_currency) and r.cost_id == "GoldPieces"))
    return out


@st.cache_data(ttl=3600, show_spinner=False)
def _monster_drops(version):
    gd, _ = game_data()
    mon, _ = dbx.dropped_by(combat_data(), gd)
    return {k: True for k in mon}


def _gp(v):
    return f"{v:,.0f}" if v >= 100 else f"{v:,.1f}"


def render(open_item):
    gd, _ = game_data()
    prof = profile()
    st.caption("Every container in the game: what it's worth opened (on average, at sell prices) against "
               "selling it unopened. Click one to see what's inside.")
    rows = ct.rows(gd, _shop_cost(gd.version), _monster_drops(gd.version), rates(),
                   (prof or {}).get("bank"))

    kinds = sorted({r["kind"] for r in rows})
    c1, c2 = st.columns([4, 1])
    pick = c1.pills("Kind", kinds, selection_mode="multi", key="ct_kinds", label_visibility="collapsed")
    mine = c2.toggle("Only ones I have", key="ct_mine", disabled=prof is None)
    shown = [r for r in rows if (not pick or r["kind"] in pick) and (not mine or r["have"])]
    if not shown:
        st.info("You don't have any of those." if mine else "Nothing matches.")
        return

    # With a save: what your stacks are worth, and how much more you'd get by doing the right thing
    if prof:
        held = [r for r in rows if r["have"]]
        if held:
            extra = sum(max(r["stack_opened"], r["stack_sold"]) - r["stack_sold"] for r in held)
            m = st.columns(3)
            m[0].metric("Containers you have", f"{sum(r['have'] for r in held):,}",
                        help=f"{len(held)} kinds")
            m[1].metric("Worth if you open the right ones", f"{sum(max(r['stack_opened'], r['stack_sold']) for r in held):,.0f} GP")
            m[2].metric("More than selling them all", f"+{extra:,.0f} GP")

    VERDICT = {"Open": "📦 Open", "Sell": "💰 Sell", "Either": "≈ Either"}
    table = pd.DataFrame([{
        "": icon(r["name"]),
        "Container": r["name"], "Kind": r["kind"],
        "Opened (avg)": round(r["opened"]), "Sells for": r["sells_for"],
        "Best": VERDICT[r["verdict"]],
        "Difference": f"+{_gp(r['gain'])}" if r["verdict"] != "Either" else f"±{_gp(r['gain'])}",
        "Shop price": r["cost_text"],
        # text, so the ones you don't have stay blank instead of showing "None"
        **({"You have": f"{r['have']:,}" if r["have"] else "",
            "Your stack, opened": f"{r['stack_opened']:,.0f}" if r["have"] else ""} if prof else {}),
    } for r in shown])
    ev = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      key="ct_table", column_config={
                          "": st.column_config.ImageColumn(width="small"),
                          "Opened (avg)": st.column_config.NumberColumn(
                              format="localized", help="Average sell value of what's inside one."),
                          "Sells for": st.column_config.NumberColumn(format="localized",
                                                                     help="Selling it unopened."),
                          "Best": st.column_config.TextColumn(
                              help="Within 5% either way counts as Either."),
                          "Difference": st.column_config.TextColumn(help="GP more each, doing the best thing."),
                          "Shop price": st.column_config.TextColumn(width="medium",
                                                                    help="For packs the shop sells.")})
    st.caption("Opened values use bank sell prices for what's inside. Some contents (seeds, runes, ammo, "
               "bait) are often worth more to use than to sell, so opening can be better than it looks.")

    # The clicked container: what's inside
    sel = list(ev.selection.rows) if ev and ev.selection else []
    if not sel:
        return
    r = shown[sel[0]]
    st.subheader(f"Inside: {r['name']}")
    if r["per_token"] and not r["cost_is_gp"]:
        st.caption(f"From the shop for {r['cost_text']}: about **{r['per_token']:,.1f} GP of contents per "
                   f"{r['cost_text'].split(' ', 1)[1]}**.")
    elif r["per_token"] and r["cost_is_gp"]:
        st.caption(f"From the shop for {r['cost_text']}: you get back about **{r['per_token']:.0%}** of what "
                   "you pay, at sell prices.")
    inside = ct.contents(gd, r["item"])
    ev2 = st.dataframe(pd.DataFrame([{
        "": icon(c["name"]), "Item": c["name"],
        "Chance": "always" if c["always"] else dbx.one_in(c["chance"]),
        "%": c["chance"] * 100, "Amount (avg)": round(c["qty"], 1), "Each (GP)": round(c["each"]),
        "Share of value": round(c["value"]),
    } for c in inside]), hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        key=f"ct_inside_{r['item']}", column_config={
            "": st.column_config.ImageColumn(width="small"),
            "%": st.column_config.ProgressColumn(format="%.2f%%", min_value=0, max_value=100),
            "Each (GP)": st.column_config.NumberColumn(format="localized",
                                                      help="Sell price (a container inside: what it holds)."),
            "Share of value": st.column_config.NumberColumn(
                format="localized", help="Chance x amount x price: how much of the opened value comes from it.")})
    st.caption("One weighted roll from the table each time you open it, plus anything marked always. "
               "Click an item to open it.")
    s2 = list(ev2.selection.rows) if ev2 and ev2.selection else []
    memo = f"_ct_in_{r['item']}"
    if s2 and st.session_state.get(memo) != s2:
        st.session_state[memo] = s2
        open_item(inside[s2[0]]["item"])
    elif not s2:
        st.session_state[memo] = s2
