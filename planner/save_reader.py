"""
save_reader.py - read a Melvor Idle 2 save (.sav) into a plain Python dict.

Tested on game version 0.11.9-alpha.1. Read-only: it never writes to the save.

Every layout below was copied from the game's own save code (the WriteTo
methods in the C# source), so each section names the file it came from.

HOW THE FILE IS BUILT
  1. The whole file is Brotli-compressed (no end marker, so we stream it).
  2. Inside is a tree of "chunks": name + 4-byte length + data.
     A "region" is the same idea without a name: 4-byte length + data.
  3. Text and IDs are .NET strings: a length (7 bits per byte) then UTF-8.
  4. The last 69 bytes are a trailer (looks like a checksum). We skip it.

Usage:
    python tools/save_reader.py "C:\\path\\to\\save.sav"         # prints a summary
    from tools.save_reader import read_save; profile = read_save(path)
"""
import sys
import math
import struct
import brotli


# ---------------------------------------------------------------------
# Low-level reading
# ---------------------------------------------------------------------

def decompress(raw: bytes) -> bytes:
    """Brotli-decode in pieces and keep draining, because the stream has no
    end marker and newer brotli versions hand output back in batches."""
    dec = brotli.Decompressor()
    out = []
    for i in range(0, len(raw), 4096):
        out.append(dec.process(raw[i:i + 4096]))
        while True:
            chunk = dec.process(b"")
            if not chunk:
                break
            out.append(chunk)
    return b"".join(out)


class Reader:
    """Reads values one after another from a slice of the decoded bytes,
    the same way the game's SaveReader does."""

    def __init__(self, data: bytes, start: int = 0, end: int | None = None):
        self.b = data
        self.i = start
        self.end = len(data) if end is None else end

    def int32(self):
        v = struct.unpack_from("<i", self.b, self.i)[0]
        self.i += 4
        return v

    def int64(self):
        v = struct.unpack_from("<q", self.b, self.i)[0]
        self.i += 8
        return v

    def double(self):
        v = struct.unpack_from("<d", self.b, self.i)[0]
        self.i += 8
        return v

    def bool(self):
        v = self.b[self.i] != 0
        self.i += 1
        return v

    def string(self):
        # .NET "7-bit encoded" length: 7 bits per byte, top bit = more bytes
        n = shift = 0
        while True:
            x = self.b[self.i]
            self.i += 1
            n |= (x & 0x7F) << shift
            if x < 0x80:
                break
            shift += 7
        s = self.b[self.i:self.i + n].decode("utf-8")
        self.i += n
        return s

    def id(self):
        """A game object reference: 'MelvorBase:NormalLog' -> 'NormalLog'."""
        return self.string().split(":", 1)[-1]

    def region(self):
        """A length-prefixed block. Returns a Reader limited to that block
        and moves past it, so a mistake inside can't throw off the rest."""
        length = self.int32()
        sub = Reader(self.b, self.i, self.i + length)
        self.i += length
        return sub

    def chunks(self):
        """Named chunks: count, then (name, region) pairs. Returns a dict."""
        out = {}
        for _ in range(self.int32()):
            name = self.string()
            out[name] = self.region()
        return out


def safe(fn, default):
    """Run one section's parser; if the game changed that section's layout,
    keep going with a default instead of losing the whole save."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - we really do want to keep going
        safe.errors.append(f"{fn.__name__}: {e}")
        return default
safe.errors = []


# ---------------------------------------------------------------------
# Section parsers (one per game save method)
# ---------------------------------------------------------------------

def parse_toolbelt(r: Reader):
    """Components/Toolbelt/ToolbeltComponent.cs + ActiveToolbeltSlot.cs
    count, then per slot: slot id, region(int32 quantity, bool, [item id])."""
    slots = {}
    for _ in range(r.int32()):
        slot = r.id()
        reg = r.region()
        qty = reg.int32()
        item = reg.id() if reg.bool() else None
        slots[slot] = {"item": item, "qty": qty}
    return slots


def parse_pets(r: Reader):
    """Components/Pets/PetsComponent.cs + ActivePet.cs
    count, then per pet: pet id, region(bool unlocked, ...)."""
    pets = {}
    for _ in range(r.int32()):
        pet = r.id()
        reg = r.region()
        pets[pet] = reg.bool()
    return pets


def parse_mastery_guild(r: Reader):
    """Components/MasteryGuild/MasteryGuildComponent.cs + ActiveMasteryGuildTask.cs
    bool + [selected category], count, then per task:
      task id, region(bool hasGoal, [goal id, region(double progress, bool complete, bool active)],
                      bool triggerMet)
    Returns {task_id: {"progress", "goal_complete", "trigger_met"}}.
    Tasks checked by a live condition (e.g. 'reach level 50') have no saved
    goal; the bonus engine works those out from the rest of the save."""
    if r.bool():
        r.id()
    tasks = {}
    for _ in range(r.int32()):
        task = r.id()
        reg = r.region()
        info = {"progress": None, "goal_complete": None, "trigger_met": False}
        if reg.bool():
            reg.string()                       # goal id
            goal = reg.region()
            info["progress"] = goal.double()
            info["goal_complete"] = goal.bool()
        info["trigger_met"] = reg.bool()
        tasks[task] = info
    return tasks


def parse_astrology(r: Reader):
    """Entities/Astrology/AstrologyActionComponent.cs + ActiveAstrologyConstellation.cs
    timer state (skipped), 2 bools, count, then per constellation:
      id, region(double knowledge, n minor node ids, m major node ids)"""
    # The action timer is written first. Its size isn't fixed, so instead of
    # decoding it we jump to the constellation count, which sits right
    # before the first 'MelvorBase:' constellation id.
    start = r.b.index(b"MelvorBase:", r.i, r.end) - 1 - 4
    r.i = start
    out = {}
    for _ in range(r.int32()):
        cid = r.id()
        reg = r.region()
        knowledge = reg.double()
        minors = [reg.id() for _ in range(reg.int32())]
        majors = [reg.id() for _ in range(reg.int32())]
        out[cid] = {"knowledge": knowledge, "minor_nodes": minors, "major_nodes": majors}
    return out


def parse_shop(r: Reader):
    """Components/Shop/ShopComponent.cs
    3 bools, int32 custom quantity, int32 mode, count, then (int32 times bought, purchase id)."""
    r.bool(); r.bool(); r.bool()
    r.int32(); r.int32()
    bought = {}
    for _ in range(r.int32()):
        times = r.int32()
        bought[r.id()] = times
    return bought


def parse_quests(r: Reader):
    """Entities/Quests/QuestsComponent.cs + ActiveQuest.cs
    count, then per quest: id, region(int32 state, ...).
    States: 0 unstarted, 1 in progress, 2 completed, 3 rewards claimed."""
    names = {0: "Unstarted", 1: "InProgress", 2: "Completed", 3: "Claimed"}
    quests = {}
    for _ in range(r.int32()):
        qid = r.id()
        reg = r.region()
        quests[qid] = names.get(reg.int32(), "Unknown")
    return quests


def parse_equipment(r: Reader):
    """Components/Equipment/EquipmentComponent.cs + ActiveEquipmentSlot.cs
    count, then per slot: slot id, region(int32 qty, bool occupied, bool, [item id])."""
    slots = {}
    for _ in range(r.int32()):
        slot = r.id()
        reg = r.region()
        qty = reg.int32()
        reg.bool()
        item = reg.id() if reg.bool() else None
        slots[slot] = {"item": item, "qty": qty}
    return slots


def parse_bank(r: Reader):
    """Components/Inventories/StackableInventory.cs + Entities/Bank/BankTabInventory.cs
    int32 selected tab, int32 tab count, then per tab:
      int32 max stacks, int32 min qty, int32 max qty, bool, bool, count,
      per stack: int32 quantity, bool placeholder, bool locked, item id,
      then the tab's own bits: label, tag count + (bool, bool, tag id) each,
      bool + [icon item id]."""
    items = {}
    r.int32()
    for _ in range(r.int32()):
        r.int32(); r.int32(); r.int32(); r.bool(); r.bool()
        for _ in range(r.int32()):
            qty = r.int32()
            r.bool(); r.bool()
            item = r.id()
            items[item] = items.get(item, 0) + qty
        r.string()                                  # tab label, e.g. "Tab 1"
        for _ in range(r.int32()):                  # auto-sort tags
            r.bool(); r.bool(); r.string()
        if r.bool():                                # tab icon
            r.string()
    return items


def parse_statistics(r: Reader):
    """Components/Statistics/StatisticsComponent.cs (+ skill subclasses such as
    Entities/Astrology/Statistics/AstrologyStatistics.cs, which add more lists)
    Simple stats:  count, (stat id, region(double value))
    Then one or more lists of "dictionary" stats, all the same shape:
                   count, (stat id, region(int32 n, n x (double value, key id)))
    e.g. {'WoodcuttingItemGained': {'NormalLog': 9459, 'BirdNest': 849}}
         {'AstrologyTimesEventObserved': {'NothingObservation8': 427, ...}}
    Mastery Guild tasks like 'get 1 Bird Nest' or 'observe event X' check these.
    Returns (simple stats, dictionary stats)."""
    simple = {}
    for _ in range(r.int32()):
        stat = r.id()
        reg = r.region()
        if reg.end - reg.i == 8:
            simple[stat] = reg.double()
    lists = {}
    while r.i < r.end:                      # item, currency, then any extras
        for _ in range(r.int32()):
            stat = r.id()
            reg = r.region()
            values = {}
            for _ in range(reg.int32()):
                value = reg.double()
                values[reg.id()] = value
            lists[stat] = values
    return simple, lists


def parse_wallet(r: Reader):
    """count, then (int64 amount, currency id)."""
    wallet = {}
    for _ in range(r.int32()):
        amount = r.int64()
        wallet[r.id()] = amount
    return wallet


# ---------------------------------------------------------------------
# XP -> level (RuneScape curve, which Melvor uses)
# ---------------------------------------------------------------------

_XP_TABLE = [0]
_total = 0
for _lvl in range(1, 120):
    _total += math.floor(_lvl + 300 * 2 ** (_lvl / 7))
    _XP_TABLE.append(_total // 4)   # _XP_TABLE[n] = XP needed for level n+1


def xp_to_level(xp: float) -> int:
    for level in range(1, 120):
        if xp < _XP_TABLE[level]:
            return level
    return 120


# ---------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------

def read_save(path: str) -> dict:
    """Read a .sav file from disk."""
    return read_save_bytes(open(path, "rb").read())


def read_save_text(text: str) -> dict:
    """Read the save STRING the game lets you copy (Settings > export).
    It's the same file, just written out as base64 text."""
    import base64
    return read_save_bytes(base64.b64decode("".join(text.split())))


def read_save_bytes(raw: bytes) -> dict:
    """Read a save from raw file bytes (what the website gets from an upload)."""
    safe.errors = []
    data = decompress(raw)

    # Module list: 4-byte count sits right before the first module name
    root = Reader(data, data.index(b"\x1aMelvorBase:OfflineProgress") - 4, len(data) - 69)
    modules = {name.split(":", 1)[-1]: reg for name, reg in root.chunks().items()}

    profile = {"skills": {}, "toolbelt": {}, "pets": {}, "mastery_guild": {},
               "astrology": {}, "shop": {}, "quests": {}, "equipment": {},
               "bank": {}, "wallet": {}, "value_stats": {}, "item_stats": {},
               "errors": safe.errors}

    for name, reg in modules.items():
        # A module's parts are named chunks. Some modules end with an extra
        # byte after the chunks, which is fine to ignore.
        try:
            parts = reg.chunks()
        except Exception:  # noqa: BLE001
            continue

        if "Experience" in parts:
            xp = parts["Experience"].double()
            profile["skills"][name] = {"xp": xp, "level": xp_to_level(xp)}
        if "Toolbelt" in parts:
            profile["toolbelt"][name] = safe(lambda p=parts: parse_toolbelt(p["Toolbelt"]), {})
        if "Pets" in parts:
            profile["pets"][name] = safe(lambda p=parts: parse_pets(p["Pets"]), {})
        if "MasteryGuild" in parts:
            profile["mastery_guild"][name] = safe(lambda p=parts: parse_mastery_guild(p["MasteryGuild"]), {})

        if "Statistics" in parts:
            simple, lists = safe(lambda p=parts: parse_statistics(p["Statistics"]), ({}, {}))
            profile["value_stats"].update(simple)
            profile["item_stats"].update(lists)

        if name == "Astrology" and "Action" in parts:
            profile["astrology"] = safe(lambda p=parts: parse_astrology(p["Action"]), {})
        if name == "Shop" and "Shop" in parts:
            profile["shop"] = safe(lambda p=parts: parse_shop(p["Shop"]), {})
        if name == "Quests" and "Quests" in parts:
            profile["quests"] = safe(lambda p=parts: parse_quests(p["Quests"]), {})
        if name == "Combat" and "Equipment" in parts:
            profile["equipment"] = safe(lambda p=parts: parse_equipment(p["Equipment"]), {})
        if name == "Bank":
            if "Inventory" in parts:
                profile["bank"] = safe(lambda p=parts: parse_bank(p["Inventory"]), {})
            if "Wallet" in parts:
                profile["wallet"] = safe(lambda p=parts: parse_wallet(p["Wallet"]), {})

    return profile


if __name__ == "__main__":
    p = read_save(sys.argv[1])
    print(f"{'Skill':16}{'Level':>6}{'XP':>14}")
    for s, v in p["skills"].items():
        print(f"{s:16}{v['level']:>6}{v['xp']:>14,.0f}")
    print("\nWallet:", {k: f"{v:,}" for k, v in p["wallet"].items()})
    print(f"Bank: {len(p['bank'])} different items")
    print(f"Shop upgrades bought: {len(p['shop'])}")
    done = [q for q, s in p["quests"].items() if s in ("Completed", "Claimed")]
    print(f"Quests done: {len(done)}  ({', '.join(done)})")
    print("Equipped:", {k: v["item"] for k, v in p["equipment"].items() if v["item"]})
    tools = {s: [v["item"] for v in slots.values() if v["item"]] for s, slots in p["toolbelt"].items()}
    print("Toolbelt items:", {s: t for s, t in tools.items() if t})
    print("Pets:", [pet for s in p["pets"].values() for pet, ok in s.items() if ok])
    for cid, c in p["astrology"].items():
        print(f"  {cid:10} knowledge {c['knowledge']:>10,.0f}  minors {len(c['minor_nodes']):>2}  majors {len(c['major_nodes'])}")
    if p["errors"]:
        print("\nSections that couldn't be read:", p["errors"])
