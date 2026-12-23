"""
build_icons.py - make the small web pictures the site shows when the game's
own art is switched on (ICON_MODE = "game", see app/common.py).

Run it on your PC after extracting the game, the same way as the data loader:

    python loader/build_icons.py "E:\\Tools\\MelvorExtract_alpha7"

What it does:
  1. Reads the game data (Data/Packages/MelvorBase.json) and collects every
     picture it points to (res://Assets/...png): items, skill actions,
     monsters, pets, NPCs, shop upgrades, skill icons. Backgrounds are skipped
     (big, and the site doesn't use them).
  2. Shrinks each one into app/static/game/ as a WebP (a small web image
     format): icons 64 px, monsters and NPC portraits 128 px. SVG pictures
     (e.g. coins) are copied as they are.
  3. Writes app/static/game/manifest.json: which picture belongs to which
     monster / pet / NPC / shop upgrade / currency (by id and name), and which
     NPCs talk in each quest. Items and skill actions don't need it: their
     picture paths are already in the database.

app/static/game/ is git-ignored, so nothing here is published unless you
decide to commit it (only once Games by Malcs says it's OK).
Needs Pillow:  pip install pillow
"""
import json
import re
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    sys.exit("Needs Pillow first:  pip install pillow")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "static" / "game"
SKIP_FOLDERS = ("Backgrounds/",)          # big scene art the site doesn't use
BIG_FOLDERS = ("Monsters/", "NPCs/")      # shown larger (128 px), everything else 64 px
PICTURE_FIELDS = ("Icon", "Sprite", "IconPath", "Image")


def web_name(res_path):
    """'res://Assets/Items/OakLog.png' -> 'Items/OakLog.webp' (SVGs keep .svg).
    The app uses the same rule (planner/game_art.py) to find the file."""
    rel = res_path.removeprefix("res://Assets/")
    return rel if rel.lower().endswith(".svg") else rel.rsplit(".", 1)[0] + ".webp"


def _display(o):
    dn = o.get("DisplayName")
    return (dn.get("Singular") if isinstance(dn, dict) else dn) or o.get("Id")


def collect(data):
    """(every res path, manifest). Walks every object in the data file and
    picks up any picture field it has."""
    paths = set()
    manifest = {"by_id": {}, "by_name": {}, "names": {}, "quest_npcs": {}}
    for kind, objects in (data.get("Objects") or {}).items():
        if not isinstance(objects, list):
            continue
        for o in objects:
            if not isinstance(o, dict):
                continue
            pic = next((o[f] for f in PICTURE_FIELDS if isinstance(o.get(f), str)
                        and o[f].startswith("res://Assets/")), None)
            if not pic or pic.startswith(tuple("res://Assets/" + s for s in SKIP_FOLDERS)):
                continue
            paths.add(pic)
            web = web_name(pic)
            manifest["by_id"].setdefault(kind, {})[o.get("Id")] = web
            name = _display(o)
            if name:
                manifest["by_name"].setdefault(kind, {}).setdefault(name.lower(), web)
                manifest["names"].setdefault(kind, {})[o.get("Id")] = name
    # Every other picture path mentioned anywhere (skill icons like Icons/Mining.png etc.)
    text = json.dumps(data)
    for p in re.findall(r'res://Assets/[^"]+?\.(?:png|svg)', text):
        if not p.startswith(tuple("res://Assets/" + s for s in SKIP_FOLDERS)):
            paths.add(p)
    # Which NPCs talk in each quest (dialogue lines name them: "Npc": "MelvorBase:Lira")
    for q in (data.get("Objects") or {}).get("Quest") or []:
        found = []
        for npc in re.findall(r'"Npc": "(?:MelvorBase:)?([A-Za-z0-9_]+)"', json.dumps(q)):
            if npc not in ("System", "Player") and npc not in found:
                found.append(npc)
        if found:
            manifest["quest_npcs"][q.get("Id")] = found
    return paths, manifest


def convert(src, dst, size):
    """Shrink one PNG to fit size x size (never enlarged) and save it as WebP."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".svg":
        shutil.copyfile(src, dst)
        return
    with Image.open(src) as im:
        im = im.convert("RGBA")
        im.thumbnail((size, size), Image.LANCZOS)        # keeps the shape, only ever smaller
        im.save(dst, "WEBP", quality=88, method=4)       # method 4: quick, nearly as small as the slowest


def main(extract_path):
    extract = Path(extract_path)
    data_file = extract / "Data" / "Packages" / "MelvorBase.json"
    if not data_file.exists():
        sys.exit(f"Can't find {data_file}. Point this at the folder GDRE Tools extracted into.")
    data = json.loads(data_file.read_text(encoding="utf-8"))
    paths, manifest = collect(data)
    print(f"The game data points to {len(paths):,} pictures")

    made = missing = 0
    missing_list = []
    for res in sorted(paths):
        src = extract / res.removeprefix("res://")
        dst = OUT / web_name(res)
        if not src.exists():
            missing += 1
            missing_list.append(res)
            continue
        if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
            made += 1                                       # already up to date
            continue
        size = 128 if res.removeprefix("res://Assets/").startswith(BIG_FOLDERS) else 64
        try:
            convert(src, dst, size)
            made += 1
        except Exception as e:                              # noqa: BLE001 - one bad file shouldn't stop the rest
            missing += 1
            missing_list.append(f"{res} ({e})")
        if made % 500 == 0:
            print(f"  {made:,} done...")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"Made {made:,} pictures in {OUT} ({total / 1e6:.1f} MB)")
    if missing:
        print(f"{missing:,} couldn't be made (not in the extract, or unreadable). First few:")
        for m in missing_list[:10]:
            print("   ", m)
        print("Those show the stand-in icon instead.")
    print("To see them locally: put ICON_MODE=game in .env and restart the app (Ctrl+C, then streamlit run app\\Home.py).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('Usage: python loader/build_icons.py "E:\\Tools\\MelvorExtract_alpha7"')
    main(sys.argv[1])
