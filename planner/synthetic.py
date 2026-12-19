"""
synthetic.py - build one "recipe" per Agility path and per Hunting animal.

Most skills keep everything about an action in one game object (a tree, an
ore, a recipe). Agility and Hunting spread it over several:

  Agility: course -> its paths -> each path's obstacles (+ technique bonuses)
  Hunting: animal -> its location, compatible traps, rare species,
           journal level bonuses

The loader calls these once and saves the combined record as the action's
raw_json, so mechanics.py and the website get everything in one place.
"""
from planner.mechanics import strip


def _bonus_list(templates):
    """Game modifier templates -> [(stat name, value)].
    Only keeps simple ones (no special condition), which is all these use."""
    out = []
    for b in templates or []:
        if b.get("Condition"):
            continue
        out.append((b["Stat"]["Name"], b["Value"]))
    return out


def _name(display):
    """DisplayName is sometimes a plain string, sometimes {'Singular': ...}."""
    if isinstance(display, dict):
        return display.get("Singular") or next(iter(display.values()))
    return display


def agility_paths(objects):
    """One record per course path. Id = the path's Id (unique in the game).

    Requirements = the course's own requirements + its location's."""
    paths = {p["Id"]: p for p in objects.get("AgilityCoursePath", [])}
    obstacles = {o["Id"]: o for o in objects.get("AgilityObstacle", [])}
    locations = {loc["Id"]: loc for loc in objects.get("AgilityLocation", [])}
    tech_bonus = {t["Id"]: _bonus_list(t.get("DifficultyMetBonuses"))
                  for t in objects.get("AgilityTechnique", [])}
    out = []
    for course in objects.get("AgilityCourse", []):
        loc = locations.get(strip(course.get("Location")), {})
        multi = len(course["Paths"]) > 1
        for pid in course["Paths"]:
            path = paths[strip(pid)]
            obs = [obstacles[strip(o)] for o in path["Obstacles"]]
            # "Climb 3 (Advanced)" when a course has two paths, else just the course
            label = course["DisplayName"]
            if multi:
                label += " (" + path["DisplayName"].replace(" Path", "") + ")"
            out.append({
                "Id": path["Id"],
                "DisplayName": label,
                "Category": course.get("Location"),
                "LocationName": _name(loc.get("DisplayName")) or strip(course.get("Location")),
                "CourseId": course["Id"],
                "Course": {k: course.get(k) for k in ("Id", "DisplayName", "EntryCost", "CompletionRewards",
                                                      "TimedCompletionRewards", "GivesTechniqueXP", "Description")},
                "Path": path,
                "Obstacles": obs,
                "TechniqueBonuses": tech_bonus,
                "Media": course.get("Media"),
                "Requirements": (course.get("Requirements") or []) + (loc.get("Requirements") or []),
                "DisplayRequirements": (course.get("DisplayRequirements") or []) + (loc.get("DisplayRequirements") or []),
            })
    return out


def hunting_animals(objects):
    """One record per animal, plus a second 'trapless' record for animals
    that allow it (needs extra levels, no trap used up, own bonuses)."""
    locations = {loc["Id"]: loc for loc in objects.get("HuntingLocation", [])}
    species = {s["Id"]: s for s in objects.get("HuntingAnimalSpecies", [])}
    journal = [{"UnlockLevel": j["UnlockLevel"], "Bonuses": _bonus_list(j.get("JournalModifierTemplate"))}
               for j in objects.get("HuntingJournalBonus", [])]
    # Traps are items with a HuntingTrap capability, in the game's item order
    # (cheapest first; the game auto-picks from the END of the list)
    traps_by_type = {}
    for it in objects.get("Item", []):
        cap = (it.get("Capabilities") or {}).get("MelvorBase:HuntingTrap")
        if cap:
            traps_by_type.setdefault(strip(cap["TrapType"]), []).append({
                "Id": it["Id"], "Name": _name(it.get("DisplayName")),
                "TrapBonuses": _bonus_list(cap.get("TrapBonuses")),
                "FailBonuses": _bonus_list(cap.get("FailBonuses")),
            })
    out = []
    for a in objects.get("HuntingAnimal", []):
        loc = locations.get(strip(a.get("Location")), {})
        rec = dict(a)
        rec.update({
            "Category": a.get("Location"),
            "Location": {k: loc.get(k) for k in ("Id", "DisplayName", "BaseSurveyInterval")},
            "LocationId": strip(a.get("Location")),
            "Tool": a.get("Tool"),
            "TrapType": a.get("TrapType"),
            "Traps": traps_by_type.get(strip(a.get("TrapType")), []),
            "JournalBonuses": journal,
            "BaitBonuses": _bonus_list(a.get("BaitModifierTemplate")),
            "TraplessBonuses": _bonus_list(a.get("TraplessBonuses")),
            "RareSpecies": [{"Id": strip(w["Species"]), "Weight": w["Weight"],
                             "ExtraProducts": species.get(strip(w["Species"]), {}).get("ExtraProducts") or []}
                            for w in a.get("RareSpecies") or []],
            "Requirements": (a.get("Requirements") or []) + (loc.get("Requirements") or []),
            "IsTrapless": False,
        })
        out.append(rec)
        if a.get("EnableTrapless"):
            t = dict(rec)
            t["Id"] = a["Id"] + "Trapless"
            t["AnimalId"] = a["Id"]
            t["DisplayName"] = f"{_name(a['DisplayName'])} (trapless)"
            t["IsTrapless"] = True
            t["Requirements"] = rec["Requirements"] + (a.get("TraplessRequirements") or [])
            out.append(t)
    return out


def ranching_animals(objects):
    """One record per Ranching animal, with everything the maths needs:
    its child stage bonuses, the adult variants it can roll (with their
    weights and bonuses) and every enclosure that can hold it."""
    variants = {v["Id"]: v for v in objects.get("RanchingAnimalVariant", [])}
    enclosures = objects.get("RanchingEnclosure", [])
    out = []
    for a in objects.get("RanchingAnimal", []):
        child = variants.get(strip(a.get("BaseVariant")), {})
        rec = dict(a)
        rec["DisplayName"] = _name(a.get("DisplayName"))
        rec["ChildBonuses"] = _bonus_list(child.get("SelfBonuses"))
        rec["VariantData"] = [{"Id": strip(w["Variant"]), "Weight": w["Weight"],
                               "Name": _name(variants.get(strip(w["Variant"]), {}).get("DisplayName")),
                               "Bonuses": _bonus_list(variants.get(strip(w["Variant"]), {}).get("SelfBonuses")),
                               "HasRequirements": bool(variants.get(strip(w["Variant"]), {}).get("Requirements"))}
                              for w in a.get("Variants") or []]
        rec["Enclosures"] = [{"Id": e["Id"], "Name": _name(e.get("DisplayName")), "Limit": e["AnimalLimit"],
                              "Animals": [strip(x) for x in e.get("Animals", [])],
                              "Requirements": e.get("Requirements") or [], "Costs": e.get("Costs") or {}}
                             for e in enclosures if a["Id"] in [strip(x) for x in e.get("Animals", [])]]
        out.append(rec)
    return out


def farming_recipes(objects):
    """Farming recipes with their pest and disease values worked out
    (FarmingActionStats.cs GetPestValue / GetDiseaseValue):
      value = recipe adjuster + its category's adjuster, or 0 if the
              category doesn't attract pests / disease (Flowers, Compost...).
    Stored as _Pest / _Disease on each recipe for mechanics.farming."""
    cats = {c["Id"]: c for c in objects.get("FarmingCategory", [])}
    out = []
    for r in objects.get("FarmingRecipe", []):
        c = cats.get(strip(r.get("Category") or ""), {})
        r = dict(r)
        r["_Pest"] = (r.get("PestValueAdjuster") or 0) + (c.get("PestValueAdjuster") or 0) \
            if c.get("AttractsPests") else 0
        r["_Disease"] = (r.get("DiseaseValueAdjuster") or 0) + (c.get("DiseaseValueAdjuster") or 0) \
            if c.get("AttractsDisease") else 0
        # Per-plot extras (FarmingCategory): watering gives these bonuses, compost allowed or not
        r["_CanWater"] = bool(c.get("CanWater"))
        r["_Watering"] = [(b["Stat"]["Name"], b["Value"]) for b in c.get("WateringModifierTemplate") or []]
        r["_CanCompost"] = bool(c.get("CanCompost"))
        out.append(r)
    return out


def farming_setup(objects):
    """The plot-level things the Farming setup box lets you pick:
      Compost  items with a Compost capability (bonus while it's in the plot)
      Flowers  recipes with BonusesWhenGrown (bonus to all plots once grown)
    {"Compost": {item: {"name", "bonuses": [(stat, value)]}}, "Flowers": {...}}"""
    def name(o):
        d = o.get("DisplayName")
        return d if isinstance(d, str) else (d or {}).get("Text") or o["Id"]
    compost, flowers = {}, {}
    for it in objects.get("Item", []):
        cap = (it.get("Capabilities") or {}).get("MelvorBase:Compost")
        if cap:
            compost[it["Id"]] = {"name": name(it), "bonuses": [(b["Stat"]["Name"], b["Value"])
                                                               for b in cap.get("CompostModifierTemplate") or []]}
    for r in objects.get("FarmingRecipe", []):
        bw = r.get("BonusesWhenGrown") or {}
        bon = [(b["Stat"]["Name"], b["Value"]) for b in (bw.get("Component") or []) + (bw.get("Global") or [])
               if "Stat" in b]
        if bon:
            flowers[r["Id"]] = {"name": name(r), "bonuses": bon}
    return {"Id": "all", "Compost": compost, "Flowers": flowers}
