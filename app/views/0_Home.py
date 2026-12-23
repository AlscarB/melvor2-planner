r"""
0_Home.py - the Home page of the website (app/Home.py is the router that
draws the top bar and runs whichever page you're on).

Visitors load their save here (upload the .sav file or paste the save
string). It's read in memory for their session only and never stored on the server; with
"Remember my save" ticked a copy stays in their own browser (app/browser_save.py).
Then they can correct their Mastery Guild ranks if our estimate is off.

Run locally (PowerShell, project folder, venv active):
    streamlit run app\Home.py
"""
import pandas as pd
import streamlit as st

import base64

from common import forget_save
from common import (setup_page, sidebar_status, game_data, profile, rank_overrides, icon, gp, be, SITE_NAME,
                    remember_save, FEEDBACK_URL)

setup_page("Home", "🏠")
gd, _ = game_data()

st.title(SITE_NAME)
st.markdown(
    "A free calculator for **Melvor Idle 2**: fastest XP, best money, cheapest XP per GP, "
    "where to get items, and which Astrology nodes are worth it. "
    "Load your save and every number uses **your** levels and bonuses."
)

from search_ui import search_box               # noqa: E402
search_box("home_search", big=True)

# Latest site update, from CHANGELOG.md
from planner import changelog as _cl          # noqa: E402 (planner/ is on the path once common runs)
_latest = _cl.load()
if _latest:
    _e = _latest[0]
    a_, b_ = st.columns([5, 1])
    a_.caption(f"🆕 Latest update ({_cl.nice_date(_e['date'])}): {_e['icon']} {_e['title']}")
    b_.page_link("views/15_Changelog.py", label="All updates")

# ---------------------------------------------------------------------
# Your dashboard (with a save) or Start here (without one)
# ---------------------------------------------------------------------
import dashboard_ui                              # noqa: E402
if profile():
    dashboard_ui.render()
else:
    with st.container(border=True):
        st.subheader("Start here")
        a, b = st.columns(2)
        a.markdown(
            "**1. Load your save** (below). Either upload your `.sav` file, or in the game click the "
            "**☰ menu** (top right, next to Character) → **Copy Save String to Clipboard**, then paste it "
            "into the Paste save string tab. Without a save you still get base rates.\n\n"
            "**2. Pick a skill on the left** (on a phone, tap the arrow at the top left). Each skill has "
            "its own page: your level and time to the next one, then every action ranked by fastest XP, "
            "best GP or cheapest XP, split into the game's own areas and categories.")
        b.markdown(
            "**Good first stops:**\n"
            "- **Money making**: your best GP per hour, plus farming, mill and ranch income on top\n"
            "- **All skills**: the fastest XP and best GP in every skill, side by side\n"
            "- **Item finder**: every way to get an item, and how long it takes to make from scratch\n"
            "- **Quests**: what to do next, and what each quest unlocks\n\n"
            f"Spotted a wrong number? [Tell me on GitHub]({FEEDBACK_URL}).")

# ---------------------------------------------------------------------
# 1. Load a save
# ---------------------------------------------------------------------
st.header("1. Load your save")
p = profile()
meta = st.session_state.get("save_meta") or {}
if p and meta.get("source") == "browser" and meta.get("when"):
    st.success(f"💾 Using your save from **{meta['when']}** (total level {meta.get('total_level', 0):,}), "
               "remembered in this browser. Load a newer one below whenever you like.")
st.markdown(
    '<p class="muted">Your save is only read in your own browser session and is never sent to or stored on '
    "our server. With <b>Remember my save</b> ticked, a copy stays in this browser's own storage until you "
    "load a newer save or press Forget.</p>", unsafe_allow_html=True)


def _remember_changed():
    """Unticked: wipe the copy in this browser now. Ticked: keep the current save."""
    import browser_save
    if not st.session_state.get("remember_save", True):
        browser_save.queue_clear()
    elif st.session_state.get("save_raw") is not None:
        browser_save.queue_save(st.session_state["save_raw"],
                                sum(sk["level"] for sk in st.session_state["profile"]["skills"].values()))


st.checkbox("Remember my save on this browser", value=True, key="remember_save", on_change=_remember_changed,
            help="Untick on a shared or public computer.")

with st.expander("Load a newer save" if p else "Load your save", expanded=not p):
    tab_file, tab_text = st.tabs(["Upload .sav file", "Paste save string"])
    with tab_file:
        st.caption(r"On Windows (Steam) saves are in "
                   r"`%AppData%\Games By Malcs\Melvor Idle 2\steam\<your id>\saves`")
        upload = st.file_uploader("Save file", type=["sav"], label_visibility="collapsed")
        if upload is not None and st.session_state.get("_loaded_name") != upload.name + str(upload.size):
            try:
                remember_save(upload.getvalue())
                st.session_state["_loaded_name"] = upload.name + str(upload.size)
                st.session_state["rank_overrides"] = {}
                st.rerun()                     # so the browser gets its copy straight away
            except Exception as e:  # noqa: BLE001
                st.error(f"Couldn't read that save ({e}). Is it a Melvor Idle 2 .sav file?")
    with tab_text:
        st.caption("In the game: the ☰ menu at the top right (next to Character) → Copy Save String to Clipboard.")
        text = st.text_area("Save string", height=120, placeholder="Paste the save string here...",
                            label_visibility="collapsed")
        # Not disabled while empty: a pasted value only reaches the app when the box loses
        # focus, so a disabled button would swallow the first click.
        if st.button("Load save string"):
            if not text.strip():
                st.warning("Paste your save string into the box first.")
            else:
                try:
                    # Same file as the .sav, just written out as base64 text
                    remember_save(base64.b64decode("".join(text.split())))
                    st.session_state["rank_overrides"] = {}
                    st.rerun()
                except Exception as e:  # noqa: BLE001
                    st.error(f"Couldn't read that save string ({e}).")

p = profile()
if p and st.button("Forget my save", help="Removes it from this session and from this browser."):
    forget_save()
    st.rerun()

if not p:
    st.info("No save loaded yet. You can still browse every page; it'll show base rates "
            "(no bonuses, everything unlocked).")
    sidebar_status()
    st.stop()

if p["errors"]:
    st.warning("Some parts of the save couldn't be read (the game may have changed its format): "
               + "; ".join(p["errors"]))

# ---------------------------------------------------------------------
# 2. Summary of what we read
# ---------------------------------------------------------------------
st.header("2. What we read")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total level", f"{sum(s['level'] for s in p['skills'].values()):,}")
c2.metric("Gold", gp(p["wallet"].get("GoldPieces", 0)))
c3.metric("Bank items", f"{len(p['bank']):,}")
done = sum(1 for s in p["quests"].values() if s in ("Completed", "Claimed"))
c4.metric("Quests done", done)

levels = pd.DataFrame(
    [{"": icon(s, s), "Skill": s, "Level": v["level"], "XP": round(v["xp"])}
     for s, v in sorted(p["skills"].items(), key=lambda kv: -kv[1]["xp"])])
st.dataframe(levels, hide_index=True, width="stretch", height=300,
             column_config={"": st.column_config.ImageColumn(width="small"),
                            "XP": st.column_config.NumberColumn(format="localized")})

# ---------------------------------------------------------------------
# 3. Mastery Guild ranks (estimated, editable)
# ---------------------------------------------------------------------
st.header("3. Mastery Guild ranks")
st.markdown(
    "We work these out from your task progress. Most match the game exactly, but a few task types "
    "(like some Hunting and Agility ones) can't be checked from the save. "
    "**If any rank is wrong, change it here** and every page updates.")

overrides = rank_overrides()
cols = st.columns(3)
for n, skill in enumerate(sorted(gd.guild_ranks)):
    ranks = gd.guild_ranks[skill]
    est, pts, total, unknown = be.guild_rank(gd, p, skill)
    names = [r["name"] for r in ranks]
    current = overrides.get(skill, est["rank_id"])
    idx = next((i for i, r in enumerate(ranks) if r["rank_id"] == current), 0)
    label = f"{skill} ({pts}/{total} pts" + (f", {unknown} unchecked" if unknown else "") + ")"
    choice = cols[n % 3].selectbox(label, names, index=idx, key=f"rank_{skill}")
    chosen = ranks[names.index(choice)]["rank_id"]
    if chosen != est["rank_id"]:
        overrides[skill] = chosen
    else:
        overrides.pop(skill, None)

st.success("All set. Pick a skill on the left, or a page from the top bar. "
           "**Money making** and **All skills** are good places to start.")

st.divider()
_upd = _cl.nice_date(_latest[0]["date"]) if _latest else "-"
st.caption(f"{SITE_NAME} · site updated {_upd} · game data v{gd.version} · your save never leaves this browser · "
           f"unofficial fan site, not affiliated with Games by Malcs · [feedback]({FEEDBACK_URL})")
sidebar_status()
