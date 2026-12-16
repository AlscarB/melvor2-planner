"""
report.py - print your personal rates from a save file (a text preview of
what the website will show). Reads the game data from the database.

Usage (PowerShell, project folder, venv active):
    python -m planner.report "C:\\path\\to\\save.sav"                 # top 5 per skill
    python -m planner.report "C:\\path\\to\\save.sav" Astrology       # one skill
    python -m planner.report "C:\\path\\to\\save.sav" Astrology Ko    # one action, with every bonus listed
"""
import sys

from planner.db import connect
from planner.gamedata import load_gamedata
from planner.save_reader import read_save
from planner import bonus_engine as be


def main(save_path, skill=None, action_name=None):
    gd = load_gamedata(connect())
    profile = read_save(save_path)
    rows = be.personal_rates(gd, profile, only_skill=skill)
    print(f"Game data version {gd.version}\n")

    # One action in detail: show every bonus that went into it
    if action_name:
        match = [r for r in rows if r["name"].lower() == action_name.lower()]
        if not match:
            sys.exit(f"No action called '{action_name}' in {skill}")
        r = match[0]
        print(f"{r['name']} ({r['skill']}, level {r['level_req']})")
        print(f"  XP/hr: {r['base_xp_hr']:,} base -> {r['xp_hr']:,} yours")
        print(f"  GP/hr: {r['base_gp_hr']:,} base -> {r['gp_hr']:,} yours")
        if r["note"]:
            print(f"  {r['note']}")
        for k, v in r["extra"].items():
            print(f"  {k}: {v:,}")
        print("\n  Bonuses counted:")
        for stat, value, label in r["bonuses_used"]:
            print(f"    {stat:30} {value:+.3f}   from {label}")
        if r["bonuses_skipped"]:
            print("\n  Bonuses NOT counted yet:")
            for stat, label, why in r["bonuses_skipped"]:
                print(f"    {stat:30} from {label} ({why})")
        return

    # Mastery Guild ranks first, since they feed into everything
    skills = [skill] if skill else sorted({r["skill"] for r in rows})
    print(f"{'Skill':14}{'Guild rank (estimated)':30}{'Points':>12}  Unchecked tasks")
    for s in skills:
        rank, pts, total, unknown = be.guild_rank(gd, profile, s)
        if rank:
            print(f"{s:14}{rank['name']:30}{pts:>5}/{total:<6}  {unknown}")

    # Best XP you can do right now, per skill
    for s in skills:
        mine = sorted([r for r in rows if r["skill"] == s and r["can_do"]], key=lambda r: -r["xp_hr"])
        if not mine:
            continue
        print(f"\n== {s}: fastest XP you can do now ==")
        print(f"  {'Action':32}{'Base XP/hr':>12}{'Your XP/hr':>12}{'Your GP/hr':>12}  Success")
        for r in mine[:5 if not skill else 15]:
            print(f"  {r['name'][:31]:32}{r['base_xp_hr']:>12,}{r['xp_hr']:>12,}{r['gp_hr']:>12,}  {r['success_chance']:.0%}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(*sys.argv[1:4])
