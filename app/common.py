"""
common.py - shared bits every page of the website uses:
  - the database connection and cached game data
  - the visitor's save (kept in their browser session only)
  - formatting helpers, stand-in icons and the colour theme

Streamlit runs each page file top to bottom on every click, so anything slow
(database reads, rate maths) is cached here and reused.
"""
import re
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

# Make the shared 'planner' package importable when Streamlit runs app/ files
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
PLANNER_DIR = ROOT / "planner"


# ---------------------------------------------------------------------
# Picking up changes to planner/ without a reboot
#
# Streamlit only reloads files inside app/. The planner/ folder sits next
# to it, so after a push the site kept running the OLD planner code until
# you hit Reboot (the Elk and Combat bugs). So: remember when each
# planner/*.py file was last changed, and when any of them changes, throw
# the old modules away, clear the caches, and rerun the page. The rerun
# imports the new code.
# ---------------------------------------------------------------------

def _planner_stamp():
    """(file name, last-changed time) for every planner/*.py file."""
    return tuple(sorted((f.name, f.stat().st_mtime_ns) for f in PLANNER_DIR.glob("*.py")))


def _forget_planner():
    """Drop every planner module so the next import reads the files again."""
    for name in [n for n in sys.modules if n == "planner" or n.startswith("planner.")]:
        del sys.modules[name]
    st.cache_resource.clear()     # cached game data was built by the old code
    st.cache_data.clear()


# If planner modules are already loaded while THIS file is being imported,
# common.py itself was just changed and reloaded: start fresh too.
if any(n.startswith("planner.") for n in sys.modules):
    _forget_planner()
_STAMP = {"files": _planner_stamp(), "version": 0}

from planner.db import connect                      # noqa: E402
from planner.gamedata import load_gamedata          # noqa: E402
from planner import bonus_engine as be              # noqa: E402
from planner.icons import icon_data_uri             # noqa: E402

SITE_NAME = "Melvor Idle 2 Planner"


# ---------------------------------------------------------------------
# Database and game data (shared by every visitor, cached on the server)
# ---------------------------------------------------------------------

def _settings():
    """Online, the database login lives in Streamlit's secrets.
    On your PC it comes from .env instead (planner/db.py reads that)."""
    try:
        if "TIDB_HOST" in st.secrets:
            return {k: str(v) for k, v in st.secrets.items() if k.startswith("TIDB_")}
    except Exception:  # noqa: BLE001 - no secrets file locally is fine
        pass
    return None


@st.cache_resource(show_spinner="Loading game data...")
def game_data():
    """Read the whole game data set once per server start (a few MB).
    Also works out which items no skill can make, for the 'limited' filter."""
    conn = connect(_settings())
    try:
        gd = load_gamedata(conn)
    finally:
        conn.close()
    return gd, be.limited_items(gd)


@st.cache_data(ttl=3600, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a read-only query and return a table. Cached for an hour."""
    conn = connect(_settings())
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [c[0] for c in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        conn.close()


# ---------------------------------------------------------------------
# The visitor's save (lives only in their session, never stored)
# ---------------------------------------------------------------------

def profile():
    """The loaded save, or None if the visitor hasn't uploaded one."""
    return st.session_state.get("profile")


def rank_overrides():
    """Guild ranks the visitor corrected by hand: {skill: rank_id}."""
    return st.session_state.setdefault("rank_overrides", {})


def rates():
    """Every action's rates for this visitor (base rates if no save).
    Recomputed only when the save or rank overrides change."""
    gd, limited = game_data()
    key = (id(profile()), tuple(sorted(rank_overrides().items())), _STAMP["version"])
    if st.session_state.get("_rates_key") != key:
        st.session_state["_rates"] = be.personal_rates(gd, profile(), rank_overrides(), limited=limited)
        st.session_state["_rates_key"] = key
    return st.session_state["_rates"]


# ---------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------

def icon(name, skill=None):
    """Stand-in icon as an image link Streamlit tables can show."""
    return icon_data_uri(name, skill, size=32)


def item_name(item_id):
    gd, _ = game_data()
    return (gd.items.get(item_id) or {}).get("name", item_id)


def gp(n):
    """1234567 -> '1.23M', 4500 -> '4.5K', for compact tables."""
    if n is None:
        return ""
    a = abs(n)
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= size:
            return f"{n / size:.2f}".rstrip("0").rstrip(".") + suffix
    return f"{n:,.0f}"


def _refresh_planner():
    """If any planner/*.py file changed since we loaded it, reload and rerun."""
    global connect, load_gamedata, be, icon_data_uri
    files = _planner_stamp()
    if files == _STAMP["files"]:
        return
    _STAMP["files"] = files
    _STAMP["version"] += 1            # makes every visitor's cached rates go stale
    _forget_planner()
    from planner.db import connect                      # noqa: F811 - new code
    from planner.gamedata import load_gamedata          # noqa: F811
    from planner import bonus_engine as be              # noqa: F811
    from planner.icons import icon_data_uri             # noqa: F811
    st.rerun()                        # the page's own planner imports pick up the new code


def setup_page(title, icon_emoji):
    """Same look on every page. Call first on each page, and call
    sidebar_status() last (so it reflects a save loaded on this click)."""
    _refresh_planner()
    st.set_page_config(page_title=f"{title} | {SITE_NAME}", page_icon=icon_emoji, layout="wide")
    st.markdown(THEME_CSS, unsafe_allow_html=True)


def sidebar_status():
    """Save status and credits in the sidebar."""
    gd, _ = game_data()
    with st.sidebar:
        p = profile()
        if p:
            total = sum(s["level"] for s in p["skills"].values())
            st.success(f"Save loaded: total level {total:,}")
        else:
            st.info("No save loaded: showing base rates. Load one on the Home page.")
        st.caption(f"Game data v{gd.version}. Unofficial fan site, not affiliated with Games by Malcs.")


def pretty_stat(name):
    """'PercentXPGained' -> 'Percent XP Gained' (bonus names come from the game data)."""
    if not name:
        return ""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def need_save_note():
    if not profile():
        st.caption("These are **base rates** (no bonuses, every action unlocked). "
                   "Load your save on the Home page to see your own.")


# Dark brown and gold, loosely matching the game's UI
THEME_CSS = """
<style>
  h1, h2, h3 { color: #f0c860 !important; letter-spacing: .3px; }
  [data-testid="stMetricValue"] { color: #f0c860; }
  [data-testid="stSidebar"] { border-right: 2px solid #4a3a22; }
  div[data-testid="stExpander"] { border: 1px solid #4a3a22; border-radius: 8px; }
  .muted { color: #a89878; font-size: .9rem; }
</style>
"""
