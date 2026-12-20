"""
check_shop.py - prints how the game data describes the shop purchases that
sell Cowhide / Green Dragonhide, so we can see why the game hides them but
the planner doesn't. Read-only: it changes nothing.

Run (PowerShell, project folder, venv active):
    python tools\\check_shop.py "E:\\Tools\\MelvorExtract_alpha6"
Then copy everything it prints back to Claude.
"""
import json
import sys
from pathlib import Path

ITEMS = ["Cowhide", "GreenDragonhide"]           # items the planner thinks you can buy

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
data = json.loads((root / "Data" / "Packages" / "MelvorBase.json").read_text(encoding="utf-8"))
objects = data["Objects"]
version = (root / "project.godot").read_text(encoding="utf-8", errors="replace")
print("project.godot version line:", [l for l in version.splitlines() if "version" in l.lower()][:3])

# Every field name any shop purchase uses (to spot new ones like "Hidden")
fields = sorted({k for p in objects["ShopPurchase"] for k in p})
print("\nShopPurchase fields:", fields)

subcats = {s["Id"]: s for s in objects.get("ShopSubcategory", [])}
cats = {c["Id"]: c for c in objects.get("ShopCategory", [])}
for p in objects["ShopPurchase"]:
    gives = [i["Item"].split(":")[-1] for i in (p.get("Provides") or {}).get("Items") or []]
    if not any(i in gives for i in ITEMS):
        continue
    print("\n=== Purchase:", p["Id"])
    print(json.dumps({k: v for k, v in p.items() if k != "Icon"}, indent=1))
    sub = subcats.get((p.get("Subcategory") or "").split(":")[-1])
    print("--- its subcategory:", json.dumps({k: v for k, v in (sub or {}).items() if k != "Icon"}))
    cat = cats.get(((sub or {}).get("Category") or "").split(":")[-1])
    print("--- its category:", json.dumps({k: v for k, v in (cat or {}).items() if k != "Icon"}))

# Any navigation entries that mention that subcategory (the shop's side menu)
print("\nShopNavigationOption entries mentioning Materials:")
for n in objects.get("ShopNavigationOption", []):
    if "Materials" in json.dumps(n):
        print(json.dumps({k: v for k, v in n.items() if k != "Icon"}))
