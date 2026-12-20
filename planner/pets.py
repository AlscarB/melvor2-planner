"""
pets.py - pet odds. From the game data (Pet.Trigger = ChancePerExperience):

    chance per XP gain = XP gained / ScaleFactor

ScaleFactor is 13,034,431 (the XP for level 99) for normal pets and
104,273,167 (8x rarer) for Master pets. Lots of small XP drops and a few big
ones add up to the same total chance, so the chance of having the pet after
X XP in that skill is

    P = 1 - e^(-X / ScaleFactor)

and the roll has no memory: a missing pet always needs ScaleFactor x ln 2
more XP for a 50% chance, and ScaleFactor x ln 10 for 90%, however much XP
you already have.
"""
import math


def odds(xp, scale):
    """Chance you'd have the pet by now, after this much XP in its skill."""
    return 1 - math.exp(-max(0.0, xp) / scale) if scale else 0.0


def xp_for_chance(p, scale):
    """More XP needed for a p chance from here (the roll has no memory)."""
    return -scale * math.log(1 - p)


def pet_rows(gd, profile, best_xp_hr):
    """One row per pet: name, skill, bonus text, found (True/False/None if no
    save), XP so far, odds by now, hours to 50% / 90% at your best rate.
    best_xp_hr = {skill: (xp per hour, how)}."""
    found = {}
    for skill, pets in ((profile or {}).get("pets") or {}).items():
        found.update(pets)
    skills = (profile or {}).get("skills", {})
    bonus = {}
    for b in gd.bonuses:
        if b["source_type"] == "pet":
            bonus.setdefault(b["source_id"], []).append(b)
    rows = []
    for pid, p in (gd.combat.get("Pet") or {}).items():
        scale = p.get("ScaleFactor")
        if p.get("Trigger") != "ChancePerExperience" or not scale:
            continue
        skill = p["Skill"]
        xp = (skills.get(skill) or {}).get("xp", 0) if profile else 0
        got = found.get(pid) if profile else None
        rate, how = best_xp_hr.get(skill, (None, None))
        need50, need90 = xp_for_chance(0.5, scale), xp_for_chance(0.9, scale)
        rows.append({
            "id": pid, "name": p.get("Name", pid), "skill": skill, "master": scale > 20_000_000,
            "bonus": bonus.get(pid, []), "found": got, "xp": xp, "odds": odds(xp, scale),
            "hrs50": need50 / rate if rate and not got else None,
            "hrs90": need90 / rate if rate and not got else None,
            "rate": rate, "how": how, "scale": scale,
        })
    return rows
