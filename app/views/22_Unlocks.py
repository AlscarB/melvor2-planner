"""
Level unlocks - pick a skill and see everything its levels unlock (gear,
actions, prayers, spells, shop upgrades, toolbelt items, farming plots,
combat areas, dungeons), like RuneScape's skill guides. With a save: what
you've unlocked, what's coming up next, and how long until then.
The list is built by planner/unlocks.py.
"""
import pandas as pd
import streamlit as st

from common import page_title
from common import (setup_page, sidebar_status, game_data, profile, rates, query, icon, SKILL_GROUPS,
                    SKILL_EMOJI, game_art, open_skill)
from planner import unlocks as ul
from planner.save_reader import _XP_TABLE

setup_page("Level unlocks", "🔓")
gd, _ = game_data()
prof = profile()
page_title("Level unlocks", "🔓", art="Icons/SkillIcon")
st.caption("Everything each skill's levels unlock, including things in other skills (Strength unlocks "
           "trapless hunting, Cooking opens up Agility): gear, actions, locations, whole skills, prayers, "
           "spells, imbuements, shop upgrades, slots, Astrology nodes, Thieving distractions, quests and more.")


@st.cache_data(ttl=3600, show_spinner=False)
def _rows(version):
    shop = query("SELECT purchase_id, name FROM shop_purchase")
    return ul.all_unlocks(game_data()[0], dict(zip(shop["purchase_id"], shop["name"])))


ROWS = _rows(gd.version)
SKILLS = [s for g in SKILL_GROUPS.values() for s in g]
levels = {s: (v or {}).get("level", 1) for s, v in ((prof or {}).get("skills") or {}).items()}
xps = {s: (v or {}).get("xp", 0) for s, v in ((prof or {}).get("skills") or {}).items()}

# Which skill: from a link (?skill=), a button on another page, or the last pick
qp = st.query_params.get("skill")
if qp in SKILLS and st.session_state.get("_ul_qp") != qp:
    st.session_state.update(unlock_skill=qp, _ul_qp=qp)
skill = st.session_state.get("unlock_skill") if st.session_state.get("unlock_skill") in SKILLS else SKILLS[0]

left, right = st.columns([1.35, 3], gap="medium")

# ---------------------------------------------------------------------
# Skill picker (a grid like the game's, game icons when the art is on)
# ---------------------------------------------------------------------
with left:
    # Slightly smaller text and padding so long names (Beastcrafting, Runecrafting) fit two to a row
    st.markdown("<style>[class*='st-key-ul_'] button{padding:0.25rem 0.4rem}"
                "[class*='st-key-ul_'] button p{font-size:0.85rem;white-space:nowrap}</style>",
                unsafe_allow_html=True)
    art = game_art()
    if art:
        css = "".join(
            f'.st-key-ul_{n} button p::before{{content:"";display:inline-block;width:18px;height:18px;'
            f'margin-right:6px;vertical-align:-3px;background:url("{u}") center/contain no-repeat}}'
            for n in SKILLS for u in [art.for_name(n, n)] if u)
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    cols = st.columns(2)
    for i, s in enumerate(SKILLS):
        has_pic = bool(art and art.for_name(s, s))
        label = f"{'' if has_pic else SKILL_EMOJI.get(s, '') + ' '}{s}"
        if cols[i % 2].button(label, key=f"ul_{s}", width="stretch",
                              type="primary" if s == skill else "secondary"):
            st.session_state["unlock_skill"] = s
            st.query_params["skill"] = s
            st.rerun()

# ---------------------------------------------------------------------
# The chosen skill's unlocks
# ---------------------------------------------------------------------
with right:
    lv = levels.get(skill) if prof else None
    st.subheader(f"{skill}" + (f" · level {lv}" if lv else ""))
    if st.query_params.get("skill") != skill:
        st.query_params["skill"] = skill                 # so the link can be shared

    # Coming up next (with a save): the next 3 levels that unlock something
    if prof and lv:
        nxt = ul.coming_up(ROWS, skill, lv)
        if nxt:
            best_xp = max((r["xp_hr"] for r in rates() if r["skill"] == skill and r["can_do"]
                           and not r.get("has_limited_input")), default=0)
            with st.container(border=True):
                st.markdown("**Coming up next**")
                for level, rs in nxt:
                    need = max(0, _XP_TABLE[min(level, len(_XP_TABLE)) - 1] - xps.get(skill, 0))
                    when = (f" · about {need / best_xp:,.1f} h at your best {best_xp:,.0f} XP/hr"
                            if best_xp else "")
                    names = ", ".join(r["name"] for r in rs[:6]) + (f" and {len(rs) - 6} more" if len(rs) > 6 else "")
                    st.markdown(f"**Level {level}** ({need:,.0f} XP to go{when}): {names}")
                if not best_xp:
                    st.caption("Combat skills: see the Combat page for the fastest place to train.")
        else:
            st.success(f"You've unlocked everything {skill} has.")

    mine = ul.for_skill(ROWS, skill)
    if not mine:
        st.info(f"Nothing in the game data is tied to a {skill} level.")
        sidebar_status()
        st.stop()

    f1, f2, f3 = st.columns([3, 1.3, 1.3])
    types = [t for t in ul.TYPES if any(r["type"] == t for r in mine)]
    pick = f1.pills("Type", types, selection_mode="multi", key=f"ul_types_{skill}", label_visibility="collapsed")
    order = f2.selectbox("Order", ["Level: low to high", "Level: high to low"], key="ul_order",
                         label_visibility="collapsed")
    hide = f3.toggle("Hide unlocked", key="ul_hide", disabled=not prof)
    shown = ul.for_skill(ROWS, skill, lv, set(pick or []), hide and bool(prof), order.endswith("low"))

    def status(r):
        """✓ when you meet every level it asks for (any one choice of an "or"), else what's missing."""
        if not prof:
            return ""
        miss = ul.missing(r["needs"], levels)
        return "✓" if not miss else "🔒 " + ", ".join(miss)

    if not shown:
        st.info("Nothing left with these filters.")
    else:
        ev = st.dataframe(pd.DataFrame([{
            "Level": r["level"], "": icon(r["name"], skill if r["type"] == "Action" else None),
            "Type": r["type"], "Unlocks": r["name"], "Also needs": r["also"] or "",
            **({"You": status(r)} if prof else {}),
        } for r in shown]), hide_index=True, width="stretch", height=min(36 * (len(shown) + 1) + 4, 640),
            on_select="rerun", selection_mode="single-row", key=f"ul_table_{skill}",
            column_config={"": st.column_config.ImageColumn(width="small"),
                           "Level": st.column_config.NumberColumn(width="small"),
                           "Unlocks": st.column_config.TextColumn(width="medium"),
                           "Also needs": st.column_config.TextColumn(width="medium",
                               help="Other levels it needs too (it's listed under those skills as well). "
                                    "\"or\" means either one will do.")})
        st.caption(f"{len(shown):,} unlocks. Click one to open it.")

        # A click goes to where that thing lives (only on a NEW click)
        sel = list(ev.selection.rows) if ev and ev.selection else []
        memo = f"_ul_sel_{skill}"
        if sel and st.session_state.get(memo) != sel:
            st.session_state[memo] = sel
            kind, oid = shown[sel[0]]["link"] or (None, None)
            if kind == "item":
                st.session_state.update(db_item=oid, _db_kind_next="Items", _db_qp=("i", oid))
                st.switch_page("views/21_Database.py")
            elif kind == "action":
                st.session_state["detail_action"] = oid
                st.switch_page("views/2_Action_detail.py")
            elif kind == "prayer":
                st.switch_page("views/13_Prayer.py")
            elif kind in ("spell", "combat"):
                st.switch_page("views/7_Combat.py")
            elif kind == "shop":
                st.switch_page("views/18_Shop_upgrades.py")
            elif kind == "skill":
                open_skill(oid)
            elif kind == "quests":
                st.switch_page("views/9_Quests.py")
        elif not sel:
            st.session_state[memo] = sel

sidebar_status()
