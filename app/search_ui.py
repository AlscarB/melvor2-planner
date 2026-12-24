"""
search_ui.py - the global search box at the top of the sidebar (and on Home).

One dropdown you can type into. Streamlit's dropdown does fuzzy matching on
the labels, so "oak lg" or "gold quiv" still finds things. Each option is an
id like "item:OakLogs"; picking one stores what to open and jumps there:

    skill   -> that skill's page               (common.open_skill)
    page    -> the planner page
    item    -> its Database page               (session "db_item")
    enemy   -> its Database page               (session "db_monster")
    action  -> Action detail                   (session "detail_action")
    quest   -> Quests, with that quest open    (session "quest_pick")
    pet     -> Pets page
    shop    -> Shop upgrades page
    guide   -> that Guide topic                (session "guide_pick")

The list is built once per game data version and cached.
"""
import streamlit as st

# Planner pages you can search by name (title, file, icon, extra words)
PAGES = [
    ("Home", "views/0_Home.py", "🏠", "save load start"),
    ("All skills", "views/1_Skill_rates.py", "📊", "rates overview xp"),
    ("Money making", "views/4_Money_making.py", "💰", "gp gold profit bank upgrades"),
    ("Levelling path", "views/14_Levelling.py", "🧭", "afk overnight plan efficient"),
    ("Item finder", "views/3_Item_finder.py", "🔎", "where to get sources"),
    ("Database", "views/21_Database.py", "📚", "monsters items drops loot"),
    ("Combat", "views/7_Combat.py", "⚔️", "gear enemies slayer dungeons"),
    ("Quests", "views/9_Quests.py", "📜", ""),
    ("Progress", "views/19_Progress.py", "🏆", "completion log collection"),
    ("Prayer", "views/13_Prayer.py", "🙏", "prayer points bury"),
    ("Pets", "views/16_Pets.py", "🐾", "pet chance odds"),
    ("Loadouts", "views/17_Loadouts.py", "🧰", "toolbelt equipment skill gear"),
    ("Shop upgrades", "views/18_Shop_upgrades.py", "🛒", "requirements shopping list"),
    ("Astrology", "views/5_Astrology.py", "✨", "nodes constellations"),
    ("Ranch planner", "views/6_Ranch_planner.py", "🐄", "ranching animals"),
    ("Cooking", "views/8_Cooking_planner.py", "🍳", "food recipes"),
    ("Guide", "views/20_Guide.py", "📖", "how it works mechanics help"),
    ("Changelog", "views/15_Changelog.py", "📜", "updates what's new"),
    ("Patch notes", "views/10_Patch_notes.py", "📝", "game version"),
    ("About", "views/11_About.py", "ℹ️", ""),
    ("Level unlocks", "views/22_Unlocks.py", "🔓", "unlocks level what can I wear armour gear unlock"),
    ("Feedback", "views/12_Feedback.py", "💬", "bug report suggest"),
]

# Order when names clash: skills and pages first, then the rest
KIND_ORDER = ["skill", "page", "item", "enemy", "action", "quest", "pet", "shop", "effect", "guide"]
KIND_LABEL = {"skill": "Skill", "page": "Page", "item": "Item", "enemy": "Enemy", "action": "Action",
              "quest": "Quest", "pet": "Pet", "shop": "Shop", "effect": "Effect", "guide": "Guide"}


@st.cache_resource(show_spinner=False)
def _index(version):
    """[(option id, label)] for everything searchable, best kinds first.
    `version` (the game data version) is only here so a new extract rebuilds it."""
    from common import game_data, SKILL_EMOJI
    from planner import quests as qs, guide as guide_
    from planner.combat import display
    gd, _ = game_data()
    rows = []          # (kind order, name, id, label)

    def add(kind, key, name, icon, extra=""):
        rows.append((KIND_ORDER.index(kind), name.lower(), f"{kind}:{key}",
                     f"{icon} {name} · {KIND_LABEL[kind]}{(' · ' + extra) if extra else ''}"))

    for name, emoji in SKILL_EMOJI.items():
        add("skill", name, name, emoji)
    for title, path, icon, words in PAGES:
        add("page", path, title, icon)
    for iid, it in gd.items.items():
        if it.get("name"):
            add("item", iid, it["name"], "📦")
    for eid, raw in (gd.combat.get("Enemy") or {}).items():
        name = display(raw)
        if name:
            add("enemy", eid, name, "💀")
    seen = set()
    for a in gd.actions:
        if a.get("name") and a["action_id"] not in seen:
            seen.add(a["action_id"])
            add("action", a["action_id"], a["name"], SKILL_EMOJI.get(a["skill_id"], "⚙️"), a["skill_id"])
    for q in qs.quests(gd):
        if not q["hidden"]:
            add("quest", q["id"], q["name"], "📜", q.get("category_name", ""))
    for pid, raw in (gd.combat.get("Pet") or {}).items():
        add("pet", pid, raw.get("Name") or pid, "🐾", raw.get("Skill", ""))
    for sid, raw in (gd.combat.get("ShopSub") or {}).items():
        if raw.get("Name"):
            add("shop", sid, raw["Name"], "🛒", raw.get("CategoryName", ""))
    # Effects ("Rune Preservation Chance"): open the Database's Effects view with every source
    from planner import effects as ef
    from common import combat_data
    for name, n in ef.effect_list(ef.build_index(gd, combat_data(), {})):
        add("effect", name, name, "✨", f"{n:,} sources")
    for t in guide_.topics():
        # all the keywords go in the label, so "reroll" finds Slayer
        add("guide", t["slug"], t["title"], t["icon"], ", ".join(t["keywords"]))
    rows.sort()
    return [(r[2], r[3]) for r in rows]


def _picked(key):
    """on_change: remember the pick, then clear the box so it's ready for the next search."""
    st.session_state["_search_go"] = st.session_state.get(key)
    st.session_state[key] = None


def search_box(key="global_search", big=False):
    """Draw a search box (inside whatever container is active) and handle a pick.
    The sidebar one and the Home one need different keys."""
    from common import game_data
    gd, _ = game_data()
    opts = _index(gd.version)
    labels = dict(opts)
    st.selectbox("Search the planner" if big else "Search", [o for o, _ in opts], index=None,
                 format_func=lambda o: labels.get(o, o),
                 placeholder="🔍 Search items, enemies, skills, quests, guide...", key=key,
                 label_visibility="visible" if big else "collapsed", on_change=_picked, args=(key,))
    go = st.session_state.pop("_search_go", None)
    if go:
        open_result(go)


def open_result(option):
    """Jump to whatever a search option points at."""
    from common import open_skill
    kind, _, key = option.partition(":")
    if kind == "skill":
        open_skill(key)
    elif kind == "page":
        st.switch_page(key)
    elif kind == "item":                       # the item's Database page (it links on to the Item finder)
        st.session_state.update(db_item=key, _db_kind_next="Items", _db_qp=("i", key))
        st.switch_page("views/21_Database.py")
    elif kind == "enemy":                      # the monster's Database page (it links on to Combat)
        st.session_state.update(db_monster=key, _db_kind_next="Monsters", _db_qp=("m", key))
        st.switch_page("views/21_Database.py")
    elif kind == "action":
        st.session_state["detail_action"] = key
        st.switch_page("views/2_Action_detail.py")
    elif kind == "quest":
        st.session_state["quest_pick"] = key
        st.switch_page("views/9_Quests.py")
    elif kind == "pet":
        st.switch_page("views/16_Pets.py")
    elif kind == "shop":
        st.switch_page("views/18_Shop_upgrades.py")
    elif kind == "effect":                     # every source of an effect (app/effects_ui.py)
        st.session_state.update(_effect_next=key, _db_kind_next="Effects", _db_qp=("e", key))
        st.switch_page("views/21_Database.py")
    elif kind == "guide":
        st.session_state["guide_pick"] = key
        st.switch_page("views/20_Guide.py")
