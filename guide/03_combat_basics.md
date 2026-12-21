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
- **Damage:** a random amount between your min hit and max hit, x1.5 on a critical hit, then reduced by the enemy's **resistance** (capped at 70%) and **armour** (taken off each hit).
- **Max hit (Melee and Ranged)** grows with your Strength or Ranged level and your strength bonus. **Magic** uses the spell's max hit, your magic damage bonus and your Magic level.
- **Darkness:** some areas are dark. Each point of darkness you don't cancel with light takes 5% off **both** your accuracy and your evasion.
- **Respawn:** there's a 3 second wait between enemies, which the planner counts in kills per hour.

### What this means for you
The Combat page labels every enemy by danger for your setup:
- **Safe:** its max hit is under 30% of your HP, and you'd lose less than 2x your HP per hour.
- **Needs food:** its max hit is under 60% of your HP, and you'd lose less than 30x your HP per hour.
- **Too risky:** anything worse. It can nearly one-shot you, or you'd eat through your food very fast.

Enemy special attacks and effects (poison, stuns and so on) aren't in the maths yet, so treat Needs food as a guide, not a promise.
