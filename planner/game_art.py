"""
game_art.py - finds the game's own picture for a name, when the game art is
switched on (ICON_MODE = "game", app/common.py). Otherwise the site uses the
stand-in badges from planner/icons.py.

The pictures are made by loader/build_icons.py into app/static/game/, named
after the game's own paths: res://Assets/Items/OakLog.png -> Items/OakLog.webp.
Streamlit serves that folder at  app/static/game/...  (enableStaticServing in
.streamlit/config.toml).

Where each picture comes from:
  - items and skill actions: their icon_path in the database
  - skills: Icons/<Skill>.png
  - monsters, pets, NPCs, shop upgrades, currencies: manifest.json (by id and name)
A name with no picture (or a picture missing from the folder) returns None,
and the caller falls back to the stand-in badge.
"""
import json
import os

URL_PREFIX = "app/static/game/"
ALIASES = {"gp": "gold pieces", "coins": "gold pieces"}       # names the site uses for coins


def web_name(res_path):
    """Same rule as loader/build_icons.py."""
    if not res_path:
        return None
    rel = res_path.removeprefix("res://Assets/")
    return rel if rel.lower().endswith(".svg") else rel.rsplit(".", 1)[0] + ".webp"


class GameArt:
    def __init__(self, gd, folder, enemies=None):
        """gd = game data; folder = app/static/game; enemies = combat enemies
        (cd.enemies) for monster sprites (also in the manifest)."""
        self.folder = folder
        self.files = set()
        if os.path.isdir(folder):
            for base, _, names in os.walk(folder):
                for n in names:
                    self.files.add(os.path.relpath(os.path.join(base, n), folder).replace(os.sep, "/"))
        self.manifest = {"by_id": {}, "by_name": {}, "names": {}, "quest_npcs": {}}
        mpath = os.path.join(folder, "manifest.json")
        if os.path.exists(mpath):
            with open(mpath, encoding="utf-8") as f:
                self.manifest = json.load(f)
        # name lookups
        self.actions = {}                         # (skill, lower name) -> web name
        for a in gd.actions:
            if a.get("icon_path"):
                self.actions.setdefault(((a.get("skill_id") or ""), a["name"].lower()), web_name(a["icon_path"]))
        self.items = {}
        for it in gd.items.values():
            if it.get("icon_path"):
                self.items.setdefault(it["name"].lower(), web_name(it["icon_path"]))
        self.enemies = {}
        for e in (enemies or {}).values():
            dn = e.get("DisplayName")
            n = (dn.get("Singular") if isinstance(dn, dict) else dn) or e.get("Id")
            if e.get("Sprite") and n:
                self.enemies.setdefault(n.lower(), web_name(e["Sprite"]))

    @property
    def available(self):
        """True when the pictures have been built into the folder."""
        return bool(self.files)

    def _url(self, web):
        return URL_PREFIX + web if web and web in self.files else None

    def for_name(self, name, skill=None):
        """The picture URL for something shown by name (optionally within a
        skill), or None. Order: the skill itself, the skill's action, an item,
        a monster, then anything else in the manifest (pet, NPC, shop, coins)."""
        if not name:
            return None
        low = ALIASES.get(name.lower(), name.lower())
        tries = []
        if skill and name == skill:
            tries += [f"Icons/{skill}.webp", f"Icons/{skill}_64.webp"]     # Defence only has a _64 version
        if skill:
            tries.append(self.actions.get((skill, low)))
        tries.append(self.items.get(low))
        tries.append(self.enemies.get(low))
        for kind in ("Enemy", "Pet", "NPC", "ShopPurchase", "Currency"):
            tries.append((self.manifest["by_name"].get(kind) or {}).get(low))
        if not skill:
            tries += [v for (s, n), v in self.actions.items() if n == low][:1]   # any skill's action
        for t in tries:
            url = self._url(t)
            if url:
                return url
        return None

    def file(self, rel):
        """URL for a picture by its path in the folder ('Icons/Combat'), trying the
        plain and _64 versions. None if neither was built."""
        return self._url(f"{rel}.webp") or self._url(f"{rel}_64.webp")

    def for_id(self, kind, obj_id):
        """Picture URL by game id: ('Enemy', 'BogBloomer'), ('Pet', 'Toby'), ('NPC', 'Lira')."""
        return self._url((self.manifest["by_id"].get(kind) or {}).get(obj_id))

    def quest_npcs(self, quest_id):
        """[(npc id, name, picture url)] for the NPCs who talk in a quest."""
        out = []
        names = (self.manifest.get("names") or {}).get("NPC") or {}
        for npc in self.manifest["quest_npcs"].get(quest_id) or []:
            url = self.for_id("NPC", npc)
            if url:
                out.append((npc, names.get(npc, npc), url))
        return out
