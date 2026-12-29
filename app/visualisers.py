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
# A bar chart of "chance on try 1, 2, 3..." (Mining, Hunting surveys)
# ---------------------------------------------------------------------

def _bars(values, label, top_label=None, colour=GREEN):
    """values = [(x label, chance on it, chance by then)]; returns an SVG."""
    shown = values[:10]
    top = max((v[1] for v in shown), default=1) or 1
    bars = []
    for i, (k, p_at, p_by) in enumerate(shown):
        h = 170 * p_at / top
        x = 40 + i * 82
        bars.append(f'<rect x="{x}" y="{200 - h}" width="60" height="{h}" rx="4" fill="{colour}"/>'
                    f'<text x="{x + 30}" y="{192 - h}" text-anchor="middle" fill="#e8e8e8" font-size="14">{_pct(p_at)}</text>'
                    f'<text x="{x + 30}" y="222" text-anchor="middle" fill="#cfcfcf" font-size="14">{k}</text>'
                    f'<text x="{x + 30}" y="242" text-anchor="middle" fill="#8a93a3" font-size="12">by: {p_by:.0%}</text>')
    return (f'<svg viewBox="0 0 880 252" width="100%" style="max-width:880px" font-family="sans-serif">'
            f'<text x="0" y="14" fill="#9aa3ad" font-size="14">{label}</text>{"".join(bars)}</svg>')


def _slug(t):
    return "".join(c if c.isalnum() else "-" for c in t.lower()).strip("-")


# ---------------------------------------------------------------------
# Thieving: stealth vs perception, fails and stuns, Skip Stage
# ---------------------------------------------------------------------

def thieving(key="thv", skill="Thieving"):
    st.markdown("**Thieving:** each pickpocket attempt succeeds with **(100 + your stealth) ÷ (100 + their "
                "perception)**. A fail also **stuns** you for a moment, unless **Stun Avoidance** hits. Some "
                "targets need several successes (**stages**) before you get XP, and **Skip Stage** can move you two "
                "stages in one go.")
    row = _pick_action(key, "Thieving", label="Target")
    if not row:
        return
    ex = row.get("extra") or {}
    c1, c2, c3 = st.columns(3)
    stl = c1.number_input("Your stealth", 0, 2000, int(ex.get("stealth") or 1), key=f"{key}_{row['action_id']}_st",
                          help="Your Thieving level plus stealth bonuses.")
    per = c2.number_input("Their perception", 0, 2000, int(ex.get("perception") or 0),
                          key=f"{key}_{row['action_id']}_pe")
    avoid = c3.slider("Stun Avoidance", 0.0, 1.0, round(ex.get("stun_avoid", 0.0), 2), 0.01,
                      key=f"{key}_{row['action_id']}_av")
    sc = min(1.0, (100 + stl) / (100 + per))
    stun_ms = ex.get("stun_full_ms", 2000)
    att_ms = ex.get("attempt_ms", row["cycle_ms"])
    parts = [_box(450, 10, 300, 50, "Each attempt", colour=GREY),
             _branch(450, 60, 220, 150, _pct(sc), GREEN), _branch(450, 60, 680, 150, _pct(1 - sc), RED),
             _box(220, 150, 340, 110, "Success", _pct(sc), "loot rolls, a stage done", GREEN),
             _box(680, 150, 340, 110, "Caught", _pct(1 - sc), "try again", RED),
             _branch(680, 260, 520, 360, _pct(avoid), GREEN), _branch(680, 260, 820, 360, _pct(1 - avoid), RED),
             _box(520, 360, 250, 100, "Stun avoided", _pct((1 - sc) * avoid), "no wait", GREEN),
             _box(820, 360, 150, 100, "Stunned", _pct((1 - sc) * (1 - avoid)), f"{stun_ms / 1000:g}s", RED)]
    tree_svg = _svg(parts, 480)
    st.markdown(tree_svg, unsafe_allow_html=True)
    per_success = att_ms / sc + (1 - sc) / sc * stun_ms * (1 - avoid) if sc > 0 else float("inf")
    stages = M.expected_stage_successes(int(ex.get("max_stages", 1)), ex.get("skip_stage", 0.0))
    summary = (f"Stealth {stl} against perception {per}: {_pct(sc)} success. On average {1 / sc:.2f} attempts "
               f"and {per_success / 1000:.1f}s per success (attempts of {att_ms / 1000:g}s plus stuns). "
               + (f"This target needs {int(ex.get('max_stages', 1))} stages; with {_pct(ex.get('skip_stage', 0))} "
                  f"Skip Stage that's {stages:.2f} successes per XP drop." if ex.get("max_stages", 1) > 1 else
                  "One success gives XP."))
    st.markdown(summary)
    note = ("The sum: success = (100 + stealth) ÷ (100 + perception), capped at 100%. Time per success = "
            "attempt time ÷ success + (fails per success) × stun × (1 − Stun Avoidance).")
    st.caption(note)
    save_button(key, f"Thieving: {row['name']}", tree_svg, [summary, "", note], f"thieving-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Mining: the rock breaks early or once progress is full
# ---------------------------------------------------------------------

def mining(key="min", skill="Mining"):
    st.markdown("**Mining:** every hit has a **break chance** to give you the ore straight away. A hit that "
                "doesn't break it still adds that same amount to the rock's progress, so it **always breaks once "
                "progress is full**. Minimum Prospecting gives every rock a head start.")
    row = _pick_action(key, "Mining", label="Rock")
    if not row:
        return
    ex = row.get("extra") or {}
    c1, c2 = st.columns(2)
    p = c1.slider("Break chance", 0.01, 1.0, round(max(ex.get("break_chance", 0.2), 0.01), 2), 0.01,
                  key=f"{key}_{row['action_id']}_p")
    head = c2.slider("Minimum Prospecting (head start)", 0.0, 0.9, round(ex.get("min_prospect", 0.0), 2), 0.01,
                     key=f"{key}_{row['action_id']}_h")
    import math as _m
    n = max(1, _m.ceil((0.9999 - head) / p))      # the hit where progress is full
    vals, still = [], 1.0
    for k in range(1, n + 1):
        on = still * (p if k < n else 1.0)
        vals.append((f"hit {k}", on, 1 - still + on))
        still -= on
    chart = _bars(vals, "Chance the ore comes on hit #...")
    st.markdown(chart, unsafe_allow_html=True)
    hits = M.expected_mining_hits(p, head)
    secs = ex.get("hit_ms", 3000) / 1000
    summary = (f"{_pct(p)} break chance: on average {hits:.2f} hits per ore ({hits * secs:.1f}s at {secs:g}s a "
               f"hit). It can't take more than {n} hits, because by then progress is full.")
    extra_txt = []
    if ex.get("essence_chance"):
        extra_txt.append(f"Each hit also has {_pct(ex['essence_chance'])} for each essence")
    if ex.get("stone_chance"):
        extra_txt.append(f"{_pct(ex['stone_chance'])} for Stone")
    if extra_txt:
        summary += " " + " and ".join(extra_txt) + ", so more hits also means more of those."
    st.markdown(summary)
    note = "The sum: hit k gives the ore with (1 − break)^(k − 1) × break, and the last possible hit always does."
    st.caption(note)
    save_button(key, f"Mining: {row['name']}", chart, [summary, "", note], f"mining-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Artisan skills: steps and Skip Step Chance
# ---------------------------------------------------------------------

def skip_steps(key="stp", skill=None):
    st.markdown("**Smithing, Crafting, Fletching, Runecrafting, Beastcrafting:** some items take several "
                "**steps** (one tick each). **Skip Step Chance** lets a step also do the next one, as long as "
                "there's more than one step left.")
    row = _pick_action(key, skill if skill in ARTISAN_STEPS else None,
                       keep=lambda r: r["skill"] in ARTISAN_STEPS and (r.get("extra") or {}).get("steps", 1) > 1,
                       label="Item")
    if not row:
        st.caption("Nothing here takes more than one step.")
        return
    ex = row.get("extra") or {}
    steps = int(ex.get("steps", 1))
    sk = st.slider("Skip Step Chance", 0.0, 1.0, round(ex.get("skip_step", 0.0), 2), 0.01,
                   key=f"{key}_{row['action_id']}_s")
    ticks = M.expected_steps(steps, sk)
    cells = []
    for i in range(steps):
        x = 30 + i * 110
        cells.append(f'<rect x="{x}" y="40" width="90" height="56" rx="10" fill="#23262c" stroke="{GREY}" stroke-width="2"/>'
                     f'<text x="{x + 45}" y="74" text-anchor="middle" fill="#e8e8e8" font-size="18">Step {i + 1}</text>')
        if i < steps - 1:
            cells.append(f'<path d="M{x + 90},68 H{x + 110}" stroke="{GREY}" stroke-width="3"/>')
        if i < steps - 2 or (i == steps - 2 and steps > 1 and False):
            cells.append(f'<path d="M{x + 45},40 C{x + 45},4 {x + 265},4 {x + 265},40" fill="none" stroke="{GREEN}" '
                         f'stroke-width="2.5" stroke-dasharray="6 5"/>'
                         f'<text x="{x + 155}" y="18" text-anchor="middle" fill="{GREEN}" font-size="14">skip {_pct(sk)}</text>')
    w = 60 + steps * 110
    diagram = (f'<svg viewBox="0 0 {max(w, 400)} 110" width="100%" style="max-width:{max(w, 400)}px" '
               f'font-family="sans-serif">{"".join(cells)}</svg>')
    st.markdown(diagram, unsafe_allow_html=True)
    tick_s = ex.get("tick_ms", 2000) / 1000
    summary = (f"{row['name']}: {steps} steps. With {_pct(sk)} Skip Step that's {ticks:.2f} ticks on average instead "
               f"of {steps}: {ticks * tick_s:.1f}s per item instead of {steps * tick_s:.1f}s, {steps / ticks:.2f}× as "
               "many items and as much XP per hour.")
    st.markdown(summary)
    note = "The last step can't be skipped (there's nothing after it), which is why it never gets all the way to 1 tick."
    st.caption(note)
    save_button(key, f"Skip Step: {row['name']}", diagram, [summary, "", note], f"skip-step-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Cooking: success vs burn, Preservation and Preservation on Fail
# ---------------------------------------------------------------------

def cooking(key="cook", skill="Cooking"):
    st.markdown("**Cooking:** each cook succeeds with **(69 + proficiency) ÷ (69 + difficulty)**. A burn gives no "
                "food and no XP. Ingredients are kept if **Preservation Chance** hits, or, on a burn, if "
                "**Preservation on Fail** hits.")
    row = _pick_action(key, "Cooking", label="Recipe")
    if not row:
        return
    ex = row.get("extra") or {}
    c1, c2, c3 = st.columns(3)
    sc = c1.slider("Cook success", 0.0, 1.0, round(ex.get("cook_success", 1.0), 2), 0.01, key=f"{key}_{row['action_id']}_s")
    pr = c2.slider("Preservation", 0.0, 1.0, round(ex.get("preserve", 0.0), 2), 0.01, key=f"{key}_{row['action_id']}_p")
    pf = c3.slider("Preservation on Fail", 0.0, 1.0, round(ex.get("preserve_on_fail", 0.0), 2), 0.01,
                   key=f"{key}_{row['action_id']}_f")
    keep_ok = pr
    keep_burn = 1 - (1 - pr) * (1 - pf)
    parts = [_box(450, 10, 300, 50, "Each cook", colour=GREY),
             _branch(450, 60, 230, 150, _pct(sc), GREEN), _branch(450, 60, 670, 150, _pct(1 - sc), RED),
             _box(230, 150, 340, 110, "Cooked", _pct(sc), f"ingredients kept {_pct(keep_ok)}", GREEN),
             _box(670, 150, 340, 110, "Burnt", _pct(1 - sc), f"ingredients kept {_pct(keep_burn)}", RED)]
    tree_svg = _svg(parts, 280)
    st.markdown(tree_svg, unsafe_allow_html=True)
    used = sc * (1 - keep_ok) + (1 - sc) * (1 - keep_burn)
    summary = (f"{_pct(sc)} of cooks give food and XP. Ingredients are used up {_pct(used)} of the time, so it takes "
               f"{used / sc if sc else float('inf'):.2f} sets of ingredients per food cooked.")
    if ex.get("proficiency") is not None:
        summary += f" (Proficiency {ex['proficiency']:g} against difficulty {ex.get('difficulty', 0):g}.)"
    st.markdown(summary)
    note = ("The sum: used = success × (1 − Preservation) + burn × (1 − Preservation) × (1 − Preservation on Fail). "
            "Preservation on Fail only helps when you burn, so it matters most on hard recipes.")
    st.caption(note)
    save_button(key, f"Cooking: {row['name']}", tree_svg, [summary, "", note], f"cooking-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Agility: each obstacle's success along a course
# ---------------------------------------------------------------------

def agility(key="agi", skill="Agility"):
    st.markdown("**Agility:** a lap is a run of obstacles. Each has a **success chance** (from your technique "
                "level against its difficulty). A fail sends you back to **the start**, unless **Retry** hits "
                "and you just try that obstacle again. **Skip** can jump the next obstacle after a success.")
    row = _pick_action(key, "Agility", keep=lambda r: bool((r.get("extra") or {}).get("obstacles")), label="Course path")
    if not row:
        return
    ex = row.get("extra") or {}
    obs = ex.get("obstacles") or []
    n = len(obs)
    w = max(460, 40 + n * 120)
    cells = []
    for i, o in enumerate(obs):
        x = 20 + i * 120
        col = GREEN if o["Success"] >= 100 else (RED if o["Success"] < 75 else "#d9a441")
        cells.append(f'<rect x="{x}" y="30" width="100" height="92" rx="10" fill="#23262c" stroke="{col}" stroke-width="2.5"/>'
                     f'<text x="{x + 50}" y="54" text-anchor="middle" fill="#cfcfcf" font-size="14">#{o["Obstacle"]} {o["Technique"][:9]}</text>'
                     f'<text x="{x + 50}" y="84" text-anchor="middle" fill="{col}" font-size="24" font-weight="700">{o["Success"]}%</text>'
                     f'<text x="{x + 50}" y="108" text-anchor="middle" fill="#8a93a3" font-size="12">'
                     f'{"shortcut" if o.get("Shortcut") else (f"retry {o.get("Retry", 0)}%" if o.get("Retry") else "")}</text>')
        if i < n - 1:
            cells.append(f'<path d="M{x + 100},76 H{x + 120}" stroke="{GREY}" stroke-width="3"/>')
    diagram = (f'<svg viewBox="0 0 {w} 140" width="100%" style="max-width:{w}px" font-family="sans-serif">'
               f'<text x="20" y="18" fill="#9aa3ad" font-size="14">Success chance at each obstacle</text>{"".join(cells)}</svg>')
    st.markdown(diagram, unsafe_allow_html=True)
    clean, lap = ex.get("clean_lap_ms", row["cycle_ms"]) / 1000, ex.get("lap_ms", row["cycle_ms"]) / 1000
    summary = (f"A lap with no fails takes {clean:.1f}s. With your chances it's {lap:.1f}s on average: "
               f"{ex.get('fails_per_lap', 0):.2f} fails and {ex.get('restarts_per_lap', 0):.2f} restarts per lap, "
               f"{ex.get('laps_per_hr', 0):.1f} laps an hour.")
    hard = min(obs, key=lambda o: o["Success"]) if obs else None
    if hard and hard["Success"] < 100:
        summary += (f" The weakest is #{hard['Obstacle']} ({hard['Technique']}, {hard['Success']}%): raising that "
                    "technique helps most.")
    st.markdown(summary)
    note = ("Success: 100% once your technique level is above the obstacle's difficulty; otherwise "
            "0.95^(gap ÷ 2), gap = difficulty − your level + 1. Traps start at 80%. Worked out exactly for the "
            "whole lap, restarts included.")
    st.caption(note)
    save_button(key, f"Agility: {row['name']}", diagram, [summary, "", note], f"agility-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Hunting tracking: surveys (3rd is sure) and steps
# ---------------------------------------------------------------------

def hunting_tracking(key="trk", skill="Hunting"):
    st.markdown("**Hunting tracking:** first you **survey** for tracks: each try finds them with your tracking "
                "chance, and the **3rd try always does**. Then you follow the tracks for a number of **steps**. "
                "**Skip Tracking Step** can do two steps in one.")
    row = _pick_action(key, "Hunting", label="Animal")
    if not row:
        return
    ex = row.get("extra") or {}
    c1, c2 = st.columns(2)
    pt = c1.slider("Tracking chance (each survey)", 0.0, 1.0, round(ex.get("survey_chance", 0.5), 2), 0.01,
                   key=f"{key}_{row['action_id']}_t")
    sk = c2.slider("Skip Tracking Step", 0.0, 1.0, round(ex.get("skip_track", 0.0), 2), 0.01,
                   key=f"{key}_{row['action_id']}_s")
    vals = [("survey 1", pt, pt), ("survey 2", (1 - pt) * pt, pt + (1 - pt) * pt),
            ("survey 3", (1 - pt) ** 2, 1.0)]
    chart = _bars(vals, "Chance the tracks are found on survey #...")
    st.markdown(chart, unsafe_allow_html=True)
    surveys = pt + 2 * (1 - pt) * pt + 3 * (1 - pt) ** 2
    smin, smax = int(ex.get("steps_min", 1)), int(ex.get("steps_max", 1))
    steps = sum(M.expected_steps(n, sk) for n in range(smin, smax + 1)) / (smax - smin + 1)
    summary = (f"On average {surveys:.2f} surveys ({surveys * ex.get('survey_ms', 0) / 1000:.1f}s), then "
               f"{smin}-{smax} steps, which take {steps:.2f} ticks on average with {_pct(sk)} Skip Tracking Step "
               f"({steps * ex.get('track_ms', 0) / 1000:.1f}s). Then the trap attempts.")
    st.markdown(summary)
    note = "The sum: surveys = t + 2(1 − t)t + 3(1 − t)², where t is the tracking chance."
    st.caption(note)
    save_button(key, f"Tracking: {row['name']}", chart, [summary, "", note], f"tracking-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Fishing special items: rarest first, one per roll, Second Special Item Chance
# ---------------------------------------------------------------------

def fishing_specials(key="spc", skill="Fishing"):
    st.markdown("**Fishing special items** (caskets, bait boxes...) are rolled once per catch, separately from "
                "the fish. The game tries them **rarest first** and **stops at the first one that hits**, so "
                "you get at most one per roll. After a hit, **Second Special Item Chance** gives one more roll.")
    row = _pick_action(key, "Fishing", keep=lambda r: bool(((r.get("extra") or {}).get("specials") or {}).get("items")),
                       label="Fishing spot")
    if not row:
        return
    sp = (row.get("extra") or {}).get("specials") or {}
    gd, _ = game_data()
    name = lambda i: (gd.items.get(i) or {}).get("name", i)
    second = st.slider("Second Special Item Chance", 0.0, 1.0, round(sp.get("second", 0.0), 2), 0.01,
                       key=f"{key}_{row['action_id']}_2")
    per_roll = sp.get("per_roll") or []
    any_hit = sum(a for _, _, a, _ in per_roll)
    rolls = 1 + any_hit * second
    parts = [_box(450, 10, 300, 50, "Each catch: special roll", colour=GREY)]
    n = len(per_roll) + 1
    for i, (item, c, a, q) in enumerate(per_roll):
        x = 90 + i * (720 / max(n - 1, 1))
        parts.append(_branch(450, 60, x, 150, _pct(a), GREEN))
        parts.append(_box(x, 150, 190, 110, name(item)[:18], _pct(a), f"own chance {_pct(c)}", GREEN))
    x = 90 + (n - 1) * (720 / max(n - 1, 1))
    parts.append(_branch(450, 60, x, 150, _pct(1 - any_hit), GREY))
    parts.append(_box(x, 150, 190, 110, "Nothing", _pct(1 - any_hit), None, GREY))
    tree_svg = _svg(parts, 280)
    st.markdown(tree_svg, unsafe_allow_html=True)
    lines = [f"{name(i)}: {_pct(a * rolls)} per catch (its own chance {_pct(c)})" for i, c, a, q in per_roll]
    summary = (f"A special turns up on {_pct(any_hit)} of rolls. With {_pct(second)} Second Special Item Chance "
               f"that's {rolls:.3f} rolls per catch on average.")
    st.markdown(summary + "\n\n" + "\n".join(f"- {ln}" for ln in lines))
    note = ("Because the roll stops at the first hit, a common special is slightly less likely than its own chance "
            "when a rarer one is listed before it. Doubling Chance doubles the amount.")
    st.caption(note)
    save_button(key, f"Fishing specials: {row['name']}", tree_svg, [summary, ""] + lines + ["", note],
                f"fishing-specials-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Agility techniques: where technique XP goes, and success vs difficulty
# ---------------------------------------------------------------------

def techniques(key="tech", skill="Agility"):
    st.markdown("**Techniques** level from laps on the five **training grounds**. Each lap gives the path's "
                "**main technique** (the one most of its obstacles use) the full Technique XP and every other "
                "technique on it **a quarter**. Your technique level against an obstacle's **difficulty** sets "
                "its success chance, and from the difficulty up you also get the technique's own bonus there.")
    row = _pick_action(key, "Agility", label="Training path",
                       keep=lambda r: bool((r.get("extra") or {}).get("main_technique")))
    if not row:
        st.info("No training-ground path here yet.")
        return
    ex = row.get("extra") or {}
    main = ex["main_technique"]
    techs = {k[:-len("_xp_per_hr")]: v for k, v in ex.items() if k.endswith("_xp_per_hr")}
    laps = ex.get("laps_per_hr") or 0
    others = [t for t in techs if t != main]
    # Tree: a lap -> main technique (full) and the others (quarter)
    parts = [_box(450, 10, 300, 80, "One lap", f"{laps:.1f}/hr", colour=GREY)]
    kids = [(main, techs.get(main, 0), "full XP", GREEN)] + [(t, techs[t], "a quarter", "#d9a441") for t in others]
    n = len(kids)
    for i, (t, v, how, col) in enumerate(kids):
        x = 450 + (i - (n - 1) / 2) * 300 if n > 1 else 450
        parts += [_branch(450, 90, x, 170, "", col),
                  _box(x, 170, 260, 100, t, f"{v:,}/hr", how, col)]
    tree = _svg(parts, 280)
    st.markdown(tree, unsafe_allow_html=True)
    # Success for one obstacle by how far below its difficulty you are
    # under = how many levels your technique is below the obstacle's difficulty
    # (None = above it). gap = difficulty - level + 1 = under + 1
    steps = [None] + list(range(0, 19, 2))
    nobs = len(ex.get("obstacles") or []) or 1
    top = 160
    bars = []
    for i, under in enumerate(steps):
        p = 1.0 if under is None else 0.95 ** ((under + 1) / 2)
        h = top * p
        x = 40 + i * 78
        lab = "above" if under is None else ("equal" if under == 0 else f"{under} under")
        bars.append(f'<rect x="{x}" y="{200 - h}" width="56" height="{h}" rx="4" fill="{GREEN if under is None else "#d9a441"}"/>'
                    f'<text x="{x + 28}" y="{192 - h}" text-anchor="middle" fill="#e8e8e8" font-size="13">{p:.0%}</text>'
                    f'<text x="{x + 28}" y="222" text-anchor="middle" fill="#cfcfcf" font-size="13">{lab}</text>'
                    f'<text x="{x + 28}" y="242" text-anchor="middle" fill="#8a93a3" font-size="12">lap {p ** nobs:.0%}</text>')
    curve = (f'<svg viewBox="0 0 900 252" width="100%" style="max-width:900px" font-family="sans-serif">'
             f'<text x="0" y="14" fill="#9aa3ad" font-size="14">Success on one obstacle by your level vs its difficulty '
             f'("lap" = all {nobs} at that gap, no fails)</text>{"".join(bars)}</svg>')
    st.markdown(curve, unsafe_allow_html=True)
    summary = (f"{row['name']}: {laps:.1f} laps an hour gives {main} {techs.get(main, 0):,} XP an hour"
               + (", and " + ", ".join(f"{t} {techs[t]:,}" for t in others) if others else "") + ".")
    st.markdown(summary)
    note = ("Labels: your technique level against the obstacle's difficulty ('2 under' = 2 levels below it). "
            "Success = 0.95^(gap ÷ 2), gap = difficulty − level + 1, so it's only 100% once you're above it. The "
            "technique's own bonus turns on once your level is at least the difficulty. Technique XP isn't raised "
            "by XP bonuses.")
    st.caption(note)
    both = _svg([f'<g>{tree[tree.index(">") + 1:tree.rindex("</svg>")]}</g>',
                 f'<g transform="translate(0,290)">{curve[curve.index(">") + 1:curve.rindex("</svg>")]}</g>'], 560)
    save_button(key, f"Techniques: {row['name']}", both, [summary, "", note], f"techniques-{_slug(row['name'])}.png")


# ---------------------------------------------------------------------
# Combat: your current gear against one enemy (shared by the combat pictures)
# ---------------------------------------------------------------------

def _my_fight(key):
    """Pick an enemy and rate your saved gear against it, with the same maths as the
    Combat page (planner/combat.py). Returns a dict, or None without a save."""
    from planner import combat as cb
    from common import combat_data
    prof = profile()
    if not prof:
        st.info("Load your save on the Home page: these use your gear, levels and bonuses.")
        return None
    gd, _ = game_data()
    cd = combat_data()
    loadout = {s: v["item"] for s, v in (prof.get("equipment") or {}).items() if v.get("item") in cd.items}
    if not loadout.get("Weapon"):
        st.info("Your save has no weapon equipped.")
        return None
    ids = sorted((e for e in cd.enemies if cd.enemy_areas.get(e)), key=lambda e: cb.display(cd.enemies[e]) or e)
    now = ((prof.get("activity") or {}).get("enemy"))
    start = ids.index(now) if now in ids else 0
    eid = st.selectbox("Enemy", ids, index=start, key=f"{key}_enemy",
                       format_func=lambda e: cb.display(cd.enemies[e]) or e,
                       help="Starts on the one you were fighting in your save.")
    ck = id(prof)
    if st.session_state.get("_viz_mods_key") != ck:
        st.session_state["_viz_mods"] = cb.profile_mods(gd, prof)
        st.session_state["_viz_mods_key"] = ck
    mods, xp_mods = st.session_state["_viz_mods"]
    levels = cb.player_levels(prof)
    stance = cb.saved_stance(cd, prof, loadout["Weapon"])          # your stance for this weapon type
    prayers = cb.saved_prayers(cd, prof)                             # prayers you have on
    spells = cb.spells_for(cd, loadout["Weapon"], prof) if cb.strip(cd.stances[stance]["CombatStyle"]) == "Magic" else []
    spell = spells[0] if spells else None
    _, _, out = cb.evaluate(cd, levels, loadout, stance, spell, prayers, mods, xp_mods, [eid], gd)
    r = out[0]
    dark = max((cd.areas[a].get("Darkness") or 0) for a in cd.enemy_areas.get(eid, [])) if cd.enemy_areas.get(eid) else 0
    pl, _ = cb.build_player(cd, levels, loadout, stance, spell, prayers, mods, dark)
    en, _ = cb.build_enemy(cd, eid)
    return {"r": r, "pl": pl, "en": en, "eid": eid, "name": cb.display(cd.enemies[eid]) or eid, "cd": cd,
            "loadout": loadout, "spell": spell, "stance": stance, "mods": r["_mods"], "cb": cb, "prof": prof}


def hit_chance(key="hit", skill=None):
    st.markdown("**Hit chance** compares your **accuracy** with the enemy's **evasion** (both from levels and "
                "gear). When your accuracy is higher you hit most of the time; when it's lower you miss most of "
                "the time. It's never quite 0% or 100%.")
    f = _my_fight(key)
    if not f:
        return
    r = f["r"]
    c1, c2 = st.columns(2)
    acc = c1.number_input("Your accuracy", 1, 10_000_000, int(r["accuracy"]), step=100, key=f"{key}_{f['eid']}_a")
    eva = c2.number_input(f"{f['name']}'s evasion", 1, 10_000_000, int(r["enemy_evasion"]), step=100,
                          key=f"{key}_{f['eid']}_e")
    h = f["cb"].hit_chance(acc, eva)
    top = max(acc, eva)
    bars = (f'<text x="0" y="22" fill="#cfcfcf" font-size="16">Your accuracy</text>'
            f'<rect x="170" y="6" width="{600 * acc / top}" height="24" rx="5" fill="{GREEN}"/>'
            f'<text x="{180 + 600 * acc / top}" y="24" fill="#e8e8e8" font-size="15">{acc:,}</text>'
            f'<text x="0" y="62" fill="#cfcfcf" font-size="16">Enemy evasion</text>'
            f'<rect x="170" y="46" width="{600 * eva / top}" height="24" rx="5" fill="{RED}"/>'
            f'<text x="{180 + 600 * eva / top}" y="64" fill="#e8e8e8" font-size="15">{eva:,}</text>')
    parts = [f'<g transform="translate(40,0)">{bars}</g>', _box(450, 100, 300, 50, "Each attack", colour=GREY),
             _branch(450, 150, 240, 240, _pct(h), GREEN), _branch(450, 150, 660, 240, _pct(1 - h), RED),
             _box(240, 240, 300, 100, "Hit", _pct(h), "damage rolled", GREEN),
             _box(660, 240, 300, 100, "Miss", _pct(1 - h), "nothing (ammo/runes still used)", RED)]
    pic = _svg(parts, 360)
    st.markdown(pic, unsafe_allow_html=True)
    attacks = r["attacks_hr"] / r["kills_hr"] if r["kills_hr"] else 0
    summary = (f"Against {f['name']}: {_pct(h)} of your attacks land. With your current setup that's about "
               f"{attacks:.1f} attacks per kill ({attacks * h:.1f} of them hit).")
    st.markdown(summary)
    formula = ("If accuracy ≥ evasion: hit = 1 − evasion ÷ (2 × accuracy). If lower: hit = accuracy ÷ (2 × evasion). "
               "So doubling your accuracy over their evasion takes you from 50% to 75%, not 100%. "
               "Darkness takes 5% off both for every point above your light.")
    st.caption(formula)
    save_button(key, f"Hit chance against {f['name']}", pic, [summary, "", formula], f"hit-chance-{_slug(f['name'])}.png")


def damage(key="dmg", skill=None):
    st.markdown("**Damage** for each hit that lands: roll between your **min and max hit**, maybe **crit**, then "
                "the enemy's **resistance** takes off a share and its **armour** takes off a flat amount "
                "(until a hit breaks it).")
    f = _my_fight(key)
    if not f:
        return
    r, pl, en, cb = f["r"], f["pl"], f["en"], f["cb"]
    c1, c2, c3 = st.columns(3)
    mx = c1.number_input("Max hit", 1, 1_000_000, int(r["max_hit"]), key=f"{key}_{f['eid']}_mx")
    res = c2.slider("Their resistance", 0.0, 0.7, round(float(r["resistance"]), 2), 0.01, key=f"{key}_{f['eid']}_r",
                    help="From their protection against your power, capped at 70%.")
    crit = c3.slider("Crit chance", 0.0, 1.0, round(float(pl.crit_chance), 2), 0.01, key=f"{key}_{f['eid']}_c",
                     help=f"Crits do ×{pl.crit_mult:g} damage.")
    mn = cb.min_hit(pl, mx)
    mult = (1 + cb.total(pl.mods, "PercentDamageDealt", cb.Situation(style=pl.style, stance=pl.stance,
                                                                      element=pl.element))) * (1 - res)
    arm = en.armour or 0
    breaks = arm and cb.avg_damage(mn, mx, mult) >= arm
    avg = cb.avg_damage(mn, mx, mult, 0 if breaks else arm, crit, pl.crit_mult)
    steps = [("Roll", f"{mn}–{mx}", "evenly"), ("Crit", _pct(crit), f"×{pl.crit_mult:g}"),
             ("Resistance", f"−{_pct(res)}", "a share off"), ("Armour", f"−{arm:g}" if arm else "none",
                                                             "broken" if breaks else "flat off"),
             ("Average hit", f"{avg:,.1f}", "per landed hit")]
    parts = []
    for i, (t, big, small) in enumerate(steps):
        x = 90 + i * 180
        parts.append(_box(x, 20, 160, 110, t, big, small, GREEN if i == len(steps) - 1 else GREY))
        if i < len(steps) - 1:
            parts.append(f'<path d="M{x + 80},75 H{x + 100}" stroke="{GREY}" stroke-width="3"/>')
    pic = _svg(parts, 150)
    st.markdown(pic, unsafe_allow_html=True)
    hp = en.max_hp
    summary = (f"Against {f['name']} ({hp:,} HP): {avg:,.1f} damage per landed hit on average, so about "
               f"{hp / avg:.1f} hits to kill.")
    st.markdown(summary)
    note = ("Resistance = their protection ÷ (your power + their protection), at most 70%, then the combat triangle. "
            "Armour comes off each hit until one hit beats it, then it's gone for the fight. "
            "Every hit does at least 1.")
    st.caption(note)
    save_button(key, f"Damage against {f['name']}", pic, [summary, "", note], f"damage-{_slug(f['name'])}.png")


def auto_eat(key="eat", skill=None):
    st.markdown("**Auto Eat**: when a hit leaves you at or below your **threshold** (25% of max HP to start, "
                "more with Auto Eat Threshold), you eat as many of your food as fit to fill you back up. "
                "**Auto Eat Efficiency** scales how much each one heals.")
    f = _my_fight(key)
    if not f:
        return
    r, pl, cb = f["r"], f["pl"], f["cb"]
    sit = cb.Situation()
    thr0 = min(1.0, max(0.0, 0.25 + cb.total(pl.mods, "FlatAutoEatThreshold", sit)))
    eff0 = max(0.01, 1.0 + cb.total(pl.mods, "FlatAutoEatEfficiency", sit))
    c1, c2 = st.columns(2)
    thr = c1.slider("Auto Eat Threshold", 0.0, 1.0, round(thr0, 2), 0.01, key=f"{key}_{f['eid']}_t")
    eff = c2.slider("Auto Eat Efficiency", 0.1, 2.0, round(eff0, 2), 0.05, key=f"{key}_{f['eid']}_e")
    hp = pl.max_hp
    eat_at = round(thr * hp)
    big = r["enemy_max_hit"]
    safe = big < eat_at
    w = 760
    bar = (f'<rect x="60" y="40" width="{w}" height="34" rx="6" fill="#3a3f47"/>'
           f'<rect x="60" y="40" width="{w * thr}" height="34" rx="6" fill="{RED}" opacity="0.55"/>'
           f'<path d="M{60 + w * thr},30 V84" stroke="#f2c14e" stroke-width="3"/>'
           f'<text x="{60 + w * thr}" y="22" text-anchor="middle" fill="#f2c14e" font-size="15">eat at {eat_at:,} HP</text>'
           f'<text x="60" y="104" fill="#cfcfcf" font-size="14">0</text>'
           f'<text x="{60 + w}" y="104" text-anchor="end" fill="#cfcfcf" font-size="14">{hp:,.0f} HP</text>'
           f'<rect x="{60 + w * thr}" y="118" width="{min(w, w * big / hp)}" height="16" rx="4" '
           f'fill="{GREEN if safe else RED}"/>'
           f'<text x="60" y="131" fill="#cfcfcf" font-size="14">its biggest hit</text>'
           f'<text x="{min(60 + w * thr + w * big / hp + 8, w)}" y="131" fill="#e8e8e8" font-size="14">{big:,.0f}</text>')
    pic = _svg([bar], 150)
    st.markdown(pic, unsafe_allow_html=True)
    plan = cb.food_plan(f["cd"], f["prof"], r["taken_hr"], f["mods"])
    gd, _ = game_data()
    if plan and eff0:
        heal = max(1, int(plan["heal"] / eff0 * eff))
        per_hr = r["taken_hr"] / heal
        food_txt = (f" Your {(gd.items.get(plan['food']) or {}).get('name', plan['food'])} heals {heal:,} each, so you "
                    f"eat about {per_hr:,.0f} an hour here ({r['taken_hr']:,.0f} damage an hour).")
    else:
        food_txt = ""
    summary = (f"You eat when you're at {eat_at:,} HP or less. {f['name']}'s biggest hit is {big:,.0f}: "
               + ("it can't take you from above your eating point to 0 in one hit, so auto-eat keeps you safe."
                  if safe else "that's MORE than your eating point, so a big hit just above it can kill you before "
                  "you eat. Raise the threshold or your max HP, or fight something easier.") + food_txt)
    st.markdown(summary)
    note = ("Safe when the enemy's biggest hit is less than your HP at the threshold. Food per hour = damage taken "
            "per hour ÷ healing per food (Food Preservation Chance can keep the food).")
    st.caption(note)
    save_button(key, f"Auto Eat against {f['name']}", pic, [summary, "", note], f"auto-eat-{_slug(f['name'])}.png")


def ammo_runes(key="ammo", skill=None):
    st.markdown("**Ammo and Rune Preservation**: every attack uses **1 ammo** (ranged, misses too) or the "
                "spell's **runes** (magic). A preservation roll can save it: for magic **one roll saves the "
                "whole cast**.")
    f = _my_fight(key)
    if not f:
        return
    r, cb = f["r"], f["cb"]
    rows = cb.supplies(f["cd"], f["prof"], f["loadout"], f["spell"], f["mods"], r["attacks_hr"])
    if not rows:
        # melee: still show what your preservation bonuses would do with a bow or staff
        st.caption("Your weapon is melee, so nothing is used up. This shows what your Ammo Preservation "
                   "would do with a ranged weapon.")
        save0 = min(1.0, max(0.0, cb._supply_total(f["mods"], "AmmoPreservationChance")))
    else:
        save0 = rows[0]["save"]
    sv = st.slider("Preservation Chance", 0.0, 1.0, round(save0, 2), 0.01, key=f"{key}_{f['eid']}_s")
    n = round(sv * 100)
    grid_svg = _grid(n, GREEN, "saved", "used")
    st.markdown(grid_svg, unsafe_allow_html=True)
    gd, _ = game_data()
    lines = []
    for x in rows:
        per_hr = r["attacks_hr"] * x["per_attack"] * (1 - sv)
        nm = (gd.items.get(x["item"]) or {}).get("name", x["item"]) if x["item"] else "ammo"
        lasts = f", your {x['have']:,} last {x['have'] / per_hr:,.1f} h" if per_hr and x["have"] else ""
        lines.append(f"{nm}: {per_hr:,.0f} an hour ({x['per_attack']:g} per attack){lasts}")
    summary = f"Out of 100 attacks, about {n} use nothing." + (
        f" At {r['attacks_hr']:,.0f} attacks an hour against {f['name']}:" if lines else "")
    st.markdown(summary + "\n\n" + "\n".join(f"- {ln}" for ln in lines))
    note = "Used per hour = attacks per hour × amount per attack × (1 − Preservation Chance)."
    st.caption(note)
    save_button(key, f"Ammo and runes against {f['name']}", grid_svg, [summary] + lines + ["", note],
                f"ammo-runes-{_slug(f['name'])}.png")


def pets(key="pet", skill=None):
    st.markdown("**Pets**: every time you gain XP in a skill, there's a chance to get its pet, **in proportion to "
                "the XP**: XP gained ÷ 13,034,431 (the XP for level 99). Master pets are 8× rarer. The roll has "
                "no memory, so you're never \"due\" one.")
    from planner import pets as pt
    gd, _ = game_data()
    prof = profile()
    rows = pt.pet_rows(gd, prof, {})
    if not rows:
        return
    rows.sort(key=lambda x: (x["found"] is True, x["skill"], x["master"]))
    i = st.selectbox("Pet", range(len(rows)), key=f"{key}_pet",
                     format_func=lambda j: f"{rows[j]['name']} ({rows[j]['skill']}"
                     + (", master" if rows[j]["master"] else "") + (", found ✓" if rows[j]["found"] else "") + ")")
    p = rows[i]
    scale = p["scale"]
    xp = st.number_input(f"{p['skill']} XP so far", 0, 2_000_000_000, int(p["xp"]), step=100_000, key=f"{key}_{p['id']}_xp")
    w, top = 760, scale * 3
    pts = " ".join(f"{60 + w * k / 60},{190 - 160 * pt.odds(top * k / 60, scale)}" for k in range(61))
    you = min(xp, top)
    yx, yy = 60 + w * you / top, 190 - 160 * pt.odds(you, scale)
    marks = "".join(f'<path d="M60,{190 - 160 * q} H{60 + w}" stroke="#3a3f47" stroke-dasharray="4 5"/>'
                    f'<text x="52" y="{195 - 160 * q}" text-anchor="end" fill="#8a93a3" font-size="13">{q:.0%}</text>'
                    for q in (0.5, 0.9))
    pic = _svg([marks, f'<polyline points="{pts}" fill="none" stroke="{GREEN}" stroke-width="3"/>',
                f'<circle cx="{yx}" cy="{yy}" r="8" fill="#f2c14e"/>',
                f'<text x="{yx + 12}" y="{yy - 10}" fill="#f2c14e" font-size="15">you: {pt.odds(xp, scale):.0%}</text>',
                f'<text x="60" y="220" fill="#8a93a3" font-size="13">0 XP</text>',
                f'<text x="{60 + w}" y="220" text-anchor="end" fill="#8a93a3" font-size="13">{top:,.0f} XP</text>'], 230)
    st.markdown(pic, unsafe_allow_html=True)
    need50, need90 = pt.xp_for_chance(0.5, scale), pt.xp_for_chance(0.9, scale)
    summary = (f"After {xp:,} {p['skill']} XP, {pt.odds(xp, scale):.0%} of players would have {p['name']}. "
               + ("You've got it." if p["found"] else
                  f"From here, another {need50:,.0f} XP gives a 50% chance and {need90:,.0f} XP gives 90%, the same "
                  "however much you already have."))
    st.markdown(summary)
    note = f"The sum: chance by now = 1 − e^(−XP ÷ {scale:,})."
    st.caption(note)
    save_button(key, f"Pet: {p['name']}", pic, [summary, "", note], f"pet-{_slug(p['name'])}.png")


# ---------------------------------------------------------------------
# The list of pictures: which effects and skills each one explains
# ---------------------------------------------------------------------

ARTISAN = ["Smithing", "Crafting", "Fletching", "Runecrafting", "Cooking", "Herblore", "Beastcrafting", "Firemaking"]
ARTISAN_STEPS = ["Smithing", "Crafting", "Fletching", "Runecrafting", "Beastcrafting"]
VISUALISERS = {
    "priority": {"title": "🎣 Priority Angler and Junk Reroll", "fn": lambda key, skill=None: priority_angler(key),
                 "effects": ["Junk Reroll Chance", "Fish Chance"], "skills": ["Fishing"]},
    "woodcutting": {"title": "🪓 Tree health, Instant Cut, Weak Spot, Double Damage", "fn": woodcutting,
                    "effects": ["Instant Cut Chance", "Weak Spot Chance", "Double Damage Chance"],
                    "skills": ["Woodcutting"]},
    "traps": {"title": "🪤 Trap attempts", "fn": hunting_traps,
              "effects": ["Trapping Success Chance", "Trapping Reattempt Chance"],
              "skills": ["Hunting"]},
    "doubling": {"title": "✖️ Doubling Chance", "fn": doubling, "effects": ["Doubling Chance"],
                 "skills": ["Woodcutting", "Fishing", "Mining", "Hunting", "Thieving", "Farming"] + ARTISAN},
    "preservation": {"title": "🛡️ Preservation Chance", "fn": preservation,
                     "effects": ["Preservation Chance", "Food Preservation Chance"], "skills": ARTISAN + ["Hunting"]},
    "thieving": {"title": "🥷 Stealth, stuns and stages", "fn": thieving,
                 "effects": ["Stealth", "Perception", "Stun Avoidance Chance", "Stun Interval"], "skills": ["Thieving"]},
    "mining": {"title": "⛏️ Rock break chance", "fn": mining,
               "effects": ["Increase Rock Break Chance", "Minimum Prospecting", "Essence Item Chance",
                           "Stone Item Chance"], "skills": ["Mining"]},
    "steps": {"title": "🔨 Steps and Skip Step", "fn": skip_steps, "effects": ["Skip Step Chance"],
              "skills": ARTISAN_STEPS},
    "cooking": {"title": "🍳 Burning and Preservation on Fail", "fn": cooking,
                "effects": ["Preservation Chance On Fail", "Proficiency", "Difficulty"], "skills": ["Cooking"]},
    "techniques": {"title": "🧗 Technique XP and difficulty", "fn": techniques, "effects": [],
                   "skills": ["Agility"]},
    "agility": {"title": "🏃 Obstacles, fails and restarts", "fn": agility,
                "effects": ["Repeat Failed Obstacle Chance", "Skip Obstacle Chance", "Obstacle Difficulty",
                            "Trap Success Chance", "Keep Obstacle Reward On Fail"], "skills": ["Agility"]},
    "tracking": {"title": "🐾 Surveys and tracking steps", "fn": hunting_tracking,
                 "effects": ["Skip Tracking Step Chance", "Tracking Interval"],
                 "skills": ["Hunting"]},
    "hit": {"title": "🎯 Hit chance", "fn": hit_chance, "effects": ["Accuracy Rating", "Evasion Rating", "Hit Chance"],
            "skills": ["Combat"]},
    "damage": {"title": "💥 Damage per hit", "fn": damage,
               "effects": ["Max Hit", "Min Hit", "Min Hit Based On Max Hit", "Critical Hit Chance",
                           "Critical Hit Multiplier", "Magic Damage Bonus"], "skills": ["Combat"]},
    "autoeat": {"title": "🍖 Auto Eat", "fn": auto_eat,
                "effects": ["Auto Eat Threshold", "Auto Eat Efficiency", "Healing"], "skills": ["Combat"]},
    "ammo": {"title": "🏹 Ammo and Rune Preservation", "fn": ammo_runes,
             "effects": ["Ammo Preservation Chance", "Rune Preservation Chance"], "skills": ["Combat"]},
    "pets": {"title": "🐾 Pet chance", "fn": pets, "effects": [], "skills": ["Pets"]},
    "specials": {"title": "🎁 Special items", "fn": fishing_specials,
                 "effects": ["Increased Special Product Chance", "Second Special Item Chance"],
                 "skills": ["Fishing"]},
}


def for_effect(effect):
    """Keys of the pictures that explain this effect."""
    return [k for k, v in VISUALISERS.items() if effect in v["effects"]]


GENERAL = ("doubling", "preservation")         # shared by many skills: shown after the skill's own


def for_skill(skill):
    keys = [k for k, v in VISUALISERS.items() if skill in v["skills"]]
    return [k for k in keys if k not in GENERAL] + [k for k in keys if k in GENERAL]


def show(keys, key, skill=None):
    """One picture, or a picker when there are several (pills), drawn in place."""
    if not keys:
        return
    pick = keys[0] if len(keys) == 1 else st.pills(
        "Explain", keys, default=keys[0], key=f"{key}_which", format_func=lambda k: VISUALISERS[k]["title"],
        label_visibility="collapsed") or keys[0]
    VISUALISERS[pick]["fn"](f"{key}_{pick}", skill=skill) if skill else VISUALISERS[pick]["fn"](f"{key}_{pick}")
