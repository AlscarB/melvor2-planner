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
    """The loaded save, or None if the visitor hasn't uploaded one.

    The raw save bytes are kept in the session too (still only in this
    visitor's session, never stored). When the planner code changes (an
    update was pushed), the save is read again with the new code, so new
    fields like quest progress show up without loading the save again."""
    raw = st.session_state.get("save_raw")
    if raw is not None and st.session_state.get("_save_parsed_with") != _STAMP["version"]:
        from planner.save_reader import read_save_bytes
        try:
            st.session_state["profile"] = read_save_bytes(raw)
        except Exception:      # noqa: BLE001 - keep the old reading if the new code can't
            pass
        st.session_state["_save_parsed_with"] = _STAMP["version"]
    return st.session_state.get("profile")


def remember_save(raw: bytes):
    """Read a save and keep its raw bytes for re-reading after updates."""
    from planner.save_reader import read_save_bytes
    st.session_state["profile"] = read_save_bytes(raw)
    st.session_state["save_raw"] = raw
    st.session_state["_save_parsed_with"] = _STAMP["version"]


def rank_overrides():
    """Guild ranks the visitor corrected by hand: {skill: rank_id}."""
    return st.session_state.setdefault("rank_overrides", {})


def rates():
    """Every action's rates for this visitor (base rates if no save).
    Recomputed only when the save or rank overrides change."""
    gd, limited = game_data()
    setup = farm_setup()
    key = (id(profile()), tuple(sorted(rank_overrides().items())), _STAMP["version"],
           setup["watered"], setup["compost"], tuple(setup["flowers"]))
    if st.session_state.get("_rates_key") != key:
        st.session_state["_rates"] = be.personal_rates(gd, profile(), rank_overrides(), limited=limited,
                                                       farm_setup=setup)
        st.session_state["_rates_key"] = key
    return st.session_state["_rates"]


# ---------------------------------------------------------------------
# Farming setup: plot things the rates need but the save can't pin down
# (they change every time you plant)
# ---------------------------------------------------------------------

def farm_setup():
    """{"watered": bool, "compost": item id or None, "flowers": [recipe ids]}.
    Defaults: plots watered, the best compost you have in your bank, no flowers."""
    if "farm_setup" not in st.session_state:
        st.session_state["farm_setup"] = {"watered": True, "compost": _best_compost(), "flowers": []}
    return st.session_state["farm_setup"]


def _farm_data():
    return (game_data()[0].combat.get("FarmingSetup") or {}).get("all") or {"Compost": {}, "Flowers": {}}


def _best_compost():
    """The compost in your bank with the biggest harvest bonus."""
    bank = (profile() or {}).get("bank", {})
    owned = [(sum(v for s, v in c["bonuses"] if s == "PercentProductQuantity"), cid)
             for cid, c in _farm_data()["Compost"].items() if bank.get(cid, 0) > 0]
    return max(owned)[1] if owned else None


def farm_setup_box():
    """The 'Farming setup' controls. Changing them reruns every rate."""
    data = _farm_data()
    cur = farm_setup()
    with st.expander("🌱 Farming setup (watering, compost, flowers)", expanded=True):
        st.caption("These change per plot in game, so set them to match what you do. Pests and disease "
                   "take their cut after every other bonus, like the game's Product Quantity Adjustment.")
        c1, c2, c3 = st.columns([1, 2, 3])
        watered = c1.checkbox("Plots watered", value=cur["watered"], help="+15 disease protection on "
                              "Allotments, Herbs, Trees, Orchard and Mill crops.")
        compost_ids = [None] + sorted(data["Compost"], key=lambda c: data["Compost"][c]["name"])

        def compost_label(c):
            if c is None:
                return "No compost"
            b = ", ".join(f"+{v:.0%} harvest" if s == "PercentProductQuantity" else f"{s} {v:+g}"
                          for s, v in data["Compost"][c]["bonuses"])
            return f"{data['Compost'][c]['name']} ({b})"
        compost = c2.selectbox("Compost", compost_ids, index=compost_ids.index(cur["compost"])
                               if cur["compost"] in compost_ids else 0, format_func=compost_label)
        flower_ids = sorted(data["Flowers"], key=lambda f: data["Flowers"][f]["name"])

        def flower_label(f):
            b = ", ".join(f"+{v:g} {'disease' if 'Disease' in s else 'pest'} protection" if "Protection" in s
                          else f"{v:+.0%} {re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', s).replace('Percent ', '').lower()}"
                          for s, v in data["Flowers"][f]["bonuses"])
            return f"{data['Flowers'][f]['name']} ({b})"
        flowers = c3.multiselect("Flowers fully grown", flower_ids, default=[f for f in cur["flowers"]
                                                                            if f in flower_ids],
                                 format_func=flower_label,
                                 help="A grown flower boosts every plot (e.g. Sunflower +20 disease protection).")
    new = {"watered": watered, "compost": compost, "flowers": flowers}
    if new != cur:
        st.session_state["farm_setup"] = new
        st.rerun()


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


# ---------------------------------------------------------------------
# Every source of every item (Item finder and Quests pages)
# ---------------------------------------------------------------------
# planner modules are imported INSIDE these functions so they always use
# the current code after _refresh_planner() reloads it.

@st.cache_resource(show_spinner=False)
def combat_data():
    from planner import combat as cb
    return cb.CombatData(game_data()[0])


@st.cache_data(ttl=3600, show_spinner=False)
def _shop_and_quests():
    provides = query("SELECT sp.purchase_id, p.name, p.buy_limit, sp.item_id, sp.qty "
                     "FROM shop_provides sp JOIN shop_purchase p ON p.purchase_id = sp.purchase_id")
    costs = query("SELECT purchase_id, cost_id, is_currency, qty FROM shop_cost")
    quests = query("SELECT qr.reward_id AS item_id, q.quest_id, q.name, qr.qty FROM quest_reward qr "
                   "JOIN quest q ON q.quest_id = qr.quest_id WHERE qr.is_currency = FALSE")
    return provides.to_dict("records"), costs.to_dict("records"), quests.to_dict("records")


def _combat_rows(cd):
    """Enemy and dungeon rows for your gear: the Combat page's chosen setup
    if you've picked one there, otherwise what you're wearing."""
    from planner import combat as cb
    prof = profile()
    if not prof:
        return None, None, "Load your save to see kill rates."
    gd = game_data()[0]
    setup = st.session_state.get("combat_setup")
    loadout = setup["loadout"] if setup else {s: v["item"] for s, v in prof.get("equipment", {}).items()
                                              if v.get("item") in cd.items}
    if not loadout.get("Weapon"):
        return None, None, "Equip a weapon (or use the Combat page's optimiser) to see kill rates."
    stance = (setup or {}).get("stance") or cd.weapon_stances(loadout["Weapon"])[0]
    spell = (setup or {}).get("spell")
    if spell is None and cd.weapon_style(loadout["Weapon"]) == "Magic":
        spells = cb.spells_for(cd, loadout["Weapon"], prof)
        spell = spells[0] if spells else None
    mods, xp_mods = cb.profile_mods(gd, prof, rank_overrides())
    enemies = cb.enemy_table(cd, gd, prof, loadout, stance, spell, (), mods, xp_mods, only_open=False)
    dungeons = cb.dungeon_table(cd, gd, prof, loadout, stance, spell, (), mods, xp_mods)
    where = "the gear you picked on the Combat page" if setup else "what you're wearing"
    return enemies, dungeons, f"Enemy and dungeon rates use {where}, no prayers."


def item_sources():
    """(sources by item, note about combat rates, enemy rows, dungeon rows).
    Worked out once per save / combat setup / code version (about half a second)."""
    from planner import sources as so
    prof = profile()
    setup = st.session_state.get("combat_setup")
    key = (id(prof), tuple(sorted(rank_overrides().items())), _STAMP["version"],
           repr(sorted((setup or {}).get("loadout", {}).items())), (setup or {}).get("stance"))
    if st.session_state.get("_src_key") != key:
        gd = game_data()[0]
        cd = combat_data()
        provides, costs, quests = _shop_and_quests()
        enemies, dungeons, note = _combat_rows(cd)
        srcs = so.all_sources(gd, rates(), so.shop_rows(provides, costs, gd, prof), quests,
                              enemies, dungeons, cd)
        st.session_state["_src"] = (srcs, note, enemies, dungeons)
        st.session_state["_src_key"] = key
    return st.session_state["_src"]
