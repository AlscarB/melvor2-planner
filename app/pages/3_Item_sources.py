"""
Item sources - "where do I get X?" and "what uses X?".
Skill sources are ranked by how many you'd get per hour at YOUR rates.
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, game_data, rates, query, icon, item_name, gp, need_save_note

setup_page("Item sources", "🎒")
gd, _ = game_data()
st.title("Item sources")
need_save_note()

all_rates = rates()

# Only offer items that have at least one known source or use
shop_quest = query("SELECT * FROM v_item_sources WHERE source_type IN ('shop', 'quest')")
known = set(shop_quest["item_id"]) if not shop_quest.empty else set()
for r in all_rates:
    known.update(i for i, *_ in r["outputs"])
    known.update(i for i, _ in r["inputs"])
choices = sorted(known, key=lambda i: item_name(i).lower())
labels = [item_name(i) for i in choices]

default = st.session_state.get("source_item", "BirdNest")
pick = st.selectbox("Item", labels, index=choices.index(default) if default in choices else 0,
                    help="Start typing to search.")
item = choices[labels.index(pick)]
st.session_state["source_item"] = item
info = gd.items.get(item, {})
st.markdown(f'<img src="{icon(pick)}" width="48"> '
            f'<span style="font-size:1.5rem;font-weight:700;color:#f0c860">{pick}</span> '
            f'<span class="muted">sells for {gp(info.get("sell_gp", 0))} GP</span>', unsafe_allow_html=True)

# ---- From skills ------------------------------------------------------
st.subheader("Get it from skills")
rows = []
for r in all_rates:
    per_hr = 3_600_000 / r["cycle_ms"]
    for i, kind, chance, qty in r["outputs"]:
        if i == item and qty > 0:
            rows.append({"": icon(r["name"], r["skill"]), "Skill": r["skill"], "Action": r["name"],
                         "Level": r["level_req"], "Per hour": qty * per_hr, "Chance": chance, "Type": kind,
                         "Needs": ", ".join(r["missing_short"]),
                         "Can do": {"ok": "✓", "equip": "Equip item"}.get(r["unlock"], ""), "XP/hr": r["xp_hr"]})
if rows:
    df = pd.DataFrame(rows).sort_values("Per hour", ascending=False)
    st.dataframe(df, hide_index=True, use_container_width=True,
                 column_config={"": st.column_config.ImageColumn(width="small"),
                                "Per hour": st.column_config.NumberColumn(format="%.2f"),
                                "Chance": st.column_config.NumberColumn(format="percent"),
                                "XP/hr": st.column_config.NumberColumn(format="localized")})
    best = df[df["Can do"] == "✓"].head(1)
    if not best.empty:
        b = best.iloc[0]
        st.success(f"Best for you right now: **{b['Action']}** ({b['Skill']}), "
                   f"about **{b['Per hour']:.1f} per hour**.")
else:
    st.caption("No skill makes this (enemy drops are coming in a later update).")

# ---- Shop and quests --------------------------------------------------
other = shop_quest[shop_quest["item_id"] == item] if not shop_quest.empty else shop_quest
st.subheader("Shop and quests")
if other is not None and not other.empty:
    st.dataframe(other.rename(columns={"source_type": "Where", "source_name": "Name", "detail": "Details",
                                       "qty_per_cycle": "Quantity"})[["Where", "Name", "Details", "Quantity"]],
                 hide_index=True, use_container_width=True)
else:
    st.caption("Not sold in the shop or given by a quest.")

# ---- Used in ------------------------------------------------------------
st.subheader("Used in")
uses = []
for r in all_rates:
    per_hr = 3_600_000 / r["cycle_ms"]
    for i, qty in r["inputs"]:
        if i == item:
            uses.append({"": icon(r["name"], r["skill"]), "Skill": r["skill"], "Action": r["name"],
                         "Level": r["level_req"], "Uses per hour": qty * per_hr, "XP/hr": r["xp_hr"]})
if uses:
    st.dataframe(pd.DataFrame(uses).sort_values(["Skill", "Level"]), hide_index=True, use_container_width=True,
                 column_config={"": st.column_config.ImageColumn(width="small"),
                                "Uses per hour": st.column_config.NumberColumn(format="%.1f"),
                                "XP/hr": st.column_config.NumberColumn(format="localized")})
else:
    st.caption("Not used by any skill recipe.")

sidebar_status()
