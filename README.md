# Melvor Idle 2 Planner

**Live site: [melvor2-planner.streamlit.app](https://melvor2-planner.streamlit.app)**

A free, fan-made planner and calculator for **Melvor Idle 2** (Steam Early Access). Load your save and every
page works out rates and plans for *your* account: your levels, gear, bank, upgrades and bonuses.

> **Unofficial.** Not made by, endorsed by or connected to Games by Malcs or Jagex. Melvor Idle is a trademark
> of Games by Malcs Pty Ltd, and all game data belongs to Games by Malcs. This repo never contains files from
> the game. Icons are stand-ins until permission to use the game's art is given.

## What it does

| Page | What you get |
|---|---|
| **Skill pages** | Every action ranked by fastest XP, best GP or cheapest XP per GP, split into the game's own areas, with time to your next level |
| **Money making** | Every way to make GP ranked at your rates (skills, combat, dungeons, full crafting chains), with a breakdown of where each figure comes from |
| **Levelling path** | The order to train for the most levels per hour, plus an **AFK plan** that chains overnight sessions ("gather this tonight so you can craft that tomorrow") |
| **Combat** | Gear optimiser with goals (most XP over a session, profit, best AFK), ammo and rune use, best enemies, Mastery Guild progress per hour, Slayer reroll and block advice |
| **Item finder** | Every source of an item, and how long it takes to make from scratch |
| **Progress** | The game's Completion Log worked out from your save, and what raises it fastest |
| **Planners** | Prayer points, pets, skill loadouts, shop upgrades and their total shopping list, Astrology, Ranching, Cooking |
| **Guide** | Plain-English explanations of the game's rules, each checked against the game code |

Also: global search, a changelog, and a patch notes page that compares game data between versions.

## How it works

```
On my PC (only when the game updates)                   Online (always)
-------------------------------------                   ---------------
Game files --> loader/load_gamedata.py --> TiDB Cloud <-- Streamlit website
(extracted)    (reads, cleans, loads)      (MySQL)        (reads only)
```

- **Data pipeline:** the loader reads the game's data file and loads items, skill actions, enemies, shop
  purchases, quests and more into a MySQL-compatible cloud database (TiDB). Each game version is kept as a
  snapshot, so the patch notes page can show what changed field by field.
- **Game rules from the source:** rate maths (action times, success chances, combat accuracy and damage, drop
  tables, Slayer rewards, offline limits...) follows the game's own code, so the planner's numbers match the
  game's.
- **Save reader:** `planner/save_reader.py` reads the game's binary save file (levels, bank, gear, toolbelt,
  Astrology, shop, quests, Mastery Guild progress, Slayer tasks, statistics) without changing it.
- **Privacy:** a visitor's save is read in their own session and never stored on the server. If they choose,
  a copy is kept in their own browser's storage so it loads automatically next visit.

### Code layout

- `app/`: the website. `Home.py` is the router, pages are in `app/views/`, `skill_page.py` draws every skill's
  page, `browser_save.py` remembers the save in the visitor's browser.
- `planner/`: shared logic used by the loader and the website, e.g. `bonus_engine.py` (your real rates),
  `combat.py` (combat maths and gear optimiser), `sources.py` (item sources and crafting chains),
  `money.py`, `levelling.py`, `afk.py`, `slayer_plan.py`, `progress.py`.
- `loader/`: `load_gamedata.py` fills the database from an extract.
- `sql/`: `schema.sql` (tables) and `views.sql` (saved queries).
- `guide/`: the Guide pages, as plain Markdown files.
- `tools/`: read-only checks against an extract.

## Tech

Python · Streamlit · SQL (MySQL / TiDB Cloud) · PyMySQL · pandas · Altair

## Run it yourself (Windows, PowerShell)

1. **Extract the game data** with [GDRE Tools](https://github.com/GDRETools/gdsdecomp) from your own copy of
   `Melvor2.exe`, into a folder such as `E:\Tools\MelvorExtract`.
2. **Create the environment:**
   ```powershell
   cd path\to\melvor2-planner
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Add the database settings:** copy `env.example` to `.env` and fill it in.
4. **Load the data:**
   ```powershell
   python loader\load_gamedata.py "E:\Tools\MelvorExtract"
   ```
5. **Run the website:**
   ```powershell
   streamlit run app\Home.py
   ```

After a game patch, re-extract and run step 4 again.

### Game art (optional)

The site uses stand-in icons by default. To use the game's own pictures (only with permission from
Games by Malcs):

```powershell
pip install pillow
python loader\build_icons.py "E:\Tools\MelvorExtract"
```

then set `ICON_MODE=game` in `.env` (locally) or `ICON_MODE = "game"` in the app's Secrets (live site).
The pictures go to `app/static/game/`, which is git-ignored until permission is confirmed.

### Deploying (Streamlit Community Cloud)

Create an app from this repo with main file `app/Home.py`, and paste your database details (see
`.streamlit/secrets.toml.example`) under **Advanced settings > Secrets**. Code changes deploy on push; new game
data is picked up after the loader runs.

## Feedback

Spotted a wrong number or have an idea? [Open an issue](https://github.com/AlscarB/melvor2-planner/issues).
See [CHANGELOG.md](CHANGELOG.md) for what's new.
