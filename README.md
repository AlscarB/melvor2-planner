# Melvor Idle 2 Planner

A free fan-made guide and calculator for **Melvor Idle 2** (Early Access).
It answers questions like:

- What's the fastest XP for each skill at my level?
- What makes the most GP per hour, and what's the cheapest XP per GP spent?
- Where can I get item X?
- Which Astrology nodes help the skills I'm training?

> **Unofficial.** Not made by, endorsed by or connected to Games by Malcs or
> Jagex. Melvor Idle is a trademark of Games by Malcs Pty Ltd. All game data
> belongs to Games by Malcs.

## How it works

```
Your PC (only when the game updates)                    Online (always)
-----------------------------------                     ---------------
Game extract --> load_gamedata.py --> TiDB Cloud DB <-- Streamlit app
(MelvorBase.json)                     (MySQL)             (reads only)
```

- `app/` is the website (Streamlit): `Home.py` is the router (top bar + skill list slot), the pages are in `app/views/`, and `skill_page.py` draws every skill's own page. (Not `pages/`: Streamlit auto-loads that folder, which clashes with the router.)
- `loader/load_gamedata.py` reads the game's data file and fills the database.
- `sql/schema.sql` holds the tables and `sql/views.sql` holds the saved queries.
- `planner/` is the shared code the loader and the website both use:
  - `mechanics.py`: rate maths for each skill, copied from the game's own code
  - `save_reader.py`: reads a `.sav` file (levels, bank, toolbelt, Astrology, shop, quests, guild tasks,
    Agility techniques and shortcuts, Hunting journal, your ranch)
  - `bonus_engine.py`: works out which bonuses you have and your real rates
  - `gamedata.py`: loads the game data back out of the database
  - `combat.py`: combat maths (accuracy, max hit, resistance...), gear optimiser, enemy and prayer rankings
  - `report.py`: prints your rates as text (`python -m planner.report save.sav`)
  - `synthetic.py`: combines Agility courses/paths/obstacles, Hunting animals/traps and Ranching animals/enclosures into one record each
  - `icons.py`: stand-in icons (no game art)

**This repo never contains files from the game.** To run the loader yourself,
extract your own copy (steps below).

## Status

| Area | Status |
|---|---|
| Items, shop, quests, Astrology nodes | Loaded |
| Base rates: every skilling skill | Done |
| Your rates from a save: Astrology nodes, shop upgrades, toolbelt, gear, pets, Mastery Guild rank | Done (batch 2) |
| Cooking and Thieving success from your level | Done (batch 2) |
| Bonuses that only apply in certain situations | Listed, not applied yet |
| Agility (laps with restarts, technique levels, shortcuts) and Hunting (survey, track, trap, journal levels) | Done (batch 4) |
| Ranch planner: animals compared per full enclosure, your ranch's output, food and upkeep from the save | Done (batch 5) |
| Combat: gear optimiser (from your bank), best enemies for XP/GP with danger rating, prayer ranking | Done (batch 6) |
| Combat extras: special attacks and effects, food per hour, Slayer masters and tasks, dungeons | Done (batch 7) |
| Cooking planner: categories and subcategories, burn chance, XP per ingredient, cooking from your bank, levelling route | Done (batch 8) |
| Item finder: every source (skills, enemies, dungeons, chests, shop, quests) and make-it-from-scratch chains; Grain Mill; no reboot needed after code pushes | Done (batch 9) |
| Quests page: status, step/task progress from the save, how-to and time left per task, rewards and unlocks; quest-complete requirements now checked | Done (batch 10) |
| Missing bonuses: Woodcutting instant cut / weak spot / double damage, Farming pests and disease, Thieving stun avoidance / stage skip / same-area steals, Mining stone and essence, situational combat bonuses (Slayer task, area, style, stance, prayer, spell) | Done (batch 11a) |
| Patch notes page: snapshot of the game data per version, field-by-field changes (lists matched by content, visual-only fields ignored), Affects me filter; Farming setup box (watering, compost, flowers) | Done (batch 11b) |
| Money making page: skill actions, enemies, dungeons and full crafting chains ranked by GP per active hour; actions that use up a limited toolbelt item (Sightings Logs, Lockpicks) split out with how long your stock lasts; passive income (farming per plot, grain mill, ranch); best combo total | Done (batch 12) |
| Melvor-style look: top page bar, skill list sidebar with levels and XP bars, skill rates split into the game's areas/categories, Start here, Feedback page, phone layout checked; farm plots and setup read from the save | Done (batch 13) |
| A page per skill (own web address, e.g. /fishing) with a game-style header, time to next level and a Level to box; Skill rates became All skills; roomier skill list with levels on the right | Done (batch 14) |
| Prayer page: best ways to get Prayer points (enemies, Thieving, Hunting, blessed logs), your bank cheapest-first, how long your points last (net of the enemy's drops) and Prayer XP per hour / per point | Done (batch 15) |
| Levelling path page: the order to train skills for the most levels per hour (greedy with a look-ahead for unlocks), counting time to gather ingredients, three goal types, optional combat skills, background Farming/Ranch levels and key unlocks | Done (batch 16) |
| AFK plan on the Levelling path page: sessions you set and leave (one action each, capped at the offline limit), picked with a two-session look-ahead so gather → process chains form, with a plain-English "why" per session | Done (batch 17) |
| Website (Streamlit): rates, action detail, item sources, Astrology advisor | Done (batch 3) |

## Setup (Windows, PowerShell)

1. **Extract the game data** with [GDRE Tools](https://github.com/GDRETools/gdsdecomp)
   from `Melvor2.exe` into a folder such as `E:\Tools\MelvorExtract`.
2. **Create the environment:**
   ```powershell
   cd path\to\melvor2-planner
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Add the database settings:** copy `.env.example` to `.env` and fill it in.
4. **Load the data:**
   ```powershell
   python loader\load_gamedata.py "E:\Tools\MelvorExtract"
   ```

After a game patch, re-extract and run step 4 again. Past versions are kept
in `action_history` for the patch tracker.

## Run the website locally

```powershell
streamlit run app\Home.py
```

It opens in your browser and reads the database from your `.env`.

## Deploy (Streamlit Community Cloud)

1. Push to GitHub.
2. On share.streamlit.io: **Create app**, pick this repo, branch `main`,
   main file path `app/Home.py`.
3. Under **Advanced settings > Secrets**, paste the contents of
   `.streamlit/secrets.toml.example` with your real TiDB details.
4. Deploy. After a game patch, re-run the loader on your PC; the website picks
   up the new data on its next restart (or use **Reboot app**).
5. Code changes: just push. The site notices changed `planner/` files and
   reloads them itself (see `_refresh_planner` in `app/common.py`). Only
   changes to `requirements.txt` or the secrets still need a reboot.
