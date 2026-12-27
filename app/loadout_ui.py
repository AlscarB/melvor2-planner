"""
loadout_ui.py - the floating "Equipment Loadout" panel on each skill page
(like the game's), plus the cached optimiser call the Loadouts page reuses.

Wide screens: a panel fixed to the right of the page. Phones and narrow
windows: the same panel sits in the page instead (CSS below).
"""
import streamlit as st

from common import game_data, profile, farm_setup, rank_overrides, _save_token, _STAMP, SKILL_EMOJI, \
    game_art, icon

# Stand-in icons per slot, for empty slots when the game's art is switched off
SLOT_EMOJI = {"Cape": "🧥", "Helmet": "⛑️", "Torso": "👕", "Legs": "👖", "Gloves": "🧤", "Boots": "👢",
              "Potion": "🧪", "Utility1": "💍", "Utility2": "💍", "Catalyst": "⚗️"}


def item_pic(item_id):
    """Picture link for an item: the game's own icon when the art is on,
    otherwise the stand-in badge (same switch as everywhere else)."""
    if not item_id:
        return None
    art = game_art()
    if art:
        url = art.for_id("Item", item_id)
        if url:
            return url
    return icon((game_data()[0].items.get(item_id) or {}).get("name", item_id))


def _empty_pic(slot_type):
    """The game's empty-slot picture (helmet outline etc.), or None with the art off."""
    art = game_art()
    return art.for_id("ToolbeltSlotType", (slot_type or "").split(":")[-1]) if art else None


def _img(url, size=20):
    """An inline <img> for text lines next to item names."""
    return (f'<img src="{url}" width="{size}" height="{size}" style="vertical-align:middle;'
            f'margin-right:4px;object-fit:contain">') if url else ""

PANEL_CSS = """
<style>
  .st-key-loadout_panel { background: #1b1611; border: 1px solid #4a3a22; border-radius: 8px;
                          padding: .7rem .8rem !important; }
  @media (min-width: 1200px) {
    .st-key-loadout_panel { position: fixed; top: 4.2rem; right: 1rem; width: 300px; z-index: 100;
                            max-height: calc(100vh - 5.2rem); overflow-y: auto; }
    .block-container { padding-right: 340px !important; }
  }
  .st-key-loadout_panel h4 { margin: 0 0 .2rem 0; }
  /* Slot squares */
  .st-key-loadout_panel [class*="st-key-slot"] button { height: 58px; padding: 0 !important; border-radius: 6px;
      background: #2a2218; border: 1px solid #4a3a22; }
  .st-key-loadout_panel [class*="st-key-slot"] button p { font-size: 1.15rem; line-height: 1.05; }
  /* Item pictures in the slots (button labels shrink images to the text height by default) */
  .st-key-loadout_panel [class*="st-key-slot"] button img { height: 34px !important; width: 34px !important;
      max-height: none !important; object-fit: contain; vertical-align: middle; }
  .st-key-loadout_panel [class*="st-key-slot"] button p:has(img) { font-size: .72rem; }
  .st-key-loadout_panel [class*="st-key-slotemp"] button img,
  .st-key-loadout_panel [class*="st-key-slotlock"] button img { opacity: .45; }
  .st-key-loadout_panel [class*="st-key-slotup"] button { border: 2px solid #43a047 !important; }
  .st-key-loadout_panel [class*="st-key-slotlock"] button { opacity: .55; }
  .st-key-loadout_panel [class*="st-key-slotsel"] button { border: 2px solid #f0c860 !important; }
  .st-key-loadout_panel [data-testid="stHorizontalBlock"] { gap: .35rem !important; }
  .lo-green { color: #4c9a52; } .lo-red { color: #c0504d; } .lo-muted { color: #a89878; font-size: .82rem; }
</style>
"""


def cached_optimise(skill, metric, action_id=None):
    """The optimiser result, kept per (save, loadout being tried, skill, goal, action)."""
    from planner import loadout as lo
    gd, limited = game_data()
    prof = profile()
    key = (_save_token(), str(st.session_state.get("loadout_try")), skill, metric, action_id, _STAMP["version"])
    store = st.session_state.setdefault("_lo_cache", {})
    if key not in store:
        store[key] = lo.optimise(gd, prof, skill, metric, action_id, limited=limited, farm_setup=farm_setup(),
                                 rank_overrides=rank_overrides())
    return store[key]


def _cached_only(skill, metric, action_id=None):
    """The cached result if it's already worked out, else False (no spinner flash on clicks)."""
    key = (_save_token(), str(st.session_state.get("loadout_try")), skill, metric, action_id, _STAMP["version"])
    return st.session_state.get("_lo_cache", {}).get(key, False)


def _pct(o):
    return f"{o['pct']:+.1%}"


def loadout_panel(skill):
    """Draw the floating loadout panel for one skill."""
    if not profile():
        return
    st.markdown(PANEL_CSS, unsafe_allow_html=True)
    _panel(skill)


@st.fragment
def _panel(skill):
    """The panel is a Streamlit "fragment": clicking a slot or the XP/GP toggle
    re-runs only this panel, not the whole page, so nothing else redraws or
    jumps. Try it / Undo re-run the whole page on purpose (every rate changes)."""
    with st.container(key="loadout_panel"):
        st.markdown(f"#### 🧰 Equipment Loadout")
        goal = st.segmented_control("Optimise for", ["XP", "GP"], default="XP", key=f"lo_goal_{skill}",
                                    label_visibility="collapsed") or "XP"
        metric = "xp_hr" if goal == "XP" else "gp_hr"
        res = _cached_only(skill, metric)
        if res is False:                                   # first time for this skill/goal: work it out
            with st.spinner("Trying every item..."):
                res = cached_optimise(skill, metric)
        if not res:
            st.caption("Nothing to train in this skill yet.")
            return
        st.markdown(f'<div class="lo-muted">For <b>{res["action"]}</b> · each skill has its own loadout</div>',
                    unsafe_allow_html=True)

        # The grid, laid out like the game (GridPosition X / Y)
        sel_key = f"lo_sel_{skill}"
        slots = res["slots"]
        width = max([s["x"] for s in slots] + [1]) + 1
        for y in sorted({s["y"] for s in slots}):
            cols = st.columns(width)
            for s in [s for s in slots if s["y"] == y]:
                up = s["owned"] is not None
                state = "slotlock" if not s["unlocked"] else ("slotsel" if st.session_state.get(sel_key) == s["slot"]
                                                              else ("slotup" if up else
                                                                    ("slot" if s["now"] else "slotemp")))
                # The item in the slot (its picture), else the empty-slot picture, else an emoji
                pic = item_pic(s["now"]) or _empty_pic(s["type"])
                if not s["unlocked"]:
                    face = "🔒"
                elif pic:
                    face = f"![{s['now_name'] or s['pretty']}]({pic})"
                else:
                    face = SKILL_EMOJI.get(skill, "🛠️") if s["label"] == "Tool" else SLOT_EMOJI.get(s["label"], "🔸")
                badge = f"  \n{_pct(s['owned'])}" if up else ("" if pic and s["now"] else
                                                                 ("  \n·" if s["now"] else ""))
                tip = (f"{s['pretty']}: locked ({s['unlock_text']})" if not s["unlocked"]
                       else f"{s['pretty']}: {s['now_name']}")
                if cols[s["x"]].button(f"{face}{badge}", key=f"{state}_{skill}_{s['slot']}", help=tip,
                                       width="stretch"):
                    st.session_state[sel_key] = None if st.session_state.get(sel_key) == s["slot"] else s["slot"]
                    st.rerun(scope="fragment")                 # redraw just the panel
        st.markdown('<div class="lo-muted">Green border: you own something better (with the gain). '
                    'Click a slot for details.</div>', unsafe_allow_html=True)

        # Details for the picked slot
        pick = next((s for s in slots if s["slot"] == st.session_state.get(sel_key)), None)
        if pick:
            _slot_details(skill, pick, metric)

        # Swap everything you own
        if res["swaps"]:
            gain = (res["combo"] - res["base"]) / res["base"] if res["base"] else 0
            st.markdown(f"**Swap in what you own: <span class='lo-green'>{gain:+.1%}</span> "
                        f"{'XP' if metric == 'xp_hr' else 'GP'}/hr**", unsafe_allow_html=True)
            gd = game_data()[0]
            names = [f'{_img(item_pic(i), 18)}{(gd.items.get(i) or {}).get("name", i)}' for i in res["swaps"].values()]
            st.markdown(f'<div class="lo-muted">{" · ".join(names)}</div>', unsafe_allow_html=True)
        else:
            st.caption("You're already using the best of what you own here.")
        tries = st.session_state.setdefault("loadout_try", {})
        a, b = st.columns(2)
        if res["swaps"] and a.button("Try it", key=f"lo_try_{skill}", type="primary", width="stretch",
                                     help="Every page uses this loadout until you switch back."):
            tries[skill] = {**tries.get(skill, {}), **res["swaps"]}
            st.rerun(scope="app")                          # every rate on the page changes
        if skill in tries and b.button("Undo", key=f"lo_undo_{skill}", width="stretch"):
            tries.pop(skill, None)
            st.rerun(scope="app")


def _slot_details(skill, s, metric):
    unit = "XP" if metric == "xp_hr" else "GP"
    st.markdown(f"**{s['pretty']}**")
    if not s["unlocked"]:
        st.caption(f"Locked: {s['unlock_text']}")
        return
    st.markdown(f"Now: {_img(item_pic(s['now']))}{s['now_name']}", unsafe_allow_html=True)

    def line(title, o):
        cost = ""
        if o["used_up"]:
            cost = f" · uses ~{o['uses_hr']:,.0f}/hr (<span class='lo-red'>{o['cost_hr']:,.0f} GP/hr</span>)"
        where = f" · in {o['where']}" if o["own"] else ""
        st.markdown(f"{title}: {_img(item_pic(o['item']))}**{o['name']}** <span class='lo-green'>{_pct(o)} {unit}/hr</span>{where}{cost}",
                    unsafe_allow_html=True)

    if s["owned"]:
        line("Best you own", s["owned"])
    if s["get"] and (not s["owned"] or s["get"]["item"] != s["owned"]["item"]):
        line("Best you could get", s["get"])
        if not s["get"]["own"] and st.button("Where to get it", key=f"lo_find_{skill}_{s['slot']}"):
            st.session_state["source_item"] = s["get"]["item"]
            st.switch_page("views/3_Item_finder.py")
    if not s["owned"] and not s["get"]:
        st.caption("Nothing in the game beats what's there now for this action.")
    if s["get"] and s["get"]["used_up"] and metric == "xp_hr":
        o = s["get"]
        extra = o["gain"]
        st.caption(f"Worth it? {extra:,.0f} more XP/hr for {o['cost_hr']:,.0f} GP/hr "
                   f"(about {o['cost_hr'] / extra * 1000:,.0f} GP per 1,000 extra XP)." if extra > 0 else "")
    elif s["get"] and s["get"]["used_up"]:
        st.caption("Worth it? ✅ The gain shown already has its cost taken off." if s["get"]["gain"] > 0
                   else "Worth it? ❌ It costs more than it adds.")
