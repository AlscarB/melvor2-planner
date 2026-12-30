"""
About - credits, the unofficial notice, how the numbers are worked out,
and what isn't covered yet.
"""
import streamlit as st

from common import setup_page, sidebar_status, game_data, query, art_on, ART_CREDIT

setup_page("About", "ℹ️")
gd, _ = game_data()
st.title("About")

ART_TEXT = (ART_CREDIT + " All game artwork belongs to its owners."
            if art_on() else
            "The icons here are placeholders. Real game art will only be used with permission from Games by Malcs.")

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
- **Money making**: GP per hour you're actively playing. Crafting chains include the time to
  gather every ingredient yourself. Farming, the grain mill and the ranch are passive (per hour
  of real time) and stack on top.
- Your save is read in memory for your session only, and never stored on or sent to the server. If you tick **Remember my save**, a copy stays in your own browser's storage until you load a newer one or press Forget.

### Not covered yet
- A few enemy effects (marked † on the Combat page, which says which). Effects that last a few turns or build up are counted as averages over a fight, so one unlucky fight can go worse
- The cost of food eaten in combat (Money making shows damage taken per hour instead)
- How many farming plots you've bought (set them on the Money making page)
- Random Astrology and Firemaking events

### Icons
{ART_TEXT}

### Source code
Built by Alscar. Source on [GitHub](https://github.com/AlscarB/melvor2-planner).
""")

history = query("SELECT version, loaded_at FROM data_version ORDER BY loaded_at DESC")
if not history.empty:
    with st.expander("Data load history"):
        st.dataframe(history, hide_index=True)

sidebar_status()
