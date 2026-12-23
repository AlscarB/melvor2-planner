"""
Quests - where you're up to, what's blocking you, and what to do next.

  1. What to do next:  quests you can start or continue, with time left at
                       your rates and what finishing them unlocks
  2. All quests:       every quest by category with its status
  3. Quest detail:     requirements, each step and task with your progress,
                       how to do each task and roughly how long, rewards,
                       and everything the quest unlocks

The logic is in planner/quests.py. Quest dialogue is left out on purpose
(spoilers, and it's the developer's writing).
"""
import pandas as pd
import streamlit as st

from common import page_title
from common import (setup_page, sidebar_status, game_data, rates, profile, rank_overrides, query, icon,
                    need_save_note, item_sources, game_art)
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import quests as qs

setup_page("Quests", "📜")
gd, _ = game_data()
page_title("Quests", art="Icons/Quests")
st.caption("Times are estimates at your current rates. They're rough for anything only available during "
           "the quest itself.")
need_save_note()
prof = profile()
if prof and "quest_progress" not in prof:
    # Loaded before quest progress was read from saves: tell them to load it again
    st.warning("Your save was loaded before the site could read quest progress, so every step shows as "
               "not started. Load your save again on the Home page to fix it.")


# What each quest unlocks only depends on game data, so work it out once
@st.cache_data(ttl=3600, show_spinner=False)
def all_unlocks(_gd, version_key):
    shop_reqs = query("SELECT r.owner_id, s.name, r.target_id FROM requirement r "
                      "JOIN shop_purchase s ON s.purchase_id = r.owner_id "
                      "WHERE r.owner_type = 'shop' AND r.req_type = 'QuestComplete'").to_dict("records")
    return {q["id"]: qs.unlocks(q, _gd, shop_reqs) for q in qs.quests(_gd)}


with st.spinner("Checking every quest..."):
    unlock_map = all_unlocks(gd, len(gd.actions))
    sources, combat_note, enemies, dungeons = item_sources()
    ctx = {"gd": gd, "bank": (prof or {}).get("bank", {}), "rates": rates(), "sources": sources,
           "enemies": {r["enemy"]: r for r in (enemies or [])},
           "dungeons": {d["dungeon"]: d for d in (dungeons or [])},
           "style": None}
    if prof and prof.get("equipment", {}).get("Weapon", {}).get("item"):
        from common import combat_data
        ctx["style"] = combat_data().weapon_style(prof["equipment"]["Weapon"]["item"])

all_q = qs.quests(gd)
rows = []
for q in all_q:
    stat, detail, blockers = qs.status(q, prof, gd, rank_overrides())
    rows.append({"q": q, "status": stat, "detail": detail, "blockers": blockers})

STATUS_ORDER = {"Rewards waiting": 0, "In progress": 1, "Can start": 2, "Locked": 3, "Done": 4,
                "Unknown": 5, "Coming soon": 6}
STATUS_ICON = {"Done": "✅", "Rewards waiting": "🎁", "In progress": "⏳", "Can start": "▶️", "Locked": "🔒",
               "Coming soon": "🚧", "Unknown": "❔"}


def hours_text(h, unknown):
    if h is None:
        return "?"
    txt = "<1 min" if 0 < h * 60 < 1 else f"{h * 60:.0f} min" if h < 1 else f"{h:.1f} hrs"
    return txt + (f" + {unknown} unknown" if unknown else "")


def unlock_summary(u):
    parts = []
    for key, label in (("Combat", "area"), ("Quests", "quest"), ("Actions", "action"), ("Shop", "shop item")):
        if u.get(key):
            n = len(u[key])
            parts.append(f"{n} {label}{'s' if n != 1 else ''}")
    return ", ".join(parts)


# =====================================================================
# Summary
# =====================================================================
real = [r for r in rows if r["status"] != "Coming soon"]
if prof:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Done", f"{sum(r['status'] == 'Done' for r in real)} / {len(real)}")
    c2.metric("In progress", sum(r["status"] == "In progress" for r in real))
    c3.metric("Can start", sum(r["status"] == "Can start" for r in real))
    c4.metric("Rewards waiting", sum(r["status"] == "Rewards waiting" for r in real),
              help="Finished but the rewards haven't been claimed in game yet.")

# =====================================================================
# 1. What to do next
# =====================================================================
st.header("1. What to do next")
if not prof:
    st.info("Load your save on the Home page to see where you're up to.")
else:
    nxt = []
    for r in rows:
        if r["status"] not in ("Rewards waiting", "In progress", "Can start"):
            continue
        d = qs.quest_detail(r["q"], prof, gd, ctx)
        r["detail_obj"] = d
        nxt.append({
            "": STATUS_ICON[r["status"]], "Quest": r["q"]["name"], "Type": r["q"]["category_name"],
            "Status": r["status"] + (f" ({r['detail']})" if r["status"] == "In progress" else ""),
            "Tasks left": d["open"], "Time left": hours_text(d["hours_left"], d["unknown"]),
            "_sort": (STATUS_ORDER[r["status"]], d["hours_left"] + 2 * d["unknown"]),
            "Unlocks": unlock_summary(unlock_map.get(r["q"]["id"], {})) or "-",
        })
    if not nxt:
        st.success("Nothing to start right now. Check the locked quests below for what's in the way.")
    else:
        df = pd.DataFrame(sorted(nxt, key=lambda x: x["_sort"])).drop(columns=["_sort"])
        st.dataframe(df, hide_index=True, use_container_width=True, column_config={
            "": st.column_config.TextColumn(width="small"),
            "Time left": st.column_config.TextColumn(help="At your rates. 'Unknown' = tasks with no estimate "
                                                          "(quest-only enemies, events)."),
            "Unlocks": st.column_config.TextColumn(width="medium"),
        })
        st.caption("Sorted: rewards to claim first, then quests you're on, then quickest to finish. "
                   "Pick one below for the full breakdown.")

# =====================================================================
# 2. All quests
# =====================================================================
st.header("2. All quests")
f1, f2 = st.columns(2)
hide_done = f1.checkbox("Hide finished quests", value=False)
show_soon = f2.checkbox("Show 'coming soon' quests", value=False,
                        help="Placeholder quests in the game files that aren't released yet: MQ18 onwards, "
                             "and the side quests (all 'hand in 1 Normal Log and 1 Oak Log' for 69 GP so far).")
cat_order = []
for r in rows:
    if r["q"]["category_name"] not in cat_order:
        cat_order.append(r["q"]["category_name"])
table = []
for r in rows:
    if hide_done and r["status"] == "Done":
        continue
    if not show_soon and r["status"] == "Coming soon":
        continue
    table.append({"": STATUS_ICON.get(r["status"], ""), "Quest": r["q"]["name"],
                  "Type": r["q"]["category_name"], "Status": r["status"],
                  "Where you're up to / what's blocking": r["detail"],
                  "Steps": len(r["q"]["raw"].get("Steps", [])),
                  "_cat": cat_order.index(r["q"]["category_name"]),
                  "_order": list(gd.combat["Quest"]).index(r["q"]["id"])})
if table:
    st.dataframe(pd.DataFrame(sorted(table, key=lambda x: (x["_cat"], x["_order"]))).drop(columns=["_cat", "_order"]),
                 hide_index=True, use_container_width=True,
                 column_config={"": st.column_config.TextColumn(width="small"),
                                "Where you're up to / what's blocking": st.column_config.TextColumn(width="large")})

# =====================================================================
# 3. Quest detail
# =====================================================================
st.header("3. Quest detail")
pickable = [r for r in rows if r["status"] != "Coming soon"]
pickable.sort(key=lambda r: (STATUS_ORDER[r["status"]], cat_order.index(r["q"]["category_name"])))
names = [f"{STATUS_ICON.get(r['status'], '')} {r['q']['name']} ({r['q']['category_name']})" for r in pickable]
want = st.session_state.pop("quest_pick", None)          # from the search box
if want:
    hit = next((i for i, x in enumerate(pickable) if x["q"]["id"] == want), None)
    if hit is not None:
        st.session_state["quest_pick_i"] = hit
pick = st.selectbox("Quest", range(len(pickable)), format_func=lambda i: names[i], key="quest_pick_i")
r = pickable[pick]
q = r["q"]
d = r.get("detail_obj") or qs.quest_detail(q, prof, gd, ctx)

st.subheader(q["name"])
st.markdown(f"**{q['category_name']}** · {STATUS_ICON.get(r['status'], '')} {r['status']}"
            + (f" · {r['detail']}" if r["detail"] else ""))
desc = q["raw"].get("Description") or ""
if desc:
    st.caption(qs._clean(desc))
# Who you meet: NPC portraits, only when the game art is switched on
_art = game_art()
_npcs = _art.quest_npcs(q["id"]) if _art else []
if _npcs:
    st.markdown('<div style="display:flex;gap:14px;flex-wrap:wrap;margin:4px 0 10px">' + "".join(
        f'<div style="text-align:center;width:84px"><img src="{url}" width="72" style="border-radius:8px">'
        f'<div style="font-size:0.8rem;opacity:.85">{name}</div></div>' for _, name, url in _npcs)
        + "</div>", unsafe_allow_html=True)

left, right = st.columns([3, 2])
with left:
    reqs = qs.requirement_lines(q, prof, gd, rank_overrides())
    if reqs:
        st.markdown("**Requirements**")
        for label, text, met in reqs:
            mark = {True: "✅", False: "❌", None: "❔"}[met]
            st.markdown(f"{mark} {text}" + (" *(recommended)*" if label == "Recommended" else ""))
        if any(met is None for _, _, met in reqs):
            st.caption("❔ = the save can't tell (e.g. 'must be able to beat a level 40 enemy'). "
                       "Check the Combat page's Best enemies tab.")
with right:
    st.markdown("**Rewards**")
    for text, item in qs.rewards(q, gd):
        st.markdown(f"- {text}")
    u = unlock_map.get(q["id"], {})
    if u:
        st.markdown("**Finishing it unlocks**")
        for key in ("Combat", "Quests", "Actions", "Shop"):
            if u.get(key):
                st.markdown(f"- *{key}:* " + ", ".join(u[key]))
        if u.get("During the quest"):
            with st.expander(f"Only available during this quest ({len(u['During the quest'])})"):
                st.write(", ".join(u["During the quest"]))

if r["status"] not in ("Done", "Rewards waiting"):
    st.markdown(f"**Time left at your rates:** {hours_text(d['hours_left'], d['unknown'])}"
                f" ({d['open']} task{'s' if d['open'] != 1 else ''} to go)")

STEP_ICON = {"Done": "✅", "Current": "⏳", "Not yet": "⬜"}
for step in d["steps"]:
    st.markdown(f"#### {STEP_ICON[step['state']]} Step {step['no']}")
    if step["description"]:
        st.caption(qs._clean(step["description"]))
    if not step["lines"]:
        st.caption("Talk to the quest giver.")
        continue
    lines = []
    for ln in step["lines"]:
        if ln["have"] is None:
            prog = "✓" if ln["done"] else ""
        elif ln["kind"] == "hand in":
            prog = "Handed in" if ln["done"] else f"have {ln['have']:,.0f} / {ln['need']:,}"
        else:
            prog = f"{ln['have']:,.0f} / {ln['need']:,}"
        if ln["done"]:
            time = ""
        elif ln["hours"] is None:
            time = "?"
        else:
            parts = [hours_text(ln["hours"], 0)] if ln["hours"] > 0 else []
            if ln["wait"]:
                parts.append(ln["wait"])
            time = " + ".join(parts) or "-"
        lines.append({"": "✅" if ln["done"] else "", "Task": ln["text"], "Progress": prog,
                      "How": ln["how"], "Time": time})
    st.dataframe(pd.DataFrame(lines), hide_index=True, use_container_width=True, column_config={
        "": st.column_config.TextColumn(width="small"),
        "Task": st.column_config.TextColumn(width="medium"),
        "How": st.column_config.TextColumn(width="large"),
    })

if prof and any(ln["kind"] == "goal" and "Kill" in ln["text"] and not ln["done"]
                for s in d["steps"] for ln in s["lines"]):
    st.caption(combat_note)
st.caption("'Gain' tasks only count items you get after the task starts, so your bank doesn't help with those. "
           "Hand-ins do use your bank.")

sidebar_status()
