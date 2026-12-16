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

- `loader/load_gamedata.py` reads the game's data file and fills the database.
- `loader/mechanics.py` turns each recipe into base rates. Each function says
  which game source file its maths came from.
- `sql/schema.sql` holds the tables and `sql/views.sql` holds the saved queries.
- `tools/read_save.py` reads a `.sav` file (skills and GP for now).
- `tools/placeholder_icons.py` makes stand-in icons (no game art).

**This repo never contains files from the game.** To run the loader yourself,
extract your own copy (steps below).

## Status (batch 1)

| Area | Status |
|---|---|
| Items, shop, quests, Astrology nodes | Loaded |
| Base rates: Woodcutting, Mining, Fishing, Firemaking, Cooking, Smithing, Crafting, Fletching, Runecrafting, Beastcrafting, Farming, Thieving, Astrology | Done |
| Herblore, Hunting, Ranching, Agility | Inputs and outputs loaded, rates coming |
| Bonuses (mastery, Astrology, gear, potions) | Batch 2 |
| Combat and enemy drops | Later batch |
| Website | Batch 3 |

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
