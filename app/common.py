"""
common.py - shared bits every page of the website uses:
  - the database connection and cached game data
  - the visitor's save (kept in their browser session only)
  - formatting helpers, stand-in icons and the colour theme

Streamlit runs each page file top to bottom on every click, so anything slow
(database reads, rate maths) is cached here and reused.
"""
import os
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
# The visitor's save (in their session; a copy can stay in THEIR browser,
# see browser_save.py; never stored on the server)
# ---------------------------------------------------------------------

def profile():
    """The loaded save, or None if the visitor hasn't uploaded one.

    The raw save bytes are kept in the session too (still only in this
    visitor's session, never stored on the server). When the planner code changes (an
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
    base = st.session_state.get("profile")
    tries = st.session_state.get("loadout_try") or {}
    if not base or not tries:
        return base
    # "Try it" on a skill's loadout: the same save with those toolbelt swaps.
    # Kept as one object per (save, swaps) so the rates cache stays valid.
    key = (id(base), tuple(sorted((sk, tuple(sorted(v.items()))) for sk, v in tries.items())))
    if st.session_state.get("_try_key") != key:
        from planner.loadout import _with
        p = base
        for sk, swaps in tries.items():
            p = _with(p, sk, swaps)
        st.session_state["_try_profile"], st.session_state["_try_key"] = p, key
    return st.session_state["_try_profile"]


def save_profile():
    """The save exactly as loaded, ignoring any loadout you're trying on."""
    profile()
    return st.session_state.get("profile")


def remember_save(raw: bytes, store: bool = True):
    """Read a save and keep its raw bytes for re-reading after updates.
    store=True also keeps a copy in the visitor's own browser (browser_save.py)
    so it's still there next visit; False when it just came FROM the browser."""
    from planner.save_reader import read_save_bytes
    st.session_state["profile"] = read_save_bytes(raw)
    st.session_state["save_raw"] = raw
    st.session_state["_save_parsed_with"] = _STAMP["version"]
    for k in ("_rates", "_rates_key", "_try_key"):          # anything worked out from the old save
        st.session_state.pop(k, None)
    if store:
        import browser_save
        total = sum(sk["level"] for sk in st.session_state["profile"]["skills"].values())
        browser_save.queue_save(raw, total)
        st.session_state["save_meta"] = {"total_level": total, "source": "upload"}


def forget_save():
    """Drop the save from this session AND from the browser."""
    import browser_save
    for k in ("profile", "save_raw", "rank_overrides", "_loaded_name", "_rates", "_rates_key",
              "_try_key", "_try_profile", "loadout_try"):
        st.session_state.pop(k, None)
    st.session_state["_bs_forgot"] = True
    browser_save.queue_clear()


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

def _save_token():
    """Changes whenever a different save is loaded (or none)."""
    return st.session_state.get("_loaded_name") or str(len(st.session_state.get("save_raw") or b""))


def _farm_from_save():
    """Your farm as the save has it: watered if most growing crops are,
    the compost used most, and flowers that are fully grown (giving their bonus).
    None if the save has no farm plots."""
    plots = (profile() or {}).get("farm_plots") or {}
    crops = [v for v in plots.values() if v["state"] in ("Growing", "Grown", "Regrowing")
             and not v["recipe"] in _farm_data()["Flowers"] and v["recipe"] != "Compost"]
    if not plots:
        return None
    composts = [v["compost"] for v in crops if v["compost"]]
    return {"watered": sum(v["watered"] for v in crops) * 2 >= len(crops) if crops else True,
            "compost": max(set(composts), key=composts.count) if composts else _best_compost(),
            "flowers": sorted({v["recipe"] for v in plots.values() if v["state"] == "ProvidingBonus"
                               and v["recipe"] in _farm_data()["Flowers"]})}


def farm_setup():
    """{"watered": bool, "compost": item id or None, "flowers": [recipe ids]}.
    Defaults come from your save's plots (watering, compost, grown flowers);
    without one: plots watered, the best compost in your bank, no flowers."""
    token = _save_token()
    if st.session_state.get("_farm_setup_for") != token:
        st.session_state["farm_setup"] = _farm_from_save() or {"watered": True, "compost": _best_compost(),
                                                               "flowers": []}
        st.session_state["_farm_setup_for"] = token
    return st.session_state["farm_setup"]


def farm_plot_counts():
    """{plot type: plots you've bought} from the save, or None without one."""
    plots = (profile() or {}).get("farm_plots") or {}
    if not plots:
        return None
    info = game_data()[0].combat.get("FarmingPlot") or {}
    out = {}
    for pid, v in plots.items():
        cat = (info.get(pid) or {}).get("Category", "").split(":", 1)[-1]
        if cat and v["state"] != "Locked":
            out[cat] = out.get(cat, 0) + 1
    return out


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

# ---------------------------------------------------------------------
# Game art switch
# ICON_MODE = "game" in the Streamlit secrets (or ICON_MODE=game in .env on your PC)
# shows the game's own pictures
# (made by loader/build_icons.py into app/static/game/); anything else, or no
# setting, shows the stand-in badges. To turn the art off on the live site:
# share.streamlit.io -> the app -> Settings -> Secrets -> ICON_MODE = "placeholder",
# then reboot the app. A picture that's missing falls back to its badge.
# ---------------------------------------------------------------------
ART_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "game")
ART_CREDIT = ("Game art © Games by Malcs / Jagex, used with permission. "
              "This site is an unofficial fan project.")


def _icon_mode():
    """"game" or "placeholder". Read from the Streamlit secrets (the live site) or,
    on your PC, from .env (ICON_MODE=game). Anything else means placeholders."""
    try:
        mode = st.secrets.get("ICON_MODE")
    except Exception:          # noqa: BLE001 - no secrets file at all (normal on your PC)
        mode = None
    if not mode:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
        mode = os.environ.get("ICON_MODE")
    return str(mode or "placeholder").strip().lower()


@st.cache_resource(show_spinner=False)
def _game_art(version, mode):
    """The picture lookup (planner/game_art.py), built once per game data version.
    None when the art is switched off or hasn't been built."""
    if mode != "game":
        return None
    from planner.game_art import GameArt
    art = GameArt(game_data()[0], ART_DIR, combat_data().enemies)
    return art if art.available else None


def game_art():
    return _game_art(game_data()[0].version, _icon_mode())


def art_on():
    """True when the game's own pictures are showing."""
    return game_art() is not None


def icon(name, skill=None):
    """The icon for a name (an item, a skill, a skill's action, a monster...):
    the game's own picture when the art is switched on, otherwise the stand-in badge.
    Returns an image link that tables (ImageColumn) and <img> tags can both show."""
    art = game_art()
    if art:
        url = art.for_name(name, skill)
        if url:
            return url
    return icon_data_uri(name, skill, size=32)


def page_title(text, emoji="", art=None):
    """A page's title. With the game art on and a picture for `art` (a folder path
    like 'Icons/Combat', or a name like 'GP'), the picture goes in front; otherwise
    the emoji (if any), exactly as before."""
    a = game_art()
    url = None
    if a and art:
        url = a.file(art) if "/" in art else a.for_name(art)
    if url:
        st.markdown(f'<h1 style="display:flex;align-items:center;gap:12px"><img src="{url}" height="48">'
                    f'{text}</h1>', unsafe_allow_html=True)
    else:
        st.title(f"{emoji} {text}" if emoji else text)


def art_for(kind, obj_id):
    """A bigger picture by game id (('Enemy', 'BogBloomer'), ('Pet', 'Toby'), ('NPC', 'Lira')),
    or None when the art is off or there isn't one. For headers, not tables."""
    art = game_art()
    return art.for_id(kind, obj_id) if art else None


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


def setup_page(title, icon_emoji, skill=None):
    """Same look on every page. Call first on each page, and call
    sidebar_status() last (so it reflects a save loaded on this click).
    skill: set on a skill's own page, so the skill list highlights it."""
    _refresh_planner()
    _CURRENT["page"] = title
    _CURRENT["skill"] = skill
    st.set_page_config(page_title=f"{title} | {SITE_NAME}", page_icon=icon_emoji, layout="wide")
    st.markdown(THEME_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------
# Skill list in the sidebar, like Melvor's
# ---------------------------------------------------------------------
FEEDBACK_URL = "https://github.com/AlscarB/melvor2-planner/issues"

# Same groups and order as the game's sidebar
SKILL_GROUPS = {
    "Combat": ["Attack", "Strength", "Defence", "Hitpoints", "Ranged", "Magic", "Prayer", "Slayer"],
    "Passive": ["Farming", "Ranching"],
    "Non-Combat": ["Woodcutting", "Firemaking", "Fishing", "Cooking", "Mining", "Smithing", "Fletching",
                   "Crafting", "Runecrafting", "Hunting", "Beastcrafting", "Astrology", "Herblore",
                   "Thieving", "Agility"],
}
# Stand-in icons until Games by Malcs gives permission for the real ones
SKILL_EMOJI = {
    "Attack": "🗡️", "Strength": "💪", "Defence": "🛡️", "Hitpoints": "❤️", "Ranged": "🏹", "Magic": "🔮",
    "Prayer": "✨", "Slayer": "💀", "Farming": "🌱", "Ranching": "🐄", "Woodcutting": "🌲",
    "Firemaking": "🔥", "Fishing": "🐟", "Cooking": "🍳", "Mining": "⛏️", "Smithing": "🔨",
    "Fletching": "🪶", "Crafting": "🧵", "Runecrafting": "🌀", "Hunting": "🪤", "Beastcrafting": "🦴",
    "Astrology": "⭐", "Herblore": "🌿", "Thieving": "🥷", "Agility": "🏃",
}
COMBAT_STYLE = {"Attack": "Melee", "Strength": "Melee", "Defence": "Melee", "Ranged": "Ranged", "Magic": "Magic"}

# Filled in by Home.py (the router) before each page runs, so the skill list
# sits at the top of the sidebar but is drawn last (with this click's state)
_CURRENT = {"page": None, "skill": None}
_SIDEBAR = {"slot": None}
# Each skill's own page (Home.py fills this in): {"Fishing": StreamlitPage, ...}
SKILL_PAGES = {}


def skill_target(skill):
    """Which page a skill in the list opens."""
    if skill in SKILL_GROUPS["Combat"] and skill != "Prayer":
        return "views/7_Combat.py"
    if skill == "Ranching":
        return "views/6_Ranch_planner.py"
    if skill == "Astrology":
        return "views/5_Astrology.py"
    if skill == "Cooking":
        return "views/8_Cooking_planner.py"
    if skill == "Prayer":
        return "views/13_Prayer.py"
    return SKILL_PAGES.get(skill, "views/1_Skill_rates.py")


def open_skill(skill):
    """Jump to a skill's page (used by the skill list and the All skills table)."""
    if skill in SKILL_GROUPS["Combat"] and skill != "Prayer":
        st.session_state["combat_train"] = skill
    st.switch_page(skill_target(skill))


def _selected_skill():
    if _CURRENT["skill"]:
        return _CURRENT["skill"]
    page = _CURRENT["page"]
    if page == "Combat":
        return st.session_state.get("combat_train")
    return {"Ranch planner": "Ranching", "Astrology": "Astrology", "Cooking": "Cooking", "Prayer": "Prayer"}.get(page)


def _xp_share(skill_row):
    """How far through the current level (0 to 1), 1 at level 99."""
    from planner.save_reader import _XP_TABLE
    lvl, xp = skill_row["level"], skill_row["xp"]
    if lvl >= 99:
        return 1.0
    lo, hi = _XP_TABLE[lvl - 1], _XP_TABLE[lvl]
    return max(0.0, min(1.0, (xp - lo) / (hi - lo))) if hi > lo else 0.0


def notice():
    """📢 button at the very top of the sidebar, next to the collapse arrow. Clicking it
    shows app/notice.md. Edit that file to change the message; empty it (or delete it)
    to hide the button."""
    path = Path(__file__).parent / "notice.md"
    text = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    if not text:
        return
    # Pull the button up into the empty strip beside the << arrow (the sidebar header)
    st.sidebar.html("<style>.st-key-notice{margin-top:-3.6rem;width:fit-content;position:relative;z-index:1000}"
                    ".st-key-notice button{padding:0.1rem 0.55rem;min-height:0}</style>")
    with st.sidebar.container(key="notice"):
        with st.popover("📢"):
            st.markdown(text)


def skill_list():
    """Melvor-style skill list: grouped, your level out of 99 and an XP bar.
    Clicking opens that skill's page. The selected skill is green, like the game."""
    slot = _SIDEBAR["slot"]
    box = slot if slot is not None else st.sidebar
    skills = (profile() or {}).get("skills", {})
    picked = _selected_skill()
    clicked = None
    outer = box.container()
    with outer:
        from search_ui import search_box          # global search sits above the skill list
        search_box()
    art = game_art()
    if art:
        # Buttons can only hold text, so the game's skill icons go in with CSS: each
        # button has its own class (st-key-sk_<Skill>) and gets the icon in front
        # The label is a flex row (name ... level): line it up from the left and push
        # only the level right, so the icon sits next to the name instead of spreading out
        css = (".st-key-skill_list button p{justify-content:flex-start !important;align-items:center}"
               ".st-key-skill_list button p strong{margin-left:auto}")
        css += "".join(
            f'.st-key-sk_{n} button p::before{{content:"";flex:0 0 20px;height:20px;'
            f'background:url("{url}") center/contain no-repeat}}'
            for n in sum(SKILL_GROUPS.values(), []) for url in [art.for_name(n, n)] if url)
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    with outer.container(key="skill_list"):
        for group, names in SKILL_GROUPS.items():
            st.markdown(f'<div class="skill-group">{group}</div>', unsafe_allow_html=True)
            for name in names:
                row = skills.get(name)
                level = f" **{row['level']}/99**" if row else ""
                has_pic = bool(art and art.for_name(name, name))
                if st.button(f"{'' if has_pic else SKILL_EMOJI[name] + ' '}{name}{level}", key=f"sk_{name}",
                             width="stretch",
                             type="primary" if name == picked else "secondary"):
                    clicked = name
                if row:
                    st.markdown(f'<div class="xpbar"><div style="width:{_xp_share(row) * 100:.0f}%"></div></div>',
                                unsafe_allow_html=True)
    if clicked:
        open_skill(clicked)


def sidebar_status():
    """Skill list (top of the sidebar), save status and credits."""
    gd, _ = game_data()
    skill_list()
    with st.sidebar:
        p = profile()
        if p:
            total = sum(s["level"] for s in p["skills"].values())
            meta = st.session_state.get("save_meta") or {}
            if meta.get("when"):
                st.success(f"💾 Save from {meta['when']}: total level {total:,}. "
                           "Remembered in this browser.")
            else:
                st.success(f"Save loaded: total level {total:,}")
            if st.session_state.get("_bs_error"):
                st.caption("Couldn't keep a copy in this browser (storage full or turned off), "
                           "so you'll need to load it again next time.")
            tries = st.session_state.get("loadout_try") or {}
            if tries:
                st.warning("Trying a new loadout in: " + ", ".join(sorted(tries)) + ". Rates everywhere use it.")
                if st.button("Back to my save's loadout", key="try_reset_all", width="stretch"):
                    st.session_state["loadout_try"] = {}
                    st.rerun()
        else:
            st.info("No save loaded: showing base rates. Load one on the Home page.")
        st.caption(f"Game data v{gd.version}. Unofficial fan site, not affiliated with Games by Malcs. "
                   + (ART_CREDIT.split(".")[0] + ". " if art_on() else "")
                   + f"[Report a problem or suggest something]({FEEDBACK_URL})")


def pretty_stat(name):
    """'PercentXPGained' -> 'Percent XP Gained' (bonus names come from the game data)."""
    if not name:
        return ""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def need_save_note():
    if not profile():
        st.caption("These are **base rates** (no bonuses, every action unlocked). "
                   "Load your save on the Home page to see your own.")


# Dark brown, gold and green, loosely matching the game's UI (see config.toml too)
THEME_CSS = """
<style>
  h1, h2, h3 { color: #f0c860 !important; letter-spacing: .3px; }
  [data-testid="stMetricValue"] { color: #f0c860; }
  .muted { color: #a89878; font-size: .9rem; }

  /* Panels with a thin border, like the game's cards */
  [data-testid="stSidebar"] { border-right: 2px solid #3d3020; background: #15120e; }
  div[data-testid="stExpander"] { border: 1px solid #4a3a22; border-radius: 6px; background: #211b14; }
  [data-testid="stDataFrame"] { border: 1px solid #3d3020; border-radius: 6px; }
  [data-testid="stMetric"] { background: #211b14; border: 1px solid #3d3020; border-radius: 6px;
                             padding: .5rem .75rem; }

  /* Main action buttons green, like the game's Create / Eat buttons */
  button[kind="primary"] { background: #2f7d32 !important; border-color: #43a047 !important;
                           color: #fff !important; }
  button[kind="primary"]:hover { background: #388e3c !important; }

  /* Locked / can't do: the game's red-orange */
  .locked { color: #e8613c; font-weight: 600; }

  /* Skill list: roomy rows, name on the left, level on the right, XP bar under */
  .st-key-skill_list { gap: 0 !important; }
  .st-key-skill_list .skill-group { color: #c9a95c; font-size: .78rem; font-weight: 600;
                                    text-transform: uppercase; letter-spacing: .6px;
                                    padding: 1.1rem 0 .35rem .55rem; }
  .st-key-skill_list [data-testid="stElementContainer"] { margin: 0 !important; }
  .st-key-skill_list button { justify-content: flex-start !important; min-height: 0;
                              padding: .42rem .55rem .3rem; border: none; background: transparent;
                              border-radius: 6px; }
  .st-key-skill_list button:hover { background: #2a2218; }
  /* Streamlit wraps the label in div > span > span > div > p: stretch each layer
     to full width so the level can sit on the right */
  .st-key-skill_list button > div, .st-key-skill_list button span,
  .st-key-skill_list button [data-testid="stMarkdownContainer"] {
      justify-content: flex-start !important; text-align: left !important; width: 100%; display: block; }
  .st-key-skill_list [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
  .st-key-skill_list .skill-group { display: block; line-height: 1.2; }
  .st-key-skill_list button p { font-size: .95rem; display: flex; justify-content: space-between;
                                width: 100%; gap: .5rem; }
  .st-key-skill_list button p strong { font-weight: 600; color: #e9dcc0; }
  .st-key-skill_list button[kind="primary"] p strong { color: #fff; }
  .st-key-skill_list .xpbar { height: 3px; background: #2a2218; margin: 0 .55rem .4rem .55rem;
                              border-radius: 2px; }
  .st-key-skill_list .xpbar div { height: 3px; background: #3fa9f5; border-radius: 2px; }

  /* Phones: tighter padding, tables scroll sideways instead of squashing */
  @media (max-width: 640px) {
    .block-container { padding: 1rem .6rem !important; }
    h1 { font-size: 1.7rem !important; }
    [data-testid="stMetricValue"] { font-size: 1.3rem; }
  }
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


def combat_setup(cd):
    """Your combat setup: the Combat page's chosen gear if you've picked one
    there, otherwise what you're wearing. Returns (setup dict, None) or
    (None, reason). setup = {loadout, stance, spell, mods, xp_mods, where}."""
    from planner import combat as cb
    prof = profile()
    if not prof:
        return None, "Load your save to see kill rates."
    gd = game_data()[0]
    chosen = st.session_state.get("combat_setup")
    loadout = chosen["loadout"] if chosen else {s: v["item"] for s, v in prof.get("equipment", {}).items()
                                                if v.get("item") in cd.items}
    if not loadout.get("Weapon"):
        return None, "Equip a weapon (or use the Combat page's optimiser) to see kill rates."
    # Your stance and prayers from the save (the stance you picked for this weapon type,
    # the prayers you have switched on), unless the Combat page's optimiser picked a stance
    stance = (chosen or {}).get("stance") or cb.saved_stance(cd, prof, loadout["Weapon"])
    prayers = cb.saved_prayers(cd, prof)
    spell = (chosen or {}).get("spell")
    if spell is None and cd.weapon_style(loadout["Weapon"]) == "Magic":
        spells = cb.spells_for(cd, loadout["Weapon"], prof)
        spell = spells[0] if spells else None
    mods, xp_mods = cb.profile_mods(gd, prof, rank_overrides())
    where = "the gear you picked on the Combat page" if chosen else "what you're wearing"
    return {"loadout": loadout, "stance": stance, "spell": spell, "prayers": prayers, "mods": mods,
            "xp_mods": xp_mods, "where": where}, None


def _combat_rows(cd):
    """Enemy and dungeon rows for your gear (see combat_setup)."""
    from planner import combat as cb
    setup, why = combat_setup(cd)
    if not setup:
        return None, None, why
    gd, prof = game_data()[0], profile()
    args = (setup["loadout"], setup["stance"], setup["spell"], setup["prayers"], setup["mods"], setup["xp_mods"])
    enemies = cb.enemy_table(cd, gd, prof, *args, only_open=False)
    dungeons = cb.dungeon_table(cd, gd, prof, *args)
    pray = (", ".join(cb.display(cd.prayers[p]) for p in setup["prayers"]) if setup["prayers"] else "no prayers")
    return enemies, dungeons, (f"Enemy and dungeon rates use {setup['where']}, the "
                               f"{cb.display(cd.stances[setup['stance']])} stance and {pray}.")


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


def unlock_link(skill, key=None):
    """A small button that opens the Level unlocks page at one skill."""
    if st.button(f"🔓 What levelling {skill} unlocks →", key=key or f"ul_link_{skill}", type="tertiary"):
        st.session_state.update(unlock_skill=skill, _ul_qp=skill)
        st.switch_page("views/22_Unlocks.py")


def guide_link(topic, label="How this works", key=None):
    """A small button that opens the Guide at one topic (see guide/ folder)."""
    if st.button(f"📖 {label} →", key=key or f"guide_{topic}", type="tertiary"):
        st.session_state["guide_pick"] = topic
        st.switch_page("views/20_Guide.py")
