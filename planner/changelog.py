"""
changelog.py - reads CHANGELOG.md into entries for the Changelog page.

The file format (see the comment at the top of CHANGELOG.md):
    ## 2026-12-20                 a date heading, newest first
    ### New: Short title          an entry, starting with its category (New, Improved,
                                  Fixed, Game data, or Note for announcements)
    - dot point                   what changed

Anything inside <!-- --> is ignored, so the how-to note at the top of the
file doesn't show on the site.
"""
import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
CATEGORIES = {"New": "✨", "Improved": "🔧", "Fixed": "🐛", "Game data": "📦", "Note": "📢"}


def load(path=CHANGELOG):
    """[{"date": "2026-12-20", "category": "New", "icon": "✨", "title": "...",
    "points": [...], "version": "0.11.9-alpha.6" or None}, ...] newest first."""
    if not path.exists():
        return []
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    entries, date = [], None
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            date = line[3:].strip()
        elif line.startswith("### "):
            head = line[4:].strip()
            cat, _, title = head.partition(":")
            cat = cat.strip()
            if cat not in CATEGORIES or not title:
                cat, title = "Improved", head           # no category given: treat as an improvement
            version = re.search(r"\d+\.\d+\.\d+(?:-[\w.]+)?", title) if cat == "Game data" else None
            entries.append({"date": date, "category": cat, "icon": CATEGORIES[cat], "title": title.strip(),
                            "points": [], "version": version.group(0) if version else None})
        elif line.startswith("- ") and entries:
            entries[-1]["points"].append(line[2:].strip())
    return entries


def nice_date(d):
    """'2026-12-20' -> '20 Dec 2026'; anything else (e.g. 'Before 19 Dec 2026') as written."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", d or "")
    if not m:
        return d or ""
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return f"{int(m.group(3))} {months[int(m.group(2)) - 1]} {m.group(1)}"
