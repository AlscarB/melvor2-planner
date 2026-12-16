"""
placeholder_icons.py - stand-in icons until Games by Malcs says yes (or no).

Makes a small SVG badge for any skill/item/action: a rounded square in the
skill's colour with up to two letters from the name. No game art involved,
so the public site is safe to publish.

How to swap to real icons later: the database already stores each thing's
game icon path (icon_path). If permission comes through, the app just
checks for a real PNG first and falls back to these badges.

Usage in Streamlit (later batch):
    from tools.placeholder_icons import icon_data_uri
    st.markdown(f'<img src="{icon_data_uri("Normal Log", "Woodcutting")}" width="32">',
                unsafe_allow_html=True)
"""
import base64
import html

# One colour per skill, picked to roughly match the game's own skill colours
SKILL_COLOURS = {
    "Woodcutting": "#3f8f3a", "Firemaking": "#d9622b", "Fishing": "#3a7bd5",
    "Cooking": "#c0392b", "Mining": "#7f8c8d", "Smithing": "#5d6d7e",
    "Fletching": "#8e6e3c", "Crafting": "#a0522d", "Runecrafting": "#8e44ad",
    "Hunting": "#6b8e23", "Beastcrafting": "#b03a5b", "Astrology": "#2c3e94",
    "Herblore": "#27ae60", "Thieving": "#4a4a4a", "Agility": "#16a085",
    "Farming": "#7cb342", "Ranching": "#c49a3a",
    "Attack": "#9b2d20", "Strength": "#2e7d32", "Defence": "#1f5fa8",
    "Hitpoints": "#c62828", "Ranged": "#558b2f", "Magic": "#3949ab",
    "Prayer": "#d4ac0d", "Slayer": "#37474f",
}
DEFAULT_COLOUR = "#666666"


def initials(name: str) -> str:
    """'Normal Log' -> 'NL', 'Ko' -> 'Ko', 'Stone' -> 'St'."""
    words = [w for w in name.replace("-", " ").split() if w[:1].isalnum()]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    word = words[0] if words else "?"
    return word[:2].capitalize()


def icon_svg(name: str, skill: str | None = None, size: int = 64) -> str:
    """Return the SVG markup for one badge."""
    colour = SKILL_COLOURS.get(skill or "", DEFAULT_COLOUR)
    text = html.escape(initials(name))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 64 64">'
        f'<rect x="2" y="2" width="60" height="60" rx="12" fill="{colour}"/>'
        f'<rect x="2" y="2" width="60" height="60" rx="12" fill="none" stroke="#000" stroke-opacity=".25" stroke-width="3"/>'
        f'<text x="32" y="41" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="24" font-weight="700" fill="#fff">{text}</text>'
        f'</svg>'
    )


def icon_data_uri(name: str, skill: str | None = None, size: int = 64) -> str:
    """Same badge as a data URI, so it can go straight into an <img src=...>."""
    svg = icon_svg(name, skill, size).encode("utf-8")
    return "data:image/svg+xml;base64," + base64.b64encode(svg).decode("ascii")


if __name__ == "__main__":
    # Quick preview: writes placeholder_preview.html you can open in a browser
    samples = [("Woodcutting", "Woodcutting"), ("Normal Log", "Woodcutting"), ("Stone", "Mining"),
               ("Raw Shrimp", "Fishing"), ("Stone Sword", "Smithing"), ("Ko", "Astrology"),
               ("Citizen", "Thieving"), ("Potato", "Farming"), ("Air Rune", "Runecrafting"),
               ("Mithril Javelins", "Fletching"), ("Banana Pancakes", "Cooking"), ("Bird Nest", None)]
    cells = "".join(
        f'<div style="text-align:center;width:110px"><img src="{icon_data_uri(n, s)}" width="64"><br>'
        f'<small>{html.escape(n)}</small></div>' for n, s in samples)
    page = ('<html><body style="background:#1e1e1e;color:#ddd;font-family:sans-serif">'
            '<h3>Stand-in icons</h3><div style="display:flex;flex-wrap:wrap;gap:12px">'
            f'{cells}</div></body></html>')
    with open("placeholder_preview.html", "w", encoding="utf-8") as f:
        f.write(page)
    print("Wrote placeholder_preview.html")
