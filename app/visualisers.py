"""
visualisers.py - "How it works" pictures for game mechanics that are easy to
get wrong. Each one is filled in from your save, with sliders to try other
values, and draws the chances as a tree (like the one players made for
Priority Angler on Reddit) plus the sums behind them.

So far (VISUALISERS at the bottom lists them, with the effects and skills each explains):
  priority_angler - Fishing's priority fish + Junk Reroll Chance
  doubling        - Doubling Chance, as 100 actions
  preservation    - Preservation Chance (and Food Preservation), as 100 actions
  woodcutting     - tree health with Instant Cut, Weak Spot and Double Damage
  hunting_traps   - trap attempts: first-try chance, bonus per miss, reattempts
Each uses the same maths as the rates tables (planner/mechanics.py), so the
pictures and the tables always agree.
"""
import streamlit as st

from common import game_data, profile, rates
from planner import mechanics as M
from planner import bonus_engine as be

GREEN, RED, GREY = "#22a35a", "#d64545", "#8a93a3"


# ---------------------------------------------------------------------
# Drawing: boxes joined by elbow lines (plain SVG, so it needs no extra library)
# ---------------------------------------------------------------------

def _box(x, y, w, h, title, big=None, small=None, colour=GREY):
    fill = {GREEN: "#1b2a20", RED: "#2b1c1c"}.get(colour, "#23262c")
    out = [f'<rect x="{x - w / 2}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" '
           f'stroke="{colour}" stroke-width="2"/>',
           f'<text x="{x}" y="{y + 30}" text-anchor="middle" fill="#e8e8e8" font-size="19">{title}</text>']
    if big:
        out.append(f'<text x="{x}" y="{y + 64}" text-anchor="middle" fill="{colour if colour != GREY else "#e8e8e8"}" '
                   f'font-size="28" font-weight="700">{big}</text>')
    if small:
        out.append(f'<text x="{x}" y="{y + (90 if big else 58)}" text-anchor="middle" fill="#cfcfcf" '
                   f'font-size="15">{small}</text>')
    return "".join(out)


def _branch(x0, y0, x1, y1, label, colour):
    """An elbow line from a box's bottom middle to another box's top middle, with its chance."""
    mid = (y0 + y1) / 2
    # The chance sits beside the line's second half, clear of the box below
    return (f'<path d="M{x0},{y0} V{mid} H{x1} V{y1}" fill="none" stroke="{colour}" stroke-width="3"/>'
            f'<text x="{x1 + (12 if x1 >= x0 else -12)}" y="{(mid + y1) / 2 + 7}" '
            f'text-anchor="{"start" if x1 >= x0 else "end"}" fill="{colour}" font-size="20" '
            f'font-weight="600">{label}</text>')


def _pct(v):
    return f"{v * 100:.2f}%".replace(".00%", "%")


def _svg(parts, h):
    return (f'<svg viewBox="0 0 900 {h}" width="100%" style="max-width:900px" '
            f'xmlns="http://www.w3.org/2000/svg" font-family="sans-serif">{"".join(parts)}</svg>')




# ---------------------------------------------------------------------
# "Save picture": one PNG with the title, diagram, results and sum
# ---------------------------------------------------------------------
# The page body scrolls inside its own box, so browser screenshots cut it
# off. Instead the picture is rebuilt as one SVG (a picture format made of
# shapes and text) and the visitor's browser turns it into a PNG (canvas),
# so the server needs nothing extra installed.

def _wrap(text, width=96):
    """Split text into lines of about `width` characters (SVG has no word wrap)."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def _esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def save_button(key, title, diagram_svg, lines, filename):
    """A button that downloads title + diagram + text lines as a PNG.
    diagram_svg = the <svg ...> the page shows; lines = plain-text lines
    (a line starting with '##' is drawn bold, '' leaves a gap)."""
    import re as _re
    import streamlit.components.v1 as components
    m = _re.search(r'viewBox="0 0 (\d+) (\d+)"', diagram_svg)
    dw, dh = (int(m.group(1)), int(m.group(2))) if m else (900, 400)
    W = 940
    scale = min(1.0, (W - 40) / dw)
    inner = _re.sub(r"^<svg[^>]*>|</svg>$", "", diagram_svg.strip())
    y = 70
    body = [f'<text x="20" y="42" fill="#f2c14e" font-size="26" font-weight="700">{_esc(title)}</text>',
            f'<g transform="translate(20,{y}) scale({scale})">{inner}</g>']
    y += dh * scale + 30
    for ln in lines:
        if ln == "":
            y += 10
            continue
        bold = ln.startswith("##")
        for part in _wrap(ln.lstrip("# "), 100):
            body.append(f'<text x="20" y="{y}" fill="{"#f0f0f0" if bold else "#cfcfcf"}" font-size="16" '
                        f'{"font-weight=\"700\"" if bold else ""}>{_esc(part)}</text>')
            y += 24
    y += 14
    body.append(f'<text x="20" y="{y}" fill="#7d8590" font-size="13">melvor2-planner.streamlit.app</text>')
    H = int(y + 16)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="sans-serif"><rect width="100%" height="100%" fill="#1b1a17"/>{"".join(body)}</svg>')
    import json as _json
    # The button runs in a small sandboxed frame: draw the SVG onto a canvas at 2x and download it
    components.html(f"""
<button id="b" style="background:#2b2a26;color:#f2c14e;border:1px solid #6b5a2e;border-radius:8px;
 padding:6px 14px;font:14px sans-serif;cursor:pointer">💾 Save picture (PNG)</button>
<script>
const svg = {_json.dumps(svg)};
document.getElementById('b').onclick = () => {{
  const img = new Image();
  img.onload = () => {{
    const c = document.createElement('canvas');
    c.width = {W} * 2; c.height = {H} * 2;
    const g = c.getContext('2d'); g.scale(2, 2); g.drawImage(img, 0, 0);
    c.toBlob(b => {{
      const a = document.createElement('a');
      a.href = URL.createObjectURL(b); a.download = {_json.dumps(filename)};
      document.body.appendChild(a); a.click(); a.remove();
    }}, 'image/png');
  }};
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}};
</script>""", height=46)


# ---------------------------------------------------------------------
# Priority Angler + Junk Reroll Chance (Fishing)
# ---------------------------------------------------------------------

def priority_angler(key="pa"):
    """The priority fish tree for one fishing zone, with your numbers."""
    gd, _ = game_data()
    prof = profile()
    st.markdown(
        "**Priority Angler** (Skilled Angler rank in the Fishing Mastery Guild) lets you pick a priority fish. "
        "Each catch: roll as normal. If you got the priority fish, done. If you got **anything else, junk or "
        "a different fish**, you straight away get a second, normal attempt. **Junk Reroll Chance** gives that "
        "normal attempt (and every normal attempt) another chance to be a fish instead of junk.")
    zones = [r for r in rates() if r["skill"] == "Fishing" and r.get("cycle_ms")]
    if not zones:
        return
    zones.sort(key=lambda r: (not r["can_do"], r["level_req"] or 0))
    c1, c2 = st.columns(2)
    can = [i for i, z in enumerate(zones) if z["can_do"]]
    start = max(can, key=lambda i: zones[i]["gp_hr"]) if can else 0
    zi = c1.selectbox("Fishing spot", range(len(zones)), index=start, key=f"{key}_zone",
                      format_func=lambda i: zones[i]["name"] + ("" if zones[i]["can_do"] else " 🔒"))
    zone = zones[zi]
    action = next(a for a in gd.actions if a["action_id"] == zone["action_id"])
    total = sum(p["Weight"] for p in action["raw"]["RandomProducts"]) or 1
    shares = {}
    for p in action["raw"]["RandomProducts"]:
        i = M.strip(p["Item"])
        shares[i] = shares.get(i, 0) + p["Weight"] / total
    name = lambda i: (gd.items.get(i) or {}).get("name", i)
    best = max(shares, key=lambda i: (gd.items.get(i) or {}).get("sell_gp", 0))
    fish_ids = sorted(shares, key=lambda i: -(gd.items.get(i) or {}).get("sell_gp", 0))
    pri = c2.selectbox("Priority fish", ["(none)"] + fish_ids, index=1 + fish_ids.index(best), key=f"{key}_pri_{zi}",
                       format_func=lambda i: i if i == "(none)" else f"{name(i)} ({shares[i]:.0%} of fish)")
    pri = None if pri == "(none)" else pri

    ex = zone.get("extra") or {}
    s1, s2 = st.columns(2)
    f = s1.slider("Fish chance", 0.0, 1.0, float(round(ex.get("fish_chance", action["raw"]["FishChance"]), 2)),
                  0.01, key=f"{key}_f_{zi}", format="%.2f",
                  help="This spot's chance to catch a fish rather than junk, with your bonuses.")
    rr = s2.slider("Junk Reroll Chance", 0.0, 1.0, float(round(ex.get("junk_reroll", 0.0), 2)), 0.01,
                   key=f"{key}_r_{zi}", format="%.2f", help="Chance a would-be junk catch becomes a fish.")
    if prof:
        ok = be._priority_unlocked(gd, prof)
        st.caption("✓ You have Priority Angler." if ok else
                   "🔒 You don't have Priority Angler yet: it comes with the Skilled Angler rank in the Fishing "
                   "Mastery Guild. The tables on this site only use it once you do.")

    fish, junk = M.fishing_chances(f, rr, shares, pri)
    plain, plain_junk = M.fishing_chances(f, rr, shares, None)
    s_norm = 1 - (1 - f) * (1 - rr)          # a normal attempt gives a fish

    parts = []
    if pri:
        w = shares[pri]
        first = f * w
        parts.append(_box(450, 10, 260, 50, "Each catch", colour=GREY))
        parts.append(_branch(450, 60, 220, 150, _pct(first), GREEN))
        parts.append(_branch(450, 60, 680, 150, _pct(1 - first), RED))
        parts.append(_box(220, 150, 340, 110, f"Got {name(pri)}", _pct(first), "done, no second roll", GREEN))
        other = "junk or another fish" if w < 1 else "junk"
        parts.append(_box(680, 150, 340, 110, f"Got {other}", "Reroll!", "a second, normal attempt", RED))
        parts.append(_branch(680, 260, 470, 360, _pct(s_norm), GREEN))
        parts.append(_branch(680, 260, 800, 360, _pct(1 - s_norm), RED))
        fish_txt = name(pri) if w >= 1 else "a fish"
        parts.append(_box(470, 360, 300, 110, f"Catch {fish_txt}", _pct((1 - first) * s_norm),
                         ("" if w >= 1 else f"{name(pri)}: {_pct((1 - first) * s_norm * w)}"), GREEN))
        parts.append(_box(800, 360, 190, 110, "Junk", _pct(junk), None, RED))
        tree_svg = _svg(parts, 480)
        st.markdown(tree_svg, unsafe_allow_html=True)
    else:
        parts.append(_box(450, 10, 260, 50, "Each catch", colour=GREY))
        parts.append(_branch(450, 60, 260, 150, _pct(s_norm), GREEN))
        parts.append(_branch(450, 60, 680, 150, _pct(1 - s_norm), RED))
        parts.append(_box(260, 150, 320, 110, "Catch a fish", _pct(s_norm), "one roll only", GREEN))
        parts.append(_box(680, 150, 260, 110, "Junk", _pct(1 - s_norm), None, RED))
        tree_svg = _svg(parts, 270)
        st.markdown(tree_svg, unsafe_allow_html=True)

    # The results, with and without the priority fish
    rows = "".join(
        f"<tr><td>{name(i)}{' ⭐' if i == pri else ''}</td><td>{_pct(plain[i])}</td><td><b>{_pct(fish[i])}</b></td></tr>"
        for i in fish_ids)
    st.markdown(
        f"<table style='width:100%;max-width:640px'><tr><th align=left>Each catch gives</th><th align=left>No priority</th>"
        f"<th align=left>{'With ' + name(pri) + ' as priority' if pri else 'Now'}</th></tr>{rows}"
        f"<tr><td>Junk</td><td>{_pct(plain_junk)}</td><td><b>{_pct(junk)}</b></td></tr></table>",
        unsafe_allow_html=True)
    sum_text = ""
    if pri:
        w = shares[pri]
        sum_text = (
            f"The sum: {name(pri)} = {_pct(f)} × {_pct(w)} (first roll) + {_pct(1 - f * w)} × {_pct(s_norm)} × "
            f"{_pct(w)} (second roll) = {_pct(fish[pri])}. A normal attempt is a fish {_pct(s_norm)} of the time: "
            f"1 − (1 − {_pct(f)}) × (1 − {_pct(rr)}). Junk = {_pct(1 - f * w)} × {_pct(1 - s_norm)}. "
            "XP is the same for every catch, fish or junk, so this helps GP, not XP. Special items are rolled "
            "once per catch, separately.")
        st.caption(sum_text)
    save_button(key, f"Priority Angler: {zone['name']}", tree_svg,
                [f"## Fish chance {_pct(f)} · Junk Reroll {_pct(rr)} · priority: {name(pri) if pri else 'none'}", ""]
                + [f"{name(i)}{' (priority)' if i == pri else ''}: {_pct(plain[i])} with no priority → "
                   f"{_pct(fish[i])}" for i in fish_ids]
                + [f"Junk: {_pct(plain_junk)} → {_pct(junk)}", "", sum_text],
                f"priority-angler-{zone['name'].lower().replace(' ', '-')}.png")


# ---------------------------------------------------------------------
# Shared: pick an action (on a skill page the skill is fixed)
# ---------------------------------------------------------------------

def _pick_action(key, skill=None, keep=lambda r: True, label="Action"):
    """A skill picker (unless given) and an action picker over your rates rows.
    Starts on your best-XP action you can do. Returns the rates row (or None)."""
    rows = [r for r in rates() if r.get("cycle_ms") and keep(r)]
    if skill is None:
        skills = sorted({r["skill"] for r in rows})
        if not skills:
            return None
        skill = st.selectbox("Skill", skills, key=f"{key}_skill")
    mine = sorted([r for r in rows if r["skill"] == skill], key=lambda r: (not r["can_do"], -(r["xp_hr"] or 0)))
    if not mine:
        st.caption(f"No {skill} actions this applies to.")
        return None
    i = st.selectbox(label, range(len(mine)), key=f"{key}_{skill}_act",
                     format_func=lambda j: mine[j]["name"] + ("" if mine[j]["can_do"] else " 🔒"))
    return mine[i]


def _grid(n_hit, colour, label_hit, label_miss, total=100):
    """A 10 x 10 grid: n_hit squares coloured (spread out, not bunched), the rest grey."""
    # Spread the coloured squares evenly through the grid
    hit = {int(i * total / n_hit) for i in range(n_hit)} if n_hit else set()
    cells = "".join(
        f'<rect x="{(i % 10) * 26}" y="{(i // 10) * 26}" width="22" height="22" rx="4" '
        f'fill="{colour if i in hit else "#3a3f47"}"/>' for i in range(total))
    legend = (f'<text x="280" y="40" fill="{colour}" font-size="16" font-weight="600">■ {label_hit}: {n_hit}</text>'
              f'<text x="280" y="68" fill="#9aa3ad" font-size="16">■ {label_miss}: {total - n_hit}</text>')
    return f'<svg viewBox="0 0 560 262" width="100%" style="max-width:560px" font-family="sans-serif">{cells}{legend}</svg>'


# ---------------------------------------------------------------------
# Doubling Chance
# ---------------------------------------------------------------------

def doubling(key="dbl", skill=None):
    st.markdown("**Doubling Chance** is rolled on every action that makes something. When it hits, you get "
                "**twice** the product. It's applied after any extra Product Quantity, so it doubles that too.")
    row = _pick_action(key, skill, keep=lambda r: any(o[1] == "primary" for o in r["outputs"]))
    if not row:
        return
    d0 = float(row.get("chances", {}).get("DoublingChance", 0.0))
    d = st.slider("Doubling Chance", 0.0, 1.0, round(min(d0, 1.0), 2), 0.01, key=f"{key}_{row['action_id']}_d",
                  format="%.2f", help="Yours for this action is filled in from your save.")
    n = round(d * 100)
    grid_svg = _grid(n, GREEN, "doubled", "normal")
    st.markdown(grid_svg, unsafe_allow_html=True)
    per_hr = 3_600_000 / row["cycle_ms"]
    main = next(o for o in row["outputs"] if o[1] == "primary")
    base_each = main[3] / (1 + min(d0, 1.0))                 # this action's amount with no doubling
    gd, _ = game_data()
    nm = (gd.items.get(main[0]) or {}).get("name", main[0])
    summary = (f"Out of 100 actions, about {n} give double. On average each action gives {1 + d:.2f}× the "
               f"product: {base_each * (1 + d) * per_hr:,.0f} {nm}/hr instead of {base_each * per_hr:,.0f} "
               "with no doubling.")
    st.markdown(summary.replace(f"about {n} give double", f"about **{n} give double**"))
    note = ("XP isn't doubled: you get the same XP per action, just more items. "
            "The sum: items per action = amount × (1 + Doubling Chance).")
    st.caption(note)
    save_button(key, f"Doubling Chance {_pct(d)}: {row['name']}", grid_svg, [summary, "", note],
                f"doubling-{row['name'].lower().replace(' ', '-')}.png")


# ---------------------------------------------------------------------
# Preservation Chance (ingredients) and Food Preservation
# ---------------------------------------------------------------------

def preservation(key="pres", skill=None):
    st.markdown("**Preservation Chance** is rolled every time an action would use up its ingredients. When it "
                "hits, **nothing is used**, but you still get the product and XP. So a stack lasts longer.")
    row = _pick_action(key, skill, keep=lambda r: bool(r["inputs"]))
    if not row:
        return
    p0 = float(row.get("chances", {}).get("PreservationChance", 0.0))
    p = st.slider("Preservation Chance", 0.0, 0.95, round(min(p0, 0.95), 2), 0.01,
                  key=f"{key}_{row['action_id']}_p", format="%.2f")
    n = round(p * 100)
    grid_svg = _grid(n, GREEN, "nothing used", "ingredients used")
    st.markdown(grid_svg, unsafe_allow_html=True)
    gd, _ = game_data()
    lines = []
    for item, q in row["inputs"]:
        base_q = q / (1 - min(p0, 0.95))                    # the amount per action with no preservation
        nm = (gd.items.get(item) or {}).get("name", item)
        lines.append(f"- **{nm}**: {base_q * (1 - p):.2f} used per action on average (instead of {base_q:g}), "
                     f"so 1,000 of them last **{1000 / (base_q * (1 - p)):,.0f} actions** instead of "
                     f"{1000 / base_q:,.0f}")
    st.markdown(f"Out of 100 actions, about **{n} use nothing**.\n\n" + "\n".join(lines))
    note = ("The sum: ingredients used = amount × (1 − Preservation Chance), and a stack lasts "
            "1 ÷ (1 − Preservation Chance) times as long. Food Preservation Chance works the same way for "
            "the food you eat (Thieving, Agility, combat).")
    st.caption(note)
    save_button(key, f"Preservation Chance {_pct(p)}: {row['name']}", grid_svg,
                [f"Out of 100 actions, about {n} use nothing.", ""] + [ln.lstrip("- ").replace("**", "") for ln in lines]
                + ["", note], f"preservation-{row['name'].lower().replace(' ', '-')}.png")


# ---------------------------------------------------------------------
# Woodcutting: tree health, Instant Cut, Weak Spot, Double Damage
# ---------------------------------------------------------------------

def woodcutting(key="wc", skill="Woodcutting"):
    st.markdown("**Woodcutting:** a tree has **health**, and each hit (one every chop) usually takes off 1. "
                "Each hit can also roll these (Double Damage here is the Woodcutting one, not combat's):")
    row = _pick_action(key, "Woodcutting", label="Tree")
    if not row:
        return
    ex = row.get("extra") or {}
    health = int(ex.get("tree_health", 10))
    c1, c2, c3 = st.columns(3)
    ic = c1.slider("Instant Cut", 0.0, 1.0, round(ex.get("instant_cut", 0.0), 2), 0.01, key=f"{key}_{row['action_id']}_i",
                   help="Cuts straight through the tree, however much health is left.")
    ws = c2.slider("Weak Spot", 0.0, 1.0, round(ex.get("weak_spot", 0.0), 2), 0.01, key=f"{key}_{row['action_id']}_w",
                   help=f"Hits for 3 + 10% of its health ({3 + int(0.1 * health)}) instead of 1.")
    dd = c3.slider("Double Damage", 0.0, 1.0, round(ex.get("double_damage", 0.0), 2), 0.01,
                   key=f"{key}_{row['action_id']}_d", help="Doubles that hit's damage.")
    big = 3 + int(0.1 * health)
    parts = [_box(450, 10, 300, 50, "Each hit", colour=GREY)]
    xs = [(110, "Instant Cut", ic, "tree falls", GREEN),
          (330, "Weak Spot", (1 - ic) * ws, f"{big} damage" + (f" ({2 * big} if doubled)" if dd else ""), GREEN),
          (560, "Double Damage", (1 - ic) * (1 - ws) * dd, "2 damage", GREEN),
          (790, "Normal hit", (1 - ic) * (1 - ws) * (1 - dd), "1 damage", GREY)]
    for x, title, pr, small, col in xs:
        parts.append(_branch(450, 60, x, 150, _pct(pr), col if pr > 0 else GREY))
        parts.append(_box(x, 150, 200, 110, title, _pct(pr), small, col if pr > 0 else GREY))
    tree_svg = _svg(parts, 280)
    st.markdown(tree_svg, unsafe_allow_html=True)
    hits = M.expected_tree_hits(health, ic, ws, dd)
    secs = ex.get("hit_ms", row["cycle_ms"] / max(ex.get("hits_per_tree", 1), 1)) / 1000
    summary = (f"{row['name']} has {health} health: {health} hits with none of these, {hits:.1f} hits on average "
               f"with them. At {secs:g}s a hit that's {hits * secs:.1f}s per log drop instead of "
               f"{health * secs:.1f}s, {health / hits:.2f}× as many logs and XP per hour.")
    st.markdown(summary)
    note = ("Worked out exactly, hit by hit, the same way the game rolls them (the tables on this site use "
            "this same sum). Instant Cut is rolled first, then Weak Spot, then Double Damage.")
    st.caption(note)
    save_button(key, f"Woodcutting: {row['name']}", tree_svg, [summary, "", note],
                f"woodcutting-{row['name'].lower().replace(' ', '-')}.png")


# ---------------------------------------------------------------------
# Hunting traps: first-try chance, the bonus after each miss, reattempts
# ---------------------------------------------------------------------

def hunting_traps(key="trap", skill="Hunting"):
    st.markdown("Every catch ends with **trap attempts**. Each miss makes the next attempt more likely (the "
                "trap's **bonus per miss**), and then you either **try again straight away** (Reattempt "
                "Chance) or have to **track the animal again** first, which takes longer. Each attempt uses up a "
                "trap, unless Preservation Chance hits.")
    row = _pick_action(key, "Hunting", label="Animal")
    if not row:
        return
    ex = row.get("extra") or {}
    c1, c2, c3 = st.columns(3)
    first = c1.slider("Chance to trap (first try)", 0.01, 1.0, round(max(ex.get("trap_first", 0.5), 0.01), 2), 0.01,
                      key=f"{key}_{row['action_id']}_f")
    step = c2.slider("Bonus per miss", 0.0, 0.5, round(ex.get("trap_fail_step", 0.0), 2), 0.01,
                     key=f"{key}_{row['action_id']}_s", help="From the trap you use. Trapless animals have none.")
    re_ = c3.slider("Reattempt Chance", 0.0, 1.0, round(ex.get("trap_reattempt", 0.0), 2), 0.01,
                    key=f"{key}_{row['action_id']}_r", help="After a miss: try again at once instead of tracking again.")
    curve, (attempts, retracks) = M.trap_attempts(first, step, re_)
    shown = curve[:10]
    top = max(c[1] for c in shown) or 1
    bars = []
    for i, (k, p_at, p_by) in enumerate(shown):
        h = 170 * p_at / top
        x = 40 + i * 82
        bars.append(f'<rect x="{x}" y="{200 - h}" width="60" height="{h}" rx="4" fill="{GREEN}"/>'
                    f'<text x="{x + 30}" y="{192 - h}" text-anchor="middle" fill="#e8e8e8" font-size="14">{_pct(p_at)}</text>'
                    f'<text x="{x + 30}" y="222" text-anchor="middle" fill="#cfcfcf" font-size="14">#{k}</text>'
                    f'<text x="{x + 30}" y="242" text-anchor="middle" fill="#8a93a3" font-size="12">by: {p_by:.0%}</text>')
    chart_svg = (f'<svg viewBox="0 0 880 252" width="100%" style="max-width:880px" font-family="sans-serif">'
                 f'<text x="0" y="14" fill="#9aa3ad" font-size="14">Chance it\'s caught on attempt #...</text>'
                 f'{"".join(bars)}</svg>')
    st.markdown(chart_svg, unsafe_allow_html=True)
    keep = ex.get("trap_preserve", 0.0)
    traps = 0 if ex.get("trapless") else attempts * (1 - keep)
    st.markdown(f"On average **{attempts:.2f} attempts** per catch, with **{retracks:.2f} re-tracks** (misses "
                f"without a reattempt)." + (f" That uses **{traps:.2f} {ex.get('trap_name') or 'traps'}** per catch "
                                           f"({keep:.0%} preservation)." if not ex.get("trapless") else
                                           " Trapless: no traps used."))
    note = ("The 'by' line is the chance you've caught it by that attempt. The sum: attempt k hits with "
            "(first-try chance + (k − 1) × bonus per miss). The Hunting tables use this same loop.")
    st.caption(note)
    save_button(key, f"Trap attempts: {row['name']}", chart_svg,
                [f"## First try {_pct(first)} · +{_pct(step)} per miss · {_pct(re_)} reattempt", "",
                 f"On average {attempts:.2f} attempts per catch, with {retracks:.2f} re-tracks."
                 + (f" {traps:.2f} {ex.get('trap_name') or 'traps'} used per catch." if not ex.get("trapless") else
                    " Trapless: no traps used."), "", note],
                f"trap-attempts-{row['name'].lower().replace(' ', '-').replace('(', '').replace(')', '')}.png")


# ---------------------------------------------------------------------
# The list of pictures: which effects and skills each one explains
# ---------------------------------------------------------------------

ARTISAN = ["Smithing", "Crafting", "Fletching", "Runecrafting", "Cooking", "Herblore", "Beastcrafting", "Firemaking"]
VISUALISERS = {
    "priority": {"title": "🎣 Priority Angler and Junk Reroll", "fn": lambda key, skill=None: priority_angler(key),
                 "effects": ["Junk Reroll Chance", "Fish Chance"], "skills": ["Fishing"]},
    "woodcutting": {"title": "🪓 Tree health, Instant Cut, Weak Spot, Double Damage", "fn": woodcutting,
                    "effects": ["Instant Cut Chance", "Weak Spot Chance", "Double Damage Chance"],
                    "skills": ["Woodcutting"]},
    "traps": {"title": "🪤 Trap attempts", "fn": hunting_traps,
              "effects": ["Trapping Success Chance", "Trap Success Chance", "Trapping Reattempt Chance"],
              "skills": ["Hunting"]},
    "doubling": {"title": "✖️ Doubling Chance", "fn": doubling, "effects": ["Doubling Chance"],
                 "skills": ["Woodcutting", "Fishing", "Mining", "Hunting", "Thieving", "Farming"] + ARTISAN},
    "preservation": {"title": "🛡️ Preservation Chance", "fn": preservation,
                     "effects": ["Preservation Chance", "Food Preservation Chance"], "skills": ARTISAN + ["Hunting"]},
}


def for_effect(effect):
    """Keys of the pictures that explain this effect."""
    return [k for k, v in VISUALISERS.items() if effect in v["effects"]]


def for_skill(skill):
    return [k for k, v in VISUALISERS.items() if skill in v["skills"]]


def show(keys, key, skill=None):
    """One picture, or a picker when there are several (pills), drawn in place."""
    if not keys:
        return
    pick = keys[0] if len(keys) == 1 else st.pills(
        "Explain", keys, default=keys[0], key=f"{key}_which", format_func=lambda k: VISUALISERS[k]["title"],
        label_visibility="collapsed") or keys[0]
    VISUALISERS[pick]["fn"](f"{key}_{pick}", skill=skill) if skill else VISUALISERS[pick]["fn"](f"{key}_{pick}")
