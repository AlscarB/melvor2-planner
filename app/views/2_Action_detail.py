"""
Action detail - everything about one action: your rates, what goes in and
comes out per hour, and every bonus that changed it (or didn't).
"""
import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, pretty_stat, rates, icon, item_name, gp, need_save_note, farm_setup_box

setup_page("Action detail", "🔎")
st.title("Action detail")
need_save_note()

all_rates = rates()
by_id = {r["action_id"]: r for r in all_rates}
skills = sorted({r["skill"] for r in all_rates})

# ---- Pick an action (pre-filled when coming from Skill rates) ------------
current = by_id.get(st.session_state.get("detail_action")) or all_rates[0]
c1, c2 = st.columns(2)
skill = c1.selectbox("Skill", skills, index=skills.index(current["skill"]))
options = sorted([r for r in all_rates if r["skill"] == skill], key=lambda r: (r["level_req"], r["name"]))
names = [f"{r['name']} (lvl {r['level_req']})" for r in options]
idx = next((i for i, r in enumerate(options) if r["action_id"] == current["action_id"]), 0)
r = options[names.index(c2.selectbox("Action", names, index=idx))]
st.session_state["detail_action"] = r["action_id"]

# ---- Headline numbers ----------------------------------------------------
st.markdown(f'<img src="{icon(r["name"], r["skill"])}" width="48"> '
            f'<span style="font-size:1.6rem;font-weight:700;color:#f0c860">{r["name"]}</span>',
            unsafe_allow_html=True)
if r["unlock"] == "equip":
    st.info("Almost: " + "; ".join(r["missing"]))
elif r["unlock"] == "locked":
    st.warning("You can't do this yet. Still needed:\n\n" + "\n".join(f"- {m}" for m in r["missing"]))
if r["has_limited_input"]:
    st.warning("This needs an ingredient no skill can make (a boss drop or one-off item), "
               "so you probably can't do it for a full hour.")

per_hr = 3_600_000 / r["cycle_ms"]
m1, m2, m3, m4 = st.columns(4)
m1.metric("XP/hr", f"{r['xp_hr']:,}", f"{r['xp_hr'] - r['base_xp_hr']:+,} vs base")
m2.metric("GP/hr", gp(r["gp_hr"]), f"{gp(r['gp_hr'] - r['base_gp_hr'])} vs base")
# What one "action" means differs by skill
unit = {"Agility": "lap", "Hunting": "catch"}.get(r["skill"], "action")
m3.metric(f"Time per {unit}", f"{r['cycle_ms'] / 1000:.2f}s")
m4.metric(f"XP per {unit}", f"{r['xp_per_cycle']:.2f}")
if r["success_chance"] < 1:
    what = {"Agility": "Laps finished without a restart",
            "Hunting": "Chance to trap on the first try (it goes up after each miss; the rates include that)"}.get(
        r["skill"], "Success chance at your level")
    st.info(f"{what}: **{r['success_chance']:.0%}** (already included above).")
if r["note"]:
    st.caption(r["note"])
if skill == "Farming":
    farm_setup_box()
    if r["extra"].get("harvest") is not None:
        st.markdown(f"**Harvest per plot:** {r['extra']['harvest']:,} · pests {r['extra']['pest']} · "
                    f"disease {r['extra']['disease']} · **{1 - r['extra']['loss']:.0%}** kept "
                    "(the game's Product Quantity Adjustment)")

# Extra numbers some skills give, with friendly labels
EXTRA_LABELS = {
    "knowledge_per_hr": "Astrology Knowledge per hour",
    "laps_per_hr": "Laps per hour",
    "damage_per_hr": "Damage taken per hour (from failed obstacles; if your HP hits 0 you lose a toolbelt item)",
    "fails_per_lap": "Failed obstacles per lap",
    "rare_species_chance": "Rare species chance per catch",
    "journal_level": "Your journal level for this animal",
    "trap_attempts_per_catch": "Trap attempts per catch",
    "hits_per_ore": "Hits per ore (average)",
}
obstacles = None
for key, value in r["extra"].items():
    if key == "obstacles":
        obstacles = value
        continue
    if key in ("harvest", "loss", "pest", "disease"):
        continue                       # Farming: already shown in the harvest line above
    label = EXTRA_LABELS.get(key) or (key.replace("_xp_per_hr", " technique XP per hour").replace("_", " ").capitalize())
    if key == "main_technique":
        label = "Main technique (gets full technique XP, others in the course get 25%)"
    shown = f"{value:.1%}" if key == "rare_species_chance" else (value if isinstance(value, str) else f"{value:,}")
    st.caption(f"{label}: {shown}")

# Agility: each obstacle's chance, so you can see what's slowing the lap down
if obstacles:
    st.subheader("Obstacles")
    st.caption("A failed obstacle sends you back to the start (unless a retry bonus kicks in), "
               "so one low chance late in the lap costs a lot. Technique levels raise the chance; "
               "a shortcut makes it 100% and instant.")
    st.dataframe(pd.DataFrame(obstacles), hide_index=True, use_container_width=True,
                 column_config={"Success": st.column_config.ProgressColumn(format="%d%%", min_value=0, max_value=100),
                                "Seconds": st.column_config.NumberColumn(format="%.1f"),
                                "Shortcut": st.column_config.CheckboxColumn()})

# ---- Items in and out per hour ------------------------------------------
left, right = st.columns(2)
with left:
    st.subheader("Uses per hour")
    if r["inputs"] or r["coins_per_cycle"] < 0:
        rows = [{"": icon(item_name(i)), "Item": item_name(i), "Per hour": q * per_hr} for i, q in r["inputs"]]
        if r["coins_per_cycle"] < 0:
            rows.append({"": icon("GP"), "Item": "Gold Pieces", "Per hour": -r["coins_per_cycle"] * per_hr})
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                     column_config={"": st.column_config.ImageColumn(width="small"),
                                    "Per hour": st.column_config.NumberColumn(format="%.1f")})
    else:
        st.caption("Nothing. Free to do.")
with right:
    st.subheader("Makes per hour")
    rows = [{"": icon(item_name(i)), "Item": item_name(i), "Type": kind, "Chance": chance, "Per hour": q * per_hr}
            for i, kind, chance, q in r["outputs"]]
    if r["coins_per_cycle"] > 0:
        rows.append({"": icon("GP"), "Item": "Gold Pieces", "Type": "coins", "Chance": 1.0,
                     "Per hour": r["coins_per_cycle"] * per_hr})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                     column_config={"": st.column_config.ImageColumn(width="small"),
                                    "Chance": st.column_config.NumberColumn(format="percent"),
                                    "Per hour": st.column_config.NumberColumn(format="%.2f")})
    else:
        st.caption("No items, just XP.")

# ---- Bonuses -------------------------------------------------------------
st.subheader("Bonuses counted")
if r["bonuses_used"]:
    st.dataframe(pd.DataFrame([{"Bonus": pretty_stat(stat.split("@")[0]), "Amount": value, "From": label}
                               for stat, value, label in r["bonuses_used"]]),
                 hide_index=True, use_container_width=True,
                 column_config={"Amount": st.column_config.NumberColumn(format="%+.3f")})
    st.caption("Bonuses of the same type add together, then apply once, e.g. "
               "XP = (base + flat) x (1 + total %). That's how the game does it.")
else:
    st.caption("None (load a save to see yours).")

if r["bonuses_skipped"]:
    with st.expander(f"Bonuses you have that aren't counted yet ({len(r['bonuses_skipped'])})"):
        st.dataframe(pd.DataFrame([{"Bonus": pretty_stat(s), "From": label, "Why": why}
                                   for s, label, why in r["bonuses_skipped"]]),
                     hide_index=True, use_container_width=True)

sidebar_status()
