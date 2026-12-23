"""
Astrology - every constellation's nodes, plus an advisor that tests each node
you could unlock next against YOUR rates and ranks them by how much they help.
"""
import pandas as pd
import streamlit as st

from common import page_title, setup_page, sidebar_status, pretty_stat, game_data, query, profile, rank_overrides, rates, be, icon

setup_page("Astrology", "✨")
gd, limited = game_data()
page_title("Astrology", art="Icons/Astrology")

# ---------------------------------------------------------------------
# 1. Node advisor (needs a save)
# ---------------------------------------------------------------------
st.header("Which node next?")
p = profile()
if not p:
    st.info("Load your save on the Home page and this section ranks every node you could unlock next "
            "by how much it speeds up the skill it boosts.")
else:
    st.markdown(
        "Every node you can unlock next, tested against your current rates. **XP gain** is how much faster "
        "your best repeatable action in that skill gets. Minor nodes unlock by count (your Nth minor node "
        "needs the Nth knowledge amount, and you pick which), and you get one major node per 4 minors.")
    key = (id(p), tuple(sorted(rank_overrides().items())))
    if st.session_state.get("_nodes_key") != key:
        with st.spinner("Testing every node against your rates..."):
            st.session_state["_nodes"] = be.node_options(gd, p, rank_overrides(), limited)
            st.session_state["_nodes_key"] = key
    options = st.session_state["_nodes"]

    focus = st.selectbox("Only nodes that help", ["Any skill"] + sorted(
        {s.strip() for o in options for s in o["skills"].split(",") if s.strip() and s.strip() != "-"}))
    rows = [o for o in options if focus == "Any skill" or focus in o["skills"]]
    rows.sort(key=lambda o: (-(o["best_xp_gain"] or 0), o["hours"]))

    table = pd.DataFrame([{
        "Constellation": o["constellation"], "Node": o["node"], "Type": o["type"],
        "Helps": o["skills"], "Bonus": pretty_stat(o["bonus"]),
        "XP gain": o["best_xp_gain"], "GP gain": o["best_gp_gain"],
        "Ready": "Now" if o["hours"] == 0 else f"{o['hours']:.1f} h of studying",
    } for o in rows])
    if table.empty:
        st.caption("No nodes available to unlock right now.")
    else:
        st.dataframe(table, hide_index=True, use_container_width=True, height=420,
                     column_config={"XP gain": st.column_config.NumberColumn(format="percent"),
                                    "GP gain": st.column_config.NumberColumn(format="percent")})
        st.caption("Blank gain = the node boosts something we don't model yet (combat, Ranching...) "
                   "or a bonus type that doesn't change XP or GP (e.g. healing). "
                   "'Ready' is how long studying that constellation takes at your knowledge rate.")

# ---------------------------------------------------------------------
# 2. Browse constellations
# ---------------------------------------------------------------------
st.header("Constellations")
cons = sorted(gd.constellations.values(), key=lambda c: c["sort_order"])
names = [f"{c['name']} (lvl {c['astro_level_req']})" for c in cons]
pick = cons[names.index(st.selectbox("Constellation", names))]
cid = pick["constellation_id"]

astro = {r["game_id"]: r for r in rates() if r["skill"] == "Astrology"}.get(cid)
state = (p or {}).get("astrology", {}).get(cid, {"knowledge": 0, "minor_nodes": [], "major_nodes": []})
c1, c2, c3, c4 = st.columns(4)
c1.metric("XP/hr", f"{astro['xp_hr']:,}" if astro else "-")
c2.metric("Knowledge/hr", f"{astro['extra'].get('knowledge_per_hr', 0):,.0f}" if astro else "-")
c3.metric("Your knowledge", f"{state['knowledge']:,.0f}" if p else "-")
c4.metric("Nodes unlocked", f"{len(state['minor_nodes'])} minor, {len(state['major_nodes'])} major" if p else "-")

nodes = query("SELECT node_id, node_type, unlock_order, unlock_knowledge, minors_needed, "
              "target_skill, stat_name, value, description FROM v_astrology_nodes "
              "WHERE constellation_id = %s ORDER BY node_type DESC, unlock_order", (cid,))
if not nodes.empty:
    have = set(state["minor_nodes"]) | set(state["major_nodes"])
    nodes["stat_name"] = nodes["stat_name"].map(pretty_stat)
    nodes.insert(0, "Unlocked", nodes["node_id"].map(lambda n: "✓" if n in have else ""))
    nodes.insert(1, "", nodes["target_skill"].map(lambda s: icon(s or "?", s)))
    st.dataframe(
        nodes.rename(columns={"node_id": "Node", "node_type": "Type", "unlock_order": "#",
                              "unlock_knowledge": "Knowledge for Nth unlock", "minors_needed": "Minors needed",
                              "target_skill": "Skill", "stat_name": "Bonus", "value": "Amount",
                              "description": "Description"}),
        hide_index=True, use_container_width=True, height=520,
        column_config={"": st.column_config.ImageColumn(width="small"),
                       "Amount": st.column_config.NumberColumn(format="%+g")})

sidebar_status()
