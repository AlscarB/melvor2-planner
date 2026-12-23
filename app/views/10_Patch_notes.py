"""
Patch notes - two views of each game update.

1. "What the devs said": our short summaries of the official patch notes
   (patchnotes/*.md, read by planner/devnotes.py), with the parts that change
   the planner listed first.
2. "What changed in the data": the field-by-field comparison below.

Every time the loader runs on a new game version it saves a snapshot of
the game data and compares it with the version before (planner/patchdiff.py),
field by field. This page shows those changes in plain English, grouped by
area, and can narrow them to things that affect YOU (actions you can do,
items you own, enemies you can fight, quests you haven't finished).
"""
import json

import pandas as pd
import streamlit as st

from common import setup_page, sidebar_status, query, rates, profile, item_sources
# planner/ is importable once common.py has run (it adds the project folder to the path)
from planner import patchdiff as pdiff
from planner import devnotes

setup_page("Patch notes", "📰")
st.title("Patch notes")

DEVS, DATA = "What the devs said", "What changed in the data"
# A button further down can switch the view; widgets can't be changed after
# they're drawn, so it sets "_pn_view_next" and we apply it here, before.
if "_pn_view_next" in st.session_state:
    st.session_state["pn_view"] = st.session_state.pop("_pn_view_next")
view = st.segmented_control("View", [DEVS, DATA], key="pn_view", default=DEVS,
                            label_visibility="collapsed") or DEVS
ALL_NOTES = devnotes.notes()


def _fmt_date(d):
    return f"{d.day} {d:%b %Y}" if d else "date unknown"    # e.g. 16 Dec 2026 (works on Windows too)


# ---------------------------------------------------------------------
# View 1: what the devs said
# ---------------------------------------------------------------------
if view == DEVS:
    st.caption("Short summaries of the official patch notes, with what changes in the planner listed "
               "first. Follow the link for the full notes.")
    if not ALL_NOTES:
        st.info("No patch summaries yet.")
        sidebar_status()
        st.stop()
    pick_note = st.selectbox("Update", range(len(ALL_NOTES)),
                             format_func=lambda i: f"{ALL_NOTES[i]['title']} · {_fmt_date(ALL_NOTES[i]['date'])}")
    note = ALL_NOTES[pick_note]
    bits = [f"Released {_fmt_date(note['date'])}"]
    if note["link"]:
        bits.append(f"[Official notes]({note['link']})")
    st.markdown(" · ".join(bits))
    if note["builds"]:
        st.caption(note["builds"])
    st.markdown(note["body"])
    st.caption("Written for this site in our own words. The official notes are the full and final word.")
    sidebar_status()
    st.stop()


# ---------------------------------------------------------------------
# View 2: what changed in the data
# ---------------------------------------------------------------------
st.caption("Worked out from the game data itself, so it catches quiet number changes that patch notes "
           "don't always mention. Visual-only changes (icons, text, sounds) are left out.")


@st.cache_data(ttl=3600, show_spinner=False)
def version_pairs():
    """Every version the site has loaded, paired with the one loaded before it,
    newest first, with how many things changed (0 if nothing did). Pairs with
    0 changes are kept so a hotfix that only touched the game's code still shows."""
    versions = query("SELECT version, first_loaded FROM version_log ORDER BY first_loaded")
    counts = query("SELECT from_version, to_version, COUNT(*) AS n FROM patch_change "
                   "GROUP BY from_version, to_version")
    n_for = {(r.from_version, r.to_version): int(r.n) for r in counts.itertuples()}
    pairs = []
    vs = list(versions.itertuples())
    for prev, cur in zip(vs, vs[1:]):
        pairs.append({"from_version": prev.version, "to_version": cur.version,
                      "n": n_for.get((prev.version, cur.version), 0), "loaded": cur.first_loaded})
    seen = {(p["from_version"], p["to_version"]) for p in pairs}
    loaded = {r.version: r.first_loaded for r in vs}
    for (f, t), n in n_for.items():          # any comparison made out of order
        if (f, t) not in seen:
            pairs.append({"from_version": f, "to_version": t, "n": n, "loaded": loaded.get(t)})
    pairs.sort(key=lambda p: p["loaded"] or pd.Timestamp.min, reverse=True)
    return pd.DataFrame(pairs)


@st.cache_data(ttl=3600, show_spinner=False)
def changes_for(frm, to):
    df = query("SELECT area, kind, object_id, name, change_type, fields_json FROM patch_change "
               "WHERE from_version = %s AND to_version = %s", (frm, to))
    return df.to_dict("records")


try:
    pairs = version_pairs()
except Exception:      # noqa: BLE001 - tables not there yet (loader not re-run since this was added)
    pairs = pd.DataFrame()
if pairs.empty:
    st.info("No patches to compare yet. The site has only seen one game version so far; once the game "
            "updates and the data is reloaded, the changes will show up here.")
    sidebar_status()
    st.stop()

labels = [f"{r.from_version} → {r.to_version} "
          f"({f'{r.n:,} change' + ('s' if r.n != 1 else '') if r.n else 'no data changes'})" for r in pairs.itertuples()]
pick = st.selectbox("Patch", range(len(labels)), format_func=lambda i: labels[i])
frm, to = pairs.iloc[pick]["from_version"], pairs.iloc[pick]["to_version"]
note = devnotes.for_version(ALL_NOTES, to)

if not int(pairs.iloc[pick]["n"]):
    st.info(f"**No game data changed between {frm} and {to}.** The update only changed the game's code "
            "(bug fixes, interface), which the planner doesn't read, so every number here stays the same.")
    if note and st.button(f"See what the devs said about v{note['version']}"):
        st.session_state["_pn_view_next"] = DEVS
        st.rerun()
    sidebar_status()
    st.stop()

if note:
    st.caption(f"Official notes for this update: {note['title']} (switch to \"{DEVS}\" above).")
rows = changes_for(frm, to)


# ---------------------------------------------------------------------
# "Affects me": things you can use right now
# ---------------------------------------------------------------------
def my_things():
    """{(kind, id)} that matter to this visitor."""
    prof = profile()
    if not prof:
        return set()
    mine = set()
    for r in rates():
        if r["can_do"]:
            kind, _, oid = r["action_id"].partition(":")
            mine.add((kind, oid))
    for i in prof.get("bank", {}):
        mine.add(("Item", i))
    for v in prof.get("equipment", {}).values():
        if v.get("item"):
            mine.add(("Item", v["item"]))
    _, _, enemies, dungeons = item_sources()
    for e in enemies or []:
        if e["unlocked"]:
            mine.add(("Enemy", e["enemy"]))
    for d in dungeons or []:
        if d["unlocked"]:
            mine.add(("Dungeon", d["dungeon"]))
    for qid, state in prof.get("quests", {}).items():
        if state not in ("Completed", "Claimed"):
            mine.add(("Quest", qid))
    return mine


# ---------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------
c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
areas = sorted({r["area"] for r in rows})
pick_areas = c1.multiselect("Areas", areas, default=areas)
types = c2.multiselect("Type", ["changed", "new", "removed"], default=["changed", "new", "removed"],
                       format_func=str.capitalize)
search = c3.text_input("Search", placeholder="e.g. Oak, Hobgolbin, Bronze")
mine_only = c4.checkbox("Affects me", value=False, disabled=profile() is None,
                        help="Only things you can do, own, fight or still have to finish. Needs your save.")
mine = my_things() if mine_only else set()

shown = [r for r in rows if r["area"] in pick_areas and r["change_type"] in types
         and (not search or search.lower() in r["name"].lower() or search.lower() in r["object_id"].lower())
         and (not mine_only or (r["kind"], r["object_id"]) in mine)]

m1, m2, m3 = st.columns(3)
m1.metric("Changed", sum(r["change_type"] == "changed" for r in shown))
m2.metric("New", sum(r["change_type"] == "new" for r in shown))
m3.metric("Removed", sum(r["change_type"] == "removed" for r in shown))

if not shown:
    st.info("Nothing matches those filters.")
    sidebar_status()
    st.stop()

# ---------------------------------------------------------------------
# One table per area
# ---------------------------------------------------------------------
TYPE_ICON = {"new": "🆕", "removed": "❌", "changed": "✏️"}
AREA_ORDER = ["Skills", "Combat", "Items", "Shop", "Quests", "Astrology", "Guild", "Other"]
for area in sorted({r["area"] for r in shown}, key=lambda a: AREA_ORDER.index(a) if a in AREA_ORDER else 99):
    part = [r for r in shown if r["area"] == area]
    st.subheader(f"{area} ({len(part)})")
    table = []
    for r in sorted(part, key=lambda r: (r["change_type"] != "changed", r["name"].lower())):
        fields = json.loads(r["fields_json"])
        lines = [pdiff.describe(f) for f in fields]
        what = {"new": "New", "removed": "Removed"}.get(r["change_type"]) or \
            (" · ".join(lines[:4]) + (f" · and {len(lines) - 4} more" if len(lines) > 4 else ""))
        table.append({"": TYPE_ICON[r["change_type"]], "Thing": r["name"],
                      "Type": pdiff._words(r["kind"]), "What changed": what})
    st.dataframe(pd.DataFrame(table), hide_index=True, use_container_width=True, column_config={
        "": st.column_config.TextColumn(width="small"),
        "Thing": st.column_config.TextColumn(width="medium"),
        "What changed": st.column_config.TextColumn(width="large"),
    })

# Full detail for anything with lots of changes
big = [r for r in shown if r["change_type"] == "changed" and len(json.loads(r["fields_json"])) > 4]
if big:
    with st.expander(f"Full detail for things with more than 4 changes ({len(big)})"):
        pick_big = st.selectbox("Thing", range(len(big)), format_func=lambda i: big[i]["name"])
        for f in json.loads(big[pick_big]["fields_json"]):
            st.markdown(f"- {pdiff.describe(f)}")

sidebar_status()
