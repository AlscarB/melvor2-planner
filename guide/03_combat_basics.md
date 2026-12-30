---
title: Combat basics
icon: ⚔️
keywords: combat, accuracy, evasion, hit chance, damage, max hit, armour, resistance, danger, food, darkness, respawn
pages: Combat=views/7_Combat.py
---

### In short
Whether you hit depends on **your accuracy against its evasion**. How hard you hit depends on your **max hit**, then the enemy's resistance and armour take some off. The planner works all of this out from the game's own formulas, for your gear and levels.

### How it works
- **Accuracy and evasion** both grow with your levels and your gear's bonuses: (levels + 9) x (gear bonus + 64).
- **Hit chance:** if your accuracy is higher than its evasion, hit chance = 1 - evasion / (2 x accuracy). If it's lower, hit chance = accuracy / (2 x evasion). So equal numbers give a 50% hit chance.
- **Damage:** a random amount between your min hit and max hit, x1.5 on a critical hit, then reduced by the enemy's **resistance** (capped at 70%) and **armour** (taken off each hit until one hit breaks it).
- **Max hit (Melee and Ranged)** grows with your Strength or Ranged level and your strength bonus. **Magic** uses the spell's max hit, your magic damage bonus and your Magic level.
- **Darkness:** some areas are dark. Each point of darkness you don't cancel with light takes 5% off **both** your accuracy and your evasion.
- **Respawn:** there's a 3 second wait between enemies, which the planner counts in kills per hour.

### What this means for you
The Combat page labels every enemy by danger for your setup:
- **Safe:** its max hit is under 30% of your HP, and you'd lose less than 2x your HP per hour.
- **Needs food:** its biggest hit can't kill you through auto-eat, and you have food in your bank. The food columns show how much you'd eat an hour and how long your stack lasts.
- **Too risky:** one hit (or one turn's hits) can take you from just above your eating point to 0 before you eat, or you'd need food and have none.

Why that test: **auto-eat is always on.** Any hit that leaves you at or below your eating point (25% of your max HP, more with Auto Eat Threshold bonuses) makes you eat back up to full. So the only way to die is a hit bigger than your HP at that point. Raising Auto Eat Threshold or your max HP turns "Too risky" fights into "Needs food" ones.

The planner uses the stance you picked in the game for your weapon type and the prayers you have switched on, both read from your save. Enemy effects that last a few turns (like Blinded, Exposed or Haste), build up (like Rage or Quicksand), or hurt you at the end of your turns are counted as **averages over one fight**: how much of the fight each one is on, or how many stacks it has on average. Click an enemy on the Combat page to see them. A few are still left out (marked †), and one unlucky fight can go worse than the average, so treat Needs food as a guide, not a promise.
