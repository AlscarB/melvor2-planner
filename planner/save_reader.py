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
import re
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


QUEST_STATES = {0: "Unstarted", 1: "InProgress", 2: "Completed", 3: "Claimed"}
STEP_STATES = {0: "Inactive", 1: "Active", 2: "Complete"}


def parse_quests(r: Reader):
    """Entities/Quests/QuestsComponent.cs + ActiveQuest.cs
    count, then per quest: id, region(int32 state, ...).
    States: 0 unstarted, 1 in progress, 2 completed, 3 rewards claimed.
    Returns {quest id: state name} (the detail is in parse_quest_progress)."""
    return {qid: q["state"] for qid, q in parse_quest_progress(r).items()}


def _parse_goal(g: Reader):
    """Goals/ActiveGoal.cs WriteTo: double progress, bool complete, bool active."""
    return {"progress": g.double(), "complete": g.bool(), "active": g.bool()}


def _parse_task(t: Reader):
    """Entities/Quests/ActiveQuestTask.cs WriteTo:
    goal count, (string id, region goal) each, bool visible, bool costs met,
    bool condition goals confirmed (saves from 0.11.5 on), int32 state."""
    goals = {}
    for _ in range(t.int32()):
        gid = t.string()
        goals[gid] = safe(lambda reg=t.region(): _parse_goal(reg), None)
    visible = t.bool()
    costs_met = t.bool()
    # Older saves don't have the 'confirmed' flag: 1 bool + 4-byte state left vs just the state
    confirmed = t.bool() if t.end - t.i >= 5 else False
    state = STEP_STATES.get(t.int32(), "Unknown")
    return {"goals": goals, "visible": visible, "costs_met": costs_met,
            "conditions_confirmed": confirmed, "state": state}


def _parse_step(s: Reader):
    """Entities/Quests/ActiveQuestStep.cs WriteTo:
    task count, (string id, region task) each, bool visible, int32 state."""
    tasks = {}
    for _ in range(s.int32()):
        tid = s.string()
        tasks[tid] = safe(lambda reg=s.region(): _parse_task(reg), None)
    return {"tasks": tasks, "visible": s.bool(), "state": STEP_STATES.get(s.int32(), "Unknown")}


def parse_quest_progress(r: Reader):
    """Full quest progress. ActiveQuest.cs WriteTo:
    int32 state, step count, (string step id, region step) each.
    Returns {quest id: {"state": ..., "steps": {step id: {...}}}}.
    A quest that fails to decode still keeps its state."""
    out = {}
    for _ in range(r.int32()):
        qid = r.id()
        reg = r.region()
        state = QUEST_STATES.get(reg.int32(), "Unknown")
        steps = {}
        try:
            for _ in range(reg.int32()):
                sid = reg.string()
                steps[sid] = _parse_step(reg.region())
        except Exception:
            pass                      # keep whatever decoded before the problem
        out[qid] = {"state": state, "steps": steps}
    return out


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


def _level_from_table(xp, xp_for_level, cap):
    """Level for an XP amount using one of the game's XP tables."""
    level = 1
    while level < cap and xp_for_level(level + 1) <= xp:
        level += 1
    return level


def technique_xp_for_level(level):
    """Components/Experience/AgilityTechniqueExperienceTable.cs"""
    if level < 1:
        return 0.0
    c = 2 ** (1 / 3.25)
    return math.floor(1 / 6 * (level ** 2 - level + 600 * ((2 ** (level / 3.25) - c) / (c - 1))))


def journal_xp_for_level(level):
    """Entities/Hunting/HuntingAnimalExperienceTable.cs"""
    if level <= 1:
        return 0.0
    c = 2 ** (1 / 7)
    return math.floor(1 / 12 * (level ** 2 - level + 100 * ((2 ** (level / 3.5) - c) / (c - 1))))


def parse_techniques(r: Reader):
    """Entities/Agility/AgilityTechniquesComponent.cs: count, then
    (technique id, region holding its XP as a double). Level cap 40."""
    out = {}
    for _ in range(r.int32()):
        tech = r.id()
        reg = r.region()
        xp = reg.double()
        out[tech] = {"xp": xp, "level": _level_from_table(xp, technique_xp_for_level, 40)}
    return out


def parse_hunting_journal(r: Reader):
    """Entities/Hunting/HuntingJournalComponent.cs + HuntingAnimalJournalEntry.cs:
    count, then (animal id, region: discovered bool, XP double, ...). Cap 25."""
    out = {}
    for _ in range(r.int32()):
        animal = r.id()
        reg = r.region()
        discovered = reg.bool()
        xp = reg.double()
        out[animal] = {"discovered": discovered, "xp": xp,
                       "level": _level_from_table(xp, journal_xp_for_level, 25)}
    return out


def _find_regions(r: Reader, ids):
    """Find '<game id> + region' pairs inside a block without reading the
    parts before them (the start of an action's save holds shared timer
    data we don't need). Each found region is checked to fit inside the
    block, so a stray match can't throw anything off."""
    found = {}
    blob = r.b[r.i:r.end]
    for gid in ids:
        name = ("MelvorBase:" + gid).encode()
        marker = bytes([len(name)]) + name
        start = 0
        while True:
            at = blob.find(marker, start)
            if at < 0:
                break
            after = r.i + at + len(marker)
            if after + 4 <= r.end:
                length = struct.unpack_from("<i", r.b, after)[0]
                if 0 <= length <= r.end - after - 4:
                    found[gid] = Reader(r.b, after + 4, after + 4 + length)
                    break
            start = at + 1
    return found


def parse_agility_shortcuts(r: Reader):
    """Entities/Agility/ActiveAgilityCoursePath.cs -> ActiveAgilityObstacle.cs.
    Each obstacle is saved as its id followed by a 1-byte region holding
    'shortcut built' (true/false). We look for exactly that shape, which
    avoids reading the shared timer data at the start of the block.
    Returns the set of obstacle ids with a shortcut built."""
    built = set()
    blob = r.b[r.i:r.end]
    for m in re.finditer(rb"MelvorBase:(\w+)", blob):
        if blob[m.start() - 1] != len(m.group(0)):
            continue                                     # not a length-prefixed id
        after = m.end()
        if after + 5 <= len(blob) and blob[after:after + 4] == b"\x01\x00\x00\x00" and blob[after + 4] in (0, 1):
            if blob[after + 4] == 1:
                built.add(m.group(1).decode())
    return built


def parse_hunting_animals(r: Reader, animal_ids):
    """Entities/Hunting/ActiveHuntingAnimal.cs: your chosen trap, bait and
    trapless settings for each animal."""
    out = {}
    for animal, reg in _find_regions(r, animal_ids).items():
        reg.int32(); reg.int32(); reg.int32()            # tracks, step, required steps
        trap = reg.id() if reg.bool() else None
        reg.bool()                                       # species rolled
        if reg.bool():
            reg.id()                                     # current species
        reg.int32()                                      # state
        use_bait = reg.bool()
        reg.int32(); reg.bool(); reg.int32()             # survey fails, bait used, trap fails
        trapless = reg.bool()
        out[animal] = {"trap": trap, "bait": use_bait, "trapless": trapless}
    return out


PLOT_STATES = {0: "Locked", 1: "Empty", 2: "Growing", 3: "Grown", 4: "Regrowing", 5: "ProvidingBonus"}


def parse_farm_plots(r: Reader):
    """Entities/Farming/FarmingPassiveComponent.cs WriteTo ends with
    count, then (plot id, region) per plot. Each region is
    ActiveFarmingPlot.WriteTo: watered, autoPlant, autoHarvest, autoCompost,
    autoWater (bools), then has-selected-recipe + id, has-selected-compost
    + id, has-current-compost + id, then the state as int32 (PlotState).
    The parts before the plot list (base component, category, timer queue)
    vary in size, so we find the list by scanning for plot entries whose
    region starts with five real bools. Returns {plot id: {...}}."""
    b, end = r.b, r.end
    out = {}
    i = r.i
    while i < end - 6:
        n = b[i]
        if 11 < n < 0x80 and b[i + 1:i + 12] == b"MelvorBase:" and i + 1 + n + 4 <= end:
            name = b[i + 1:i + 1 + n].decode("utf-8", "replace")
            length = int.from_bytes(b[i + 1 + n:i + 5 + n], "little", signed=True)
            start = i + 5 + n
            if 9 <= length <= 4096 and start + length <= end and all(x in (0, 1) for x in b[start:start + 5]):
                try:
                    sub = Reader(b, start, start + length)
                    flags = [sub.bool() for _ in range(5)]
                    recipe = sub.id() if sub.bool() else None
                    chosen_compost = sub.id() if sub.bool() else None
                    compost = sub.id() if sub.bool() else None
                    state = PLOT_STATES.get(sub.int32(), "Unknown")
                    out[name.split(":", 1)[1]] = {"state": state, "watered": flags[0], "recipe": recipe,
                                                  "compost": compost or chosen_compost}
                    i = start + length
                    continue
                except Exception:  # noqa: BLE001 - not a plot entry after all
                    pass
        i += 1
    return out


def parse_ranch(r: Reader):
    """Entities/Ranching: RanchingPassiveComponent.cs -> ActiveRanchingLand.cs
    -> ActiveRanchingEnclosure.cs -> ActiveRanchingAnimal.cs.

    Each land is saved as its id + a region: bought (bool), has enclosure
    (bool), then the enclosure id + region:
      breed timer (21 bytes), maintenance (double),
      animal count, then per animal: id + region:
        sick, hunger, safety, satisfaction, wants pets, pet count, variant,
        treats [(eaten today, treat id)], minutes of life left,
        minutes until grown, minutes until it wants petting
      auto-buy list, a timer, enclosure upgrades."""
    lands = []
    for land, reg in _find_regions(r, [f"Land{i}" for i in range(1, 16)]).items():
        entry = {"land": land, "bought": reg.bool(), "enclosure": None, "maintenance": None,
                 "animals": [], "upgrades": []}
        if reg.bool():
            entry["enclosure"] = reg.id()
            enc = reg.region()
            enc.bool(); enc.int32(); enc.int32(); enc.int32(); enc.int64()   # breed timer (21 bytes)
            entry["maintenance"] = enc.double()
            for _ in range(enc.int32()):
                animal = enc.id()
                a = enc.region()
                rec = {"animal": animal, "sick": a.bool(), "hunger": a.double(), "safety": a.double(),
                       "satisfaction": a.double(), "wants_pets": a.bool(), "pet_count": a.int32(),
                       "variant": a.id(), "treats": {}}
                for _ in range(a.int32()):
                    eaten = a.bool()
                    rec["treats"][a.id()] = eaten
                rec["life_min_left"] = a.double()
                rec["grow_min_left"] = a.double()
                rec["pet_min_left"] = a.double()
                entry["animals"].append(rec)
            try:
                for _ in range(enc.int32()):
                    enc.id()                                     # auto-buy list
                enc.bool(); enc.int32(); enc.int32(); enc.int32(); enc.int64()   # timer (21 bytes)
                entry["upgrades"] = [enc.id() for _ in range(enc.int32())]
            except Exception:  # noqa: BLE001 - upgrades are a nice-to-have
                pass
        lands.append(entry)
    lands.sort(key=lambda x: int(x["land"][4:]))
    return lands


def parse_slayer_tasks(r: Reader):
    """Components/SlayerTasks: SlayerTasksComponent.cs -> ActiveSlayerMaster.cs.
    count, then per master: id + region:
      has task (bool) [+ enemy id], task length, progress, extended, auto slayer,
      block slots: count, then (slot name + region: unlocked, has block [+ enemy])"""
    out = {}
    for _ in range(r.int32()):
        master = r.id()
        reg = r.region()
        task = reg.id() if reg.bool() else None
        rec = {"task": task, "length": reg.int32(), "progress": reg.int32(),
               "extended": reg.bool(), "auto": reg.bool(), "blocked": []}
        try:
            for _ in range(reg.int32()):
                reg.string()
                slot = reg.region()
                slot.bool()
                if slot.bool():
                    rec["blocked"].append(slot.id())
        except Exception:  # noqa: BLE001 - blocks are a nice-to-have
            pass
        out[master] = rec
    return out


def _raw_chunk(reg, name: str):
    """Find one named chunk inside a module's bytes without walking every chunk
    before it (mid-fight, the Combat module has live fight data that doesn't
    split into chunks cleanly). Returns the chunk's bytes or None."""
    blob = bytes(reg.b[reg.i:reg.end])
    key = bytes([len(name)]) + name.encode()
    i = blob.find(key)
    if i < 0:
        return None
    i += len(key)
    size = int.from_bytes(blob[i:i + 4], "little")
    return blob[i + 4:i + 4 + size]


def parse_current_activity(modules) -> dict:
    """What you were doing when you saved.

    Each skill module has an "Action" chunk whose FIRST byte is 1 for the one
    skill that's running (checked on three saves: Mining, Astrology, Combat).
    The ids that follow name what it's doing: the rock, recipe, constellation...
    (planner code matches them to an action of that skill).
    Combat: the "Areas" chunk holds the area and then the enemy you're fighting.

    Returns {"skill": "Mining", "ids": [ids in order]} or
            {"skill": "Combat", "area": id, "enemy": id} or {} if idle."""
    for name, reg in modules.items():
        act = _raw_chunk(reg, "Action")
        if not act or act[0] != 1:
            continue
        if name == "Combat":
            areas = _raw_chunk(reg, "Areas") or b""
            ids = [m.decode() for m in re.findall(rb"MelvorBase:([A-Za-z0-9_]+)", areas)]
            return {"skill": "Combat", "area": ids[0] if ids else None, "enemy": ids[1] if len(ids) > 1 else None}
        ids = [m.decode() for m in re.findall(rb"MelvorBase:([A-Za-z0-9_]+)", act)]
        return {"skill": name, "ids": ids}
    return {}


def parse_prayers(modules):
    """Your prayers, from the Combat module's "Prayer" chunk
    (Components/Prayers/PrayerComponent.cs and ActivePrayerSlot.cs WriteTo):
      slot count, then per slot: slot id + a block holding
        selected?  (bool) [+ prayer id]
        activated? (bool) [+ state int32 + prayer id]
      (state 0 Inactive / 1 Unbuffered / 2 Buffered: whether it's draining
       right now. "Activated" means you switched it on.)
      then the selected slot type, favourites, hidden prayers, two flags, and
      the prayer loadouts: count, then loadout id + block(count, (slot, prayer)...).
    Returns {"on": [prayer ids switched on], "selected": {slot: prayer},
             "loadouts": {"Loadout1": [prayer ids]}}."""
    reg = modules.get("Combat")
    raw = _raw_chunk(reg, "Prayer") if reg else None
    out = {"on": [], "selected": {}, "loadouts": {}}
    if not raw:
        return out
    r = Reader(raw)
    for _ in range(r.int32()):
        slot = r.id()
        blk = r.region()
        if blk.bool():
            out["selected"][slot] = blk.id()
        if blk.bool():
            blk.int32()                                   # state, see above
            out["on"].append(blk.id())
    if r.bool():                                          # selected slot type
        r.id()
    for _ in range(r.int32()):                            # favourite prayers
        r.id()
    for _ in range(r.int32()):                            # hidden prayers
        r.id()
    r.bool()                                              # show hidden
    r.bool()                                              # hide locked
    for _ in range(r.int32()):                            # prayer loadouts
        lid = r.id()
        blk = r.region()
        prayers = []
        for _ in range(blk.int32()):
            blk.id()                                      # which prayer slot
            prayers.append(blk.id())
        out["loadouts"][lid] = prayers
    return out


def parse_stances(modules):
    """The attack stance you last picked for each weapon type, and for each
    combat loadout (Components/Characters/PlayerComponent.cs WriteTo):
      count, (weapon type id, stance id)... then count, (loadout id, stance id)...
    It sits after the player's other combat data, which has no fixed size, so
    this looks for the two lists by shape: a count, that many id pairs, then a
    second count whose pairs all start with "Loadout".
    Returns {"by_weapon_type": {"Scimitar": "Slash", ...}, "by_loadout": {"Loadout1": "Offensive"}}."""
    reg = modules.get("Combat")
    out = {"by_weapon_type": {}, "by_loadout": {}}
    if not reg:
        return out
    blob = bytes(reg.b[reg.i:reg.end])
    tag = b"MelvorBase:"
    for m in re.finditer(re.escape(tag), blob):
        start = m.start() - 5                             # int32 count + length byte before the first id
        if start < 0:
            continue
        try:
            r = Reader(blob, start)
            n = r.int32()
            if not 1 <= n <= 60:
                continue
            types = {}
            for _ in range(n):
                a, b = r.string(), r.string()
                if not (a.startswith("MelvorBase:") and b.startswith("MelvorBase:")):
                    raise ValueError
                types[a.split(":", 1)[1]] = b.split(":", 1)[1]
            n2 = r.int32()
            if not 0 <= n2 <= 20:
                continue
            loads = {}
            for _ in range(n2):
                a, b = r.string(), r.string()
                if not a.startswith("MelvorBase:Loadout"):
                    raise ValueError
                loads[a.split(":", 1)[1]] = b.split(":", 1)[1]
            if n2 == 0 and any(k.startswith("Loadout") for k in types):
                continue                                  # that was the loadout list itself
            out = {"by_weapon_type": types, "by_loadout": loads}
            break
        except Exception:  # noqa: BLE001 - not this spot, keep looking
            continue
    return out


def parse_combat_food(modules):
    """The food equipped for combat (e.g. 'Lobster'), or None."""
    reg = modules.get("Combat")
    food = _raw_chunk(reg, "Food") if reg else None
    if not food or not food[0]:
        return None
    m = re.search(rb"MelvorBase:([A-Za-z0-9_]+)", food)
    return m.group(1).decode() if m else None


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
               "astrology": {}, "shop": {}, "quests": {}, "quest_progress": {}, "equipment": {},
               "bank": {}, "wallet": {}, "value_stats": {}, "item_stats": {},
               "techniques": {}, "agility_shortcuts": set(), "hunting_journal": {},
               "hunting_settings": {}, "ranch": [], "slayer": {}, "farm_plots": {}, "errors": safe.errors}

    # What you were doing when you saved. Read first: walking a module's chunks
    # below moves its reader to the end, after which its bytes look empty.
    profile["activity"] = safe(lambda: parse_current_activity(modules), {})
    # Equipped combat food: the Combat module's "Food" chunk is a flag + the food's id
    profile["combat_food"] = safe(lambda: parse_combat_food(modules), None)
    # Prayers switched on, and the stance picked for each weapon type
    profile["prayers"] = safe(lambda: parse_prayers(modules), {"on": [], "selected": {}, "loadouts": {}})
    profile["stances"] = safe(lambda: parse_stances(modules), {"by_weapon_type": {}, "by_loadout": {}})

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
        if name == "Farming" and "Passive" in parts:
            profile["farm_plots"] = safe(lambda p=parts: parse_farm_plots(p["Passive"]), {})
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
            progress = safe(lambda p=parts: parse_quest_progress(p["Quests"]), {})
            profile["quests"] = {q: v["state"] for q, v in progress.items()}
            profile["quest_progress"] = progress
        if name == "Combat" and "Equipment" in parts:
            profile["equipment"] = safe(lambda p=parts: parse_equipment(p["Equipment"]), {})
        if name == "Agility":
            if "Techniques" in parts:
                profile["techniques"] = safe(lambda p=parts: parse_techniques(p["Techniques"]), {})
            if "Action" in parts:
                profile["agility_shortcuts"] = safe(
                    lambda p=parts: parse_agility_shortcuts(p["Action"]), set())
        if name == "Hunting":
            if "Journal" in parts:
                profile["hunting_journal"] = safe(lambda p=parts: parse_hunting_journal(p["Journal"]), {})
            if "Action" in parts:
                profile["hunting_settings"] = safe(
                    lambda p=parts: parse_hunting_animals(p["Action"], list(profile["hunting_journal"])), {})
        if name == "Slayer" and "Tasks" in parts:
            profile["slayer"] = safe(lambda p=parts: parse_slayer_tasks(p["Tasks"]), {})
        if name == "Ranching" and "Passive" in parts:
            profile["ranch"] = safe(lambda p=parts: parse_ranch(p["Passive"]), [])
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
