"""
guide.py - reads the Guide topics from the guide/ folder.

Each topic is a Markdown file (GitHub's simple text format) with a small
header between --- lines, e.g.

    ---
    title: Slayer
    icon: 💀
    keywords: slayer, task, reroll, block
    pages: Combat (Slayer tab)=views/7_Combat.py|Prayer=views/13_Prayer.py
    ---
    ## In short
    ...

The file name decides the order (01_..., 02_...) and the part after the
number is the topic's link name: 05_slayer.md -> /guide?topic=slayer.
To add or fix a topic you only edit these files, no Python needed.
"""
import os
import re

GUIDE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guide")
GAME_VERSION = "0.11.9-alpha.7"          # the version the guide was checked against


def _parse(path):
    text = open(path, encoding="utf-8").read()
    meta, body = {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
    slug = re.sub(r"^\d+_", "", os.path.splitext(os.path.basename(path))[0])
    pages = []
    for part in (meta.get("pages") or "").split("|"):
        if "=" in part:
            label, target = part.split("=", 1)
            pages.append((label.strip(), target.strip()))
    return {"slug": slug, "title": meta.get("title", slug.replace("_", " ").title()),
            "icon": meta.get("icon", "📖"),
            "keywords": [k.strip().lower() for k in (meta.get("keywords") or "").split(",") if k.strip()],
            "pages": pages, "special": meta.get("special", ""), "body": body.strip()}


def topics():
    """Every topic, in file-name order."""
    if not os.path.isdir(GUIDE_DIR):
        return []
    return [_parse(os.path.join(GUIDE_DIR, f)) for f in sorted(os.listdir(GUIDE_DIR)) if f.endswith(".md")]


def search(all_topics, query):
    """Topics matching every word of the query (title, keywords or text),
    best matches first: title > keyword > anywhere in the text."""
    words = [w for w in re.findall(r"\w+", (query or "").lower()) if w]
    if not words:
        return all_topics
    scored = []
    for t in all_topics:
        score = 0
        for w in words:
            if w in t["title"].lower():
                score += 3
            elif any(w in k for k in t["keywords"]):
                score += 2
            elif w in t["body"].lower():
                score += 1
            else:
                score = -1
                break
        if score > 0:
            scored.append((score, t))
    return [t for _, t in sorted(scored, key=lambda x: -x[0])]
