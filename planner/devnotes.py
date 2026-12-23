"""
devnotes.py - reads the summaries of the official patch notes from the
patchnotes/ folder, for the "What the devs said" half of the Patch notes page.

Each patch is a Markdown file with a small header between --- lines:

    ---
    version: 0.11.9                 # matches game versions like 0.11.9-alpha.7
    title: Game Update v0.11.9-alpha
    date: 2026-12-16
    link: https://news.melvoridle.com/...   (the official notes)
    builds: (optional) which builds the notes cover
    ---
    ## In short
    ...

The text is our own short summary, not a copy of the official notes, so it's
fine to publish; the link points readers to the full version. To add a new
patch, add a file (the number at the front keeps them in order). No Python needed.
"""
import datetime
import os
import re

NOTES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "patchnotes")


def _parse(path):
    """One file -> {version, title, date, link, builds, body}."""
    text = open(path, encoding="utf-8").read()
    meta, body = {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)          # split on the FIRST colon only (links contain colons)
                meta[k.strip()] = v.strip()
    try:
        date = datetime.date.fromisoformat(meta.get("date", ""))
    except ValueError:
        date = None
    return {"version": meta.get("version", ""), "title": meta.get("title", os.path.basename(path)),
            "date": date, "link": meta.get("link", ""), "builds": meta.get("builds", ""),
            "body": body.strip()}


def notes():
    """Every patch summary, newest first."""
    if not os.path.isdir(NOTES_DIR):
        return []
    found = [_parse(os.path.join(NOTES_DIR, f)) for f in os.listdir(NOTES_DIR) if f.endswith(".md")]
    return sorted(found, key=lambda n: n["date"] or datetime.date.min, reverse=True)


def for_version(all_notes, game_version):
    """The summary that covers a game version: '0.11.9-alpha.7' -> the 0.11.9 notes.
    None if there isn't one."""
    base = (game_version or "").split("-")[0]
    return next((n for n in all_notes if n["version"] == base), None)
