"""
About - credits, the unofficial notice, how the numbers are worked out,
and what isn't covered yet.
"""
import streamlit as st

from common import setup_page, sidebar_status, game_data, query

setup_page("About", "ℹ️")
gd, _ = game_data()
st.title("About")

st.markdown(f"""
**Melvor Idle 2 Planner** is a free, unofficial fan tool. It is not made by, endorsed by
or connected to **Games by Malcs** or **Jagex**. *Melvor Idle* is a trademark of
Games by Malcs Pty Ltd, and all game data belongs to them. Go play the game:
it's great.

**Game data version:** {gd.version}

### How the numbers work
- Every rate comes from the game's own data and formulas: action times, XP, drop chances,
  and how bonuses stack. Bonuses of the same type add together, then apply once.
- **Base rates** = no bonuses, 100% success. **Your rates** = your levels, Astrology nodes,
  shop upgrades, toolbelt gear and potions, equipment, pets and Mastery Guild rank.
- **Agility**: each obstacle's chance comes from your technique level. A fail sends you back to
  the start, so the lap time counts every restart. Shortcuts you've built count as instant.
- **Ranching** (Ranch planner page): every hour each animal gives XP and products x happiness and eats.
  Rates are averaged over its life (child stage at half rate, bonus variants, price spread over its life).
- **Combat** (Combat page): the game's accuracy, max hit, protection and combat triangle formulas.
  The gear optimiser only picks gear you own and can wear; enemies' normal attacks set the danger rating.
- **Hunting**: one "action" is one catch (survey, track, trap). Your journal level for each
  animal, your best trap in the bank and your bait are all counted.
- GP values use the bank's sell prices: items made minus items used, plus any coins.
- Your save is read in memory for your session only. It's never stored or shared.

### Not covered yet
- Combat extras: enemies' special attacks and effects, Slayer tasks, dungeons, food and death risk
- Bonuses that only apply in certain situations (listed on each action, not added in)
- Random Astrology events

### Icons
The icons here are placeholders. Real game art will only be used with permission
from Games by Malcs.

### Source code
Built by Alscar. Source on [GitHub](https://github.com/AlscarB/melvor2-planner).
""")

history = query("SELECT version, loaded_at FROM data_version ORDER BY loaded_at DESC")
if not history.empty:
    with st.expander("Data load history"):
        st.dataframe(history, hide_index=True)

sidebar_status()
