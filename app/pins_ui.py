"""
pins_ui.py - the 📌 To-do list.

Pin things from their pages and they show on the Home dashboard with live
progress from your save:
    item     (Database item page)    found yet?, how many you have, quickest way to get one
    monster  (Database monster page) kills so far, kills/hr, danger
    level    (skill page, Level to)  current level -> goal, time at your best rate
    shop     (Shop upgrades page)    bought / locked / what's still missing / ready to buy
    pet      (Pets page)             found?, your odds now, time to a 50% chance

A pin is a small dict, e.g. {"kind": "item", "id": "OakLog"} or
{"kind": "level", "id": "Fishing", "target": 80}. The list lives in the
session ("pins") and a copy is kept in the visitor's own browser
(browser_save.queue_pins), so it's still there next visit.
"""
import streamlit as st

from common import game_data, profile, item_sources

KIND_ICON = {"item": "📦", "monster": "💀", "level": "🎯", "shop": "🛒", "pet": "🐾"}


# ---------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------

def get_pins():
    return list(st.session_state.get("pins") or [])


def _save(pins):
    import browser_save
    st.session_state["pins"] = pins
    browser_save.queue_pins(pins)


def _same(a, b):
    return a.get("kind") == b.get("kind") and a.get("id") == b.get("id")


def is_pinned(kind, id_):
    return any(_same(p, {"kind": kind, "id": id_}) for p in get_pins())


def add_pin(pin):
    pins = [p for p in get_pins() if not _same(p, pin)]     # one per thing (a new level goal replaces the old)
    pins.append(pin)
    _save(pins)


def remove_pin(pin):
    _save([p for p in get_pins() if not _same(p, pin)])


def pin_button(kind, id_, key, extra=None, label=None):
    """A 📌 Pin / Unpin toggle for one thing."""
    pinned = is_pinned(kind, id_)
    text = label or ("📌 Unpin from To-do" if pinned else "📌 Pin to To-do")
    if st.button(text, key=key, help="Pinned things show on Home with live progress."):
        if pinned and not extra:
            remove_pin({"kind": kind, "id": id_})
        else:
            add_pin({"kind": kind, "id": id_, **(extra or {})})
        st.rerun()


# ---------------------------------------------------------------------
# Live status for each pin
# ---------------------------------------------------------------------

def _hrs(h):
    if h is None:
        return "-"
    m = int(round(h * 60))
    if m < 1:
        return "under 1 min"
    if m < 60:
        return f"{m} min"
    if m < 48 * 60:
        return f"{m // 60} h {m % 60:02d} min"
    return f"{m // 1440} days"


def dbx_one_in(p):
    from planner.database import one_in
    return one_in(p)


def status(pin, ctx):
    """(title, one-line status, done?) for a pin. ctx = shared lookups (see render)."""
    gd, prof = ctx["gd"], ctx["prof"]
    k, i = pin["kind"], pin["id"]
    if k == "item":
        from planner.sources import best_source
        from planner.progress import hours_to_first
        name = (gd.items.get(i) or {}).get("name", i)
        found = i in ctx["found"]
        have = (prof.get("bank") or {}).get(i, 0)
        srcs = [s for s in ctx["sources"].get(i, []) if s.get("can_do")]
        top = best_source(srcs, prefer_shop=True) if srcs else None
        way = ""
        if top:
            h = hours_to_first(top)
            way = f" · quickest: {top['name']}" + (f" (first in ~{_hrs(h)})" if h is not None and h > 0 else "")
            # Rare skill outputs (hunting rare species, fishing specials...): same luck maths,
            # and for Hunting the traps it takes (planner/hunt_target.py)
            if top["kind"] == "skill" and top.get("chance") and 0 < top["chance"] < 0.5 and not found:
                from planner import drop_time as dt, hunt_target as ht
                aid = top["key"].split(":", 1)[1]
                rate = next((r for r in ctx.get("rates") or [] if r["action_id"] == aid), None)
                pl = ht.plan(rate, i, 1, prof.get("bank")) if rate and rate["skill"] == "Hunting" else None
                if pl:
                    way = (f" · quickest: {top['name']} ({dbx_one_in(pl['chance'])} catches): "
                           f"~{_hrs(pl['hours_avg'])} on average, 9 in 10 players by {_hrs(pl['hours_90'])}")
                    if pl["trap"]:
                        t = pl["trap"]
                        way += (f" · ~{t['avg']:,} {(gd.items.get(t['id']) or {}).get('name', t['id'])}"
                                + (f" ({t['short']:,} short)" if t["short"] else ""))
                else:
                    per_hr = 3_600_000 / top["cycle_ms"]
                    p = top["chance"]
                    way = (f" · quickest: {top['name']} ({dbx_one_in(p)} actions): "
                           f"~{_hrs(dt.hours(dt.avg_kills(p), per_hr))} on average, 9 in 10 players by "
                           f"{_hrs(dt.hours(dt.kills_for(p, 0.9), per_hr))}")
            # Monster drops: say on average, and when 9 in 10 players have it (planner/drop_time.py)
            if top["kind"] == "enemy" and top.get("chance") and top.get("cycle_ms") and not found:
                from planner import drop_time as dt
                kh = 3_600_000 / top["cycle_ms"]                # kills per hour
                p = top["chance"]
                way = (f" · quickest: {top['name']} ({dbx_one_in(p)}): ~{_hrs(dt.hours(dt.avg_kills(p), kh))} "
                       f"on average, 9 in 10 players by {_hrs(dt.hours(dt.kills_for(p, 0.9), kh))}")
        elif not found:
            # Only monsters the planner thinks are Too risky (it assumes your first stance and no prayers,
            # so it can be cautious): still show the fastest one, with a warning
            risky = [s_ for s_ in ctx["sources"].get(i, []) if s_["kind"] == "enemy" and s_.get("danger") == "Too risky"
                     and not s_.get("needs") and s_.get("chance") and s_.get("cycle_ms")]
            if risky:
                from planner import drop_time as dt
                s_ = min(risky, key=lambda x: x["cycle_ms"] / x["chance"])     # least time per drop
                kh, p = 3_600_000 / s_["cycle_ms"], s_["chance"]
                way = (f" · {s_['name']} ⚠️ marked Too risky ({dbx_one_in(p)}): ~{_hrs(dt.hours(dt.avg_kills(p), kh))} "
                       f"on average, 9 in 10 players by {_hrs(dt.hours(dt.kills_for(p, 0.9), kh))}")
            else:
                way = " · no source you can use yet"
        return name, (f"✓ found · {have:,} in bank" if found else "Not found yet") + way, found
    if k == "monster":
        raw = gd.combat.get("Enemy", {}).get(i) or {}
        dn = raw.get("DisplayName")
        name = (dn.get("Singular") if isinstance(dn, dict) else dn) or i
        kills = int(ctx["kills"].get(i, 0))
        r = ctx["fight"].get(i)
        line = f"{kills:,} killed"
        if r:
            line += f" · {r['kills_hr']:,.0f} kills/hr · {r['danger']}"
        return name, line, False
    if k == "level":
        from planner.progress import xp_for
        target = int(pin.get("target") or 99)
        sk = (prof.get("skills") or {}).get(i) or {}
        lvl = sk.get("level", 1)
        if lvl >= target:
            return f"{i} level {target}", "✓ reached", True
        rate, how = ctx["best"].get(i, (0, ""))
        left = max(0, xp_for(target) - sk.get("xp", 0))
        line = f"Level {lvl} → {target}: {left:,.0f} XP to go"
        if rate:
            line += f" · ~{_hrs(left / rate)} at {how}"
        return f"{i} level {target}", line, False
    if k == "shop":
        from planner.bonus_engine import check_requirements
        name = ctx["shop_names"].get(i) or i
        limit = ctx["limits"].get(i) or 1
        if (prof.get("shop") or {}).get(i, 0) >= limit:
            return name, "✓ bought", True
        reqs = (gd.combat.get("ShopReqs") or {}).get(i)
        if reqs:
            ok, needs = check_requirements({"raw": {"Requirements": reqs}}, prof, gd,
                                           st.session_state.get("rank_overrides"), short=True)
            if ok != "ok":
                return name, "🔒 Needs " + ", ".join(needs[:2]), False
        bank, wallet = prof.get("bank") or {}, prof.get("wallet") or {}
        short = []
        for c in ctx["costs"].get(i, []):
            have = wallet.get(c["cost_id"], 0) if c["is_currency"] else bank.get(c["cost_id"], 0)
            if have < c["qty"]:
                nm = "GP" if c["cost_id"] == "GoldPieces" else (gd.items.get(c["cost_id"]) or {}).get("name", c["cost_id"])
                short.append(f"{c['qty'] - have:,} {nm}")
        return name, ("✅ Ready to buy" if not short else "Still need " + ", ".join(short[:3])
                      + (f" +{len(short) - 3} more" if len(short) > 3 else "")), False
    if k == "pet":
        row = ctx["pets"].get(i)
        if not row:
            return i, "", False
        if row["found"]:
            return f"{row['name']} ({row['skill']})", "✓ found", True
        line = f"{row['odds']:.0%} chance of having it by now"
        if row.get("hrs50"):
            line += f" · 50% in ~{_hrs(row['hrs50'])} of {row['skill']}"
        return f"{row['name']} ({row['skill']})", line, False
    return str(i), "", False


def _context(best):
    """Lookups the statuses share, built once per render."""
    from common import query
    from planner import pets as pe
    gd, _ = game_data()
    prof = profile()
    sources, _, enemies, _ = item_sources()
    stats = prof.get("item_stats") or {}
    costs = {}
    for c in query("SELECT purchase_id, cost_id, is_currency, qty FROM shop_cost").to_dict("records"):
        costs.setdefault(c["purchase_id"], []).append(c)
    purchases = query("SELECT purchase_id, name, buy_limit FROM shop_purchase").to_dict("records")
    limits = {r["purchase_id"]: r["buy_limit"] for r in purchases}
    shop_names = {r["purchase_id"]: r["name"] for r in purchases}
    need_pets = any(p["kind"] == "pet" for p in get_pins())
    from common import rates
    return {"gd": gd, "prof": prof, "sources": sources, "rates": rates(), "found": stats.get("BankItemFound") or {},
            "kills": stats.get("CombatEnemyKilled") or {}, "fight": {r["enemy"]: r for r in enemies or []},
            "best": best, "costs": costs, "limits": limits, "shop_names": shop_names,
            "pets": {r["id"]: r for r in pe.pet_rows(gd, prof, best)} if need_pets else {}}


def render(best):
    """The To-do box on Home. best = {skill: (xp/hr, how)} from the dashboard."""
    pins = get_pins()
    with st.container(border=True):
        st.markdown("##### 📌 To-do")
        if not pins:
            st.caption("Pin things to keep an eye on them here: items and monsters (Database), level goals "
                       "(a skill's Level to box), shop upgrades and pets (their pages).")
            return
        ctx = _context(best)
        for n, pin in enumerate(pins):
            title, line, done = status(pin, ctx)
            a, b, c = st.columns([7, 2, 1])
            a.markdown(f"{KIND_ICON.get(pin['kind'], '📌')} **{title}**  \n"
                       f"<span style='color:{'#6b8f3a' if done else '#a89878'}'>{line}</span>",
                       unsafe_allow_html=True)
            if b.button("Open", key=f"pin_open_{n}"):
                _open(pin)
            if c.button("✕", key=f"pin_rm_{n}", help="Unpin"):
                remove_pin(pin)
                st.rerun()


def _open(pin):
    k, i = pin["kind"], pin["id"]
    if k == "item":
        st.session_state.update(db_item=i, _db_kind_next="Items", _db_qp=("i", i))
        st.switch_page("views/21_Database.py")
    elif k == "monster":
        st.session_state.update(db_monster=i, _db_kind_next="Monsters", _db_qp=("m", i))
        st.switch_page("views/21_Database.py")
    elif k == "level":
        from common import open_skill
        open_skill(i)
    elif k == "shop":
        st.switch_page("views/18_Shop_upgrades.py")
    elif k == "pet":
        st.switch_page("views/16_Pets.py")
