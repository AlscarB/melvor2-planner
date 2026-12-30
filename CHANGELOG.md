# Changelog

<!--
How to add an entry (the site's Changelog page reads this file):

## 2026-12-21                      <- a date heading (newest at the top)
### New: Short title               <- one entry. Start with New, Improved, Fixed or Game data
- What changed, in plain words     <- dot points under it
- Another point

Categories: New, Improved, Fixed, Game data, Note (announcements, shown with 📢). For a Game data entry, put the
game version in the title (e.g. "Game data: 0.11.9-alpha.6") and the page
links it to Patch notes. Anything inside these arrows is ignored.
-->

## 2026-12-30
### Improved: Enemy effects now counted in combat
- Debuffs enemies put on you (Blinded, Exposed, Slowed, Mind Drain, Starblight and so on) and buffs they give themselves (Haste, Evasive, Guarded, Vanished...) change your kill speed and the damage you take for the share of the fight they're on
- Effects that build up over a fight (Rage, Quicksand, Off Balance...), damage at the end of your turns, reflected damage and enemies healing from the damage they do are counted too
- Effects that apply when an attack is used (not just when it hits) were being missed completely, damage over time and stuns included. About 50 enemies buff themselves this way
- Click an enemy on the Combat page to see its effects and how much of a fight each one is on. Enemies marked † went from 36 to 1

## 2026-12-29
### Improved: Your stance and prayers come from your save
- The planner reads the prayers you have switched on and the stance you picked for each kind of weapon, instead of guessing your weapon's first stance and no prayers
- The Combat page's stance and prayer boxes start on them (you can still change them), and the gear optimiser, Best enemies, drop times in the Database and Item finder, and the combat "How it works" pictures all use them

### Fixed: "Too risky" ratings on fights you can do
- Auto-eat is always on, so you can only die from one hit bigger than your HP at your eating point. The rating now checks exactly that (plus whether you have food), instead of flagging any fight where you'd eat a lot. Bog Bloomer and Mangrove Mantis are now "Needs food" on a save that farms them fine

## 2026-12-27
### Improved: Item pictures in loadouts
- The Equipment Loadout panel on each skill page shows what's in each slot as its picture, with the game's empty-slot outline for empty ones
- The slot details and the "Swap in what you own" list show the items' pictures too
- The Loadouts page has a picture of each skill and of the best upgrade to get

## 2026-12-26
### Fixed: Bone Arrows and other Slayer ammo no longer listed as craftable
- The game data has Beastcrafting recipes for Bone, Dragon Bone, Black Fang and Spectre arrows and bolts, but no skill shows them in-game (they're only in the Slayer shop and enemy drops for now). The planner was recommending them. Recipes the game doesn't show anywhere are now left out, and come back by themselves if a future update adds them to a skill

### New: Agility techniques, fastest route to 40
- A Techniques box on the Agility page: time to 40 for each technique, what its bonus does, how many of your obstacles already get it, and the Agility level whose new course would cut the time most
- Fastest route: pick a technique and a target level to see which course to run at each level and for how long. It reruns every course at each technique level with your bonuses, so it knows when a harder course takes over (or when another ground's course trains it faster at a quarter rate)
- New "How it works" picture: where a lap's technique XP goes, and how success drops below an obstacle's difficulty
- New guide entry: Agility techniques

### Fixed: Agility success wording
- Obstacles are 100% once your technique level is ABOVE their difficulty (at exactly the difficulty it's 97.5%). The Agility picture said "at least"

### Fixed: Your armour now breaks like it does in the game
- Your armour only counts until an enemy lands a hit of at least twice your armour. Then it's gone until the next enemy spawns. The planner used to count it on every hit, which made armour set bonuses (Meteorite, Refined Meteorite, Ironsteel) look far better against strong enemies than they are
- Damage taken, food per hour, danger ratings and the best-gear finder on the Combat page all use this now

## 2026-12-25
### Note: Merry Christmas!
- Thanks to everyone using the planner, sending feedback and putting up with the odd broken page while it grew this year
- Two days ago it got proper game art, level unlocks, drop-time numbers and a pile of "How it works" pictures. Hope they save you a few wiki tabs
- Enjoy the break, and good luck with those pet rolls. Remember, you're never "due" one 🎄

### Fixed: Level unlocks now lists everything
- Unlocks in other skills now show up: trapless hunting under Strength, Ranching animals under Mining, Thieving targets and distractions under Agility, and more
- New things on the list: locations, whole skills opening up (Agility needs Cooking 15), Astrology nodes, imbuements, item upgrades, equipment and prayer slots, Slayer masters, Ranching enclosures and land, Agility courses and techniques, Firemaking bonfires and the levels quests ask for
- "Either one" requirements now read right: Terra needs Mining 8 or Strength 8, not both. The ✓ / 🔒 column knows this too

### New: 📢 notice button
- A 📢 button at the top of the sidebar. If the site restarts or errors for a moment, it's most likely an update going out

## 2026-12-24
### New: Combat and pet "How it works" pictures
- **Hit chance**: your accuracy against the enemy's evasion, as a hit/miss split, with attacks per kill
- **Damage per hit**: min to max hit, crits, resistance and armour, ending in your average hit and hits to kill
- **Auto Eat**: where you eat on your HP bar against the enemy's biggest hit, so you can see if one hit can kill you before you eat, plus food per hour
- **Ammo and Rune Preservation**: 100 attacks, and how long your stack lasts
- **Pet chance**: your odds by now on a curve, and the XP for a 50% or 90% chance
- Each uses your saved gear and bonuses against an enemy you pick (starts on the one you're fighting). On the Combat and Pets pages under "How it works", and in Find by effect

### Fixed: Auto Eat bonuses
- Auto Eat Threshold and Efficiency from Astrology and the like weren't counted. Efficiency now changes how much each food heals, so food per hour on the Combat page is lower for anyone with it

### Fixed: Fishing special items
- Special items (caskets, bait boxes, coral...) now work like the game: they're tried rarest first and only the first that hits counts, Second Special Item Chance gives another roll after a hit, and Doubling Chance doubles them. Before, each was counted on its own, the second roll was missed and they were never doubled

### New: Seven more "How it works" pictures
- **Thieving**: stealth against perception, fails, stuns and Stun Avoidance, and stages with Skip Stage
- **Mining**: the chance the ore comes on hit 1, 2, 3..., and why it's guaranteed by the last
- **Steps and Skip Step** (Smithing, Crafting, Fletching, Runecrafting, Beastcrafting)
- **Cooking**: cook against burn, with Preservation and Preservation on Fail (now on the Cooking page too)
- **Agility**: every obstacle's success chance along the course, with fails and restarts per lap
- **Hunting tracking**: the three survey tries (the third is sure) and Skip Tracking Step
- **Fishing special items**: the rarest-first roll and Second Special Item Chance
- Each skill page now shows its own picture first, with Doubling and Preservation after

### New: More "How it works" pictures
- **Doubling Chance** and **Preservation Chance**: what they do to 100 actions, items per hour and how far a stack goes
- **Woodcutting**: tree health against Instant Cut, Weak Spot and Double Damage, and the hits per tree that gives
- **Hunting traps**: the chance of catching on attempt 1, 2, 3..., with the bonus after each miss, reattempts and traps used
- Each skill page has a "How it works" section with the pictures for that skill, the Effects view shows one for any effect it explains, and a new Guide topic has them all
- A "Save picture (PNG)" button under each one saves the whole explanation (title, diagram, results and the sum) as one image, ready to share

### Fixed: Fishing with Priority Angler and Junk Reroll
- Fishing rates now roll catches the way the game does: with the Skilled Angler rank, anything that isn't your priority fish (junk included) gets a second attempt, and Junk Reroll Chance gives every normal attempt another chance at a fish. Before, both were ignored
- If your save has Skilled Angler, the planner assumes you've set the most valuable fish in each spot as priority. GP per hour goes up; XP doesn't change (every catch gives the same XP)

### New: "How it works" picture for Priority Angler
- A chance tree for any fishing spot, filled in from your save, with sliders to try other numbers: on the Fishing page, on the Effects view for Junk Reroll Chance and Fish Chance, and in a new Guide topic

### New: Level unlocks
- A new Level unlocks page (under Planners): pick a skill and see everything its levels unlock, like RuneScape's skill guides: gear, actions, prayers, spells, shop upgrades, toolbelt items, farming plots, combat areas and dungeons
- Things that need more than one level (e.g. Ranged 50 and Strength 40) show under every skill they need, with the others listed
- With your save: what you've unlocked, what's coming up in your next 3 unlock levels, and how long until then at your best XP/hr
- Every skill page and the Combat page have a "What levelling unlocks" link, and each skill's list has its own link (e.g. /unlocks?skill=Defence)

### New: Upgrade payback times
- The Shop upgrades page can now recommend for GP as well as XP: each upgrade is added to your save and your rates re-run, then its cost (GP plus items at their sell price) is divided by the GP/hr it adds
- A "Buy this next" card for the quickest payback you can get, a table of every upgrade that adds GP, and a "Pays back in" column in the full list
- Upgrades that don't change your best money method, or are paid in tokens, are folded away at the bottom

### New: Open or sell?
- A new Containers view on the Database page: every chest, geode, nest, survey find, gift, Agility reward box and shop pack, with its average value opened against its sale price, and whether to open or sell it
- Click one to see what's inside, with each item's chance, amount and how much of the value it makes up
- With your save: how many you have, what they're worth, and how much more you get by opening the right ones
- Shop packs show their price, and how much GP of contents you get per token

### New: Find by effect
- A new Effects view on the Database page: pick an effect like "Rune Preservation Chance", "Auto Eat Threshold" or "XP Gained" and see every source of it, biggest first
- Covers toolbelt items, gear (bonuses and stats), shop upgrades, Astrology nodes, Mastery Guild ranks, pets, prayers, set bonuses and food, about 9,000 in all
- With your save, it shows which ones are already working for you and which items you own; filter by skill, by kind of source, or to only what you don't have yet
- Effects come up in the search box too, and every effect has its own link you can share

## 2026-12-23
### New: Game art switch (off for now)
- The site can show the game's own pictures: item and action icons, monsters, pets, shop upgrades, skill icons in the sidebar and page titles, and the NPCs you meet in each quest
- One switch turns it on or off for the whole site (ICON_MODE), and anything without a picture keeps its stand-in badge
- It stays on the stand-in icons until Games by Malcs says the art can be used

### New: Hunt for a target
- On the Hunting page: pick an animal, the item you want and how many, and see the catches, traps, bait and time it takes on average and for 9 in 10 players, with how many traps you have and how many you're short
- Points out when the trapless version of an animal gets it with no traps (and whether it's quicker)
- Items from Hunting get a "Caught from" table on their Database page, and pinned rare skill items show their time on Home

### New: How long until a drop
- Drop tables now show how many kills a rare drop takes on average, and (with your save) how long that is at your kill speed, plus when half and 9 in 10 players have it
- On an item's Database page, compare every monster that drops it by time, not just chance
- "Still waiting for it?": type your kills so far to see how unlucky you are and how long to the next milestone
- The Combat page's "Drops for" table uses the gear you've picked there, and pinned items show their drop time on Home

### New: Official patch notes on the Patch notes page
- A new "What the devs said" view: short summaries of each official update (launch, v0.11.7, v0.11.8, v0.11.9), with what changes in the planner listed first and a link to the full notes
- The data comparison now also lists updates where no game data changed, instead of leaving them out

### Game data: 0.11.9-alpha.7
- Loaded the new version. Its game data is identical to alpha.6: this was a hotfix that only changed the game's code
- The Guide is now marked as checked against alpha.7

### Improved: Skill pages load first, and Hunting is much faster
- The page and the skill list show straight away, and the Equipment Loadout panel fills in when its search is done
- Hunting rates are worked out about 8x faster, so its loadout panel takes a few seconds instead of over 20 (pages that plan with Hunting, like Levelling path, speed up too)

### New: 📌 To-do list
- Pin items and monsters (Database), level goals (a skill's Level to box), shop upgrades and pets, and they show on Home with live progress
- Items: found yet and the quickest way to get one · Monsters: kills and kills/hr · Level goals: XP and time to go · Shop upgrades: what you still need, or ready to buy · Pets: your odds and time to a 50% chance
- Pins are kept in your browser like your save, so they're still there next visit

### New: Home dashboard
- With a save loaded, Home shows what you were doing when you saved: skilling (XP/hr, GP/hr, time to next level, how long your ingredients last) or combat (kills/hr, GP/hr, XP/hr, how long your food lasts, Slayer task progress and time left)
- Account at a glance: total level and XP, Completion %, collection, shop upgrades bought and how many you can buy now, pets, closest Mastery Guild rank, most trained skill
- Next level-ups: the skills closest to their next level, with the method; click to open the skill
- Press Ctrl+K anywhere to jump to search

### Fixed: Food uses what you have equipped
- Combat now reads your equipped food from the save (e.g. your Lobsters), instead of picking your single strongest food even if you only had a few
- With nothing equipped, it uses the food stack that heals the most in total

### New: Best in slot
- The gear optimiser can pick from gear you own, any gear you can wear now, or the best in the game at any level
- Gear you don't own yet is marked 🛒 with where to get it (bank upgrade, which skill makes it, who drops it); click it to open its Database page
- Only gear you can actually get is suggested

### Fixed: Optimiser taking off gear that doesn't hurt
- When two options score the same (e.g. an amulet whose bonus doesn't change your max hit), it now keeps what you're wearing instead of suggesting you take it off

### New: Database
- Every monster and item in the game, under More → Database, each with its own link (e.g. /database?monster=Hobgolbin)
- Monsters: stats, special attacks, areas, dungeons and Slayer Masters, every drop with its chance per kill ("1 in 22") and average GP per kill, and how the fight goes with your gear
- Items: type, sell price, gear stats, which monsters and chests drop it (with drops per hour for you), and what uses it (recipes and shop purchases), or a note that it's safe to sell
- Search now opens monsters and items here, with buttons on to Combat and the Item finder

### Improved: Money making explains itself
- New "Where the GP comes from" column: how much is GP dropped or paid straight to you, and how much is items you'd sell (and which ones)
- Click a row for the full breakdown: every drop or product per hour, its sell price, its share, and the costs (ingredients, shop tools, food)
- Chests count at the average value of what's inside, and the breakdown says so
- Combat and dungeons now take off the food you'd eat, the same as the Combat page's Net GP/hr

### New: Your save is remembered
- Load your save once and it's still there next time: the planner loads it automatically when you come back
- The copy is kept in your own browser's storage, never on the server, and stays until you load a newer save or press Forget my save
- The sidebar shows the date of the save you're using, so you know when it's time to load a fresh one
- Untick "Remember my save on this browser" on a shared computer

## 2026-12-22
### New: Search
- One search box at the top of the sidebar on every page (and a big one on Home)
- Finds skills, planner pages, items, enemies, skill actions, quests, pets, shop purchases and guide topics, even with typos ("oak lg", "gold quiv")
- Jumps straight there: items open in the Item finder, enemies on Combat's Best enemies tab, quests open on their detail, guide topics on the right page

## 2026-12-21
### New: Guide
- 10 plain-English topics on how the game works: Getting started, Offline and AFK, Combat basics, Ammo and runes, Slayer, Mastery Guilds, Prayer, Pets, Completion Log and Shop upgrades
- Every rule is checked against the game code (version 0.11.9-alpha.6) and matches what the planner uses
- Each topic has its own link, e.g. /guide?topic=slayer, plus a search box
- "How this works" links on the Combat, Prayer, Pets, Shop upgrades, Progress and Levelling path (AFK) pages

### Improved: Slayer
- Keep or reroll advice for your current tasks, worked out from the reroll cost and your long-run rate
- Best blocks for each master (too risky enemies first, then the slowest), with how long the block cost takes to pay back
- Pick what to optimise for: Slayer coins, Slayer XP or guild points
- Masters compared by their long-run rate with rerolls: a master whose tasks are mostly too risky shows as not worth it yet

### Fixed: Slayer averages
- Master rates are now total over many tasks / total time, so slow tasks count for more (they take longer). Before, one fast enemy could make a master look better than it is

### New: Combat Mastery Guild progress
- Best enemies can rank by Guild pts/hr: how fast a fight completes your unfinished Attack, Strength, Defence, Ranged, Magic, Hitpoints, Prayer and Slayer guild tasks
- Each enemy shows the guild task it finishes next, and every task it moves with your saved progress
- Closest combat guild tasks: the quickest task to finish and which enemy to fight for it
- Slayer enemy lists show Guild pts/hr too (on-task tasks count there)
- Guild task names now say which stance they need (e.g. "in Block stance")

### New: Gear optimiser goals
- Balanced (the default): most XP over your whole session, so it won't pick arrows or runes that run out in minutes
- Most profit, Best AFK (most XP from one offline run, up to 24h), plus the old Most XP and Least damage taken
- Shows what runs out first (ammo, runes or food) and how long your setup lasts
- "Why not the fastest gear?" explains each trade-off, e.g. +16% XP/hr but lasts 2m instead of 11m

### New: Ammo and rune costs for Ranged and Magic
- Best enemies shows the ammo or runes you use per hour, how long your bank supply lasts, and Net GP/hr (loot minus ammo, runes and food)
- Counts every saving chance from the game: gear, Gold Quiver, potions and Astrology, plus staff and wand rune discounts
- Compare spells: every spell you can cast with XP/hr, runes per hour and how long your runes last
- The gear optimiser shows what its pick uses up and how long that lasts

### Fixed: Boomerangs in the gear optimiser
- Thrown weapons are their own ammo, so the optimiser now tries them instead of skipping them

## 2026-12-20
### New: Progress
- The game's Completion Log worked out from your save: the overall % and all six categories, with the same totals as the game
- Skill Levels with time to your next level, Mastery Guilds with your closest unfinished tasks, Items grouped by where they come from, Monsters by area, Quests and Pets
- Fastest % gains: what raises your overall % most per hour, plus shop items you've never had and quests you can work on
- Still missing items list: click one to open it in the Item finder

### Fixed: Loadout panel jumping
- Clicking a slot only redraws the panel, so the page no longer flickers or shifts

### New: Shop upgrades
- Every upgrade you haven't bought, with what it really does to your best XP/hr and GP/hr
- A shopping list: how many of each item (Iron Bars and all) you need to buy them all, and how long to make them
- Recommended: what you can buy now, the best value next, and what to skip for now

### New: Skill loadouts
- A floating Equipment Loadout panel on every skill page, laid out like the game's
- Slots with a green border mean you own something better; click a slot for the best you own and the best you could get
- Potions and other used-up items show their cost per hour and whether they're worth it
- Try it: every page uses the suggested loadout until you switch back
- A Loadouts page with every skill's swaps in one place

### New: Pets page
- Every pet with its bonus, whether you've found it, and your chance so far from your XP
- Hours to a 50% and 90% chance at your best XP rate, quickest first
- The 11 Master pets (8× rarer, no bonus yet) listed separately

### New: Bank upgrades that make money
- On the Money making page: upgrades where what you get sells for more than what goes in
- How many your bank can do now, the GP that makes, and how close you are on the rest

### New: Changelog
- This page: every site update, newest first, with filters by type
- The Home page shows the latest update

### Fixed: Shop items the game hides
- Cowhide and the Green, Blue, Red and Black Dragonhide are still in the game files but hidden in the shop, so the planner no longer suggests buying them

### Fixed: Shop items you can't buy yet
- Shop items now check their requirements (Mastery Guild ranks, levels, earlier purchases, quests) before any page suggests them
- The Item finder says what's missing, e.g. "Guild: Skilled Hunter"

### Improved: AFK plan colours
- What a session uses is shown in red and what it banks in green

### New: AFK plan
- A second view on the Levelling path page for sessions you set and leave (overnight, at work)
- Each session is one action; processing runs until the session ends or your materials run out
- Sessions are picked by also checking what they set up for the next one, so gather → process chains form
- Every session explains why it was picked, what it uses and what it banks

### New: Levelling path
- The order to train skills in for the most levels per hour
- Looks a few levels ahead so it doesn't skip a skill that's about to unlock a faster action
- Counts the time to gather ingredients, and the XP the gathering skills get
- Goals: hours you have, a total level, or every skill to at least a level
- Optional combat skills, background Farming and Ranch levels, and key unlocks along the way

## 2026-12-19
### New: Prayer page
- Best ways to get Prayer points: enemies, Thieving, Hunting and blessed logs, ranked per hour
- Your bank, cheapest per point first, so you keep the valuable items
- How long your points last against an enemy, including its own bone drops
- Prayer XP per hour and per point for every prayer you have

### New: A page per skill
- Every skill has its own page and web address (e.g. /fishing) with your level, XP bar and time to the next level
- A Level to box: hours to reach a target level
- Skill rates became All skills: one row per skill, side by side
- Cooking planner renamed to Cooking

### Improved: Melvor-style layout
- Page links moved to a top bar; the left sidebar is now a skill list with levels and XP bars, like the game
- Skill rates split into the game's own areas and categories
- Start here box on Home, a Feedback page, and phone layouts checked
- Farm plot counts, watering, compost and flowers read from your save

### New: Money making
- Skill actions, enemies, dungeons and crafting chains ranked by GP per active hour
- Actions that use up limited items (Sightings Logs, Lockpicks) listed separately with how long your stock lasts
- Passive income from farming, the Grain Mill and your ranch, plus your best combo total

## Before 19 Dec 2026
### New: Patch notes
- Compares two game versions field by field and shows what changed, with an "Affects me" filter

### Improved: More bonuses counted
- Woodcutting instant cut, weak spot and double damage; Farming pests and disease; Thieving stun avoidance, stage skips and same-area steals; Mining stone and essence; situational combat bonuses

### New: Quests page
- Quest status and step progress from your save, how to do each task, rewards and what each quest unlocks

### New: Item finder
- Every way to get an item, and how long it takes to make from scratch

### New: Cooking planner
- Burn chance, XP per ingredient, cooking what's in your bank, and a levelling route

### New: Combat
- Gear optimiser from your bank, best enemies for XP and GP with a danger rating, prayers, Slayer and dungeons

### New: Ranch planner
- Animals compared per enclosure, plus your ranch's output and upkeep

### New: The website
- Skill rates, action detail, Astrology advisor, Agility and Hunting, all using your save's levels and bonuses
