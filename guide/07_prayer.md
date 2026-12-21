---
title: Prayer
icon: 🙏
keywords: prayer, points, bury, bones, prayer xp, blessed logs, prayers, cost
pages: Prayer=views/13_Prayer.py
---

### In short
You get **Prayer points** by burying items (like bones) and burning blessed logs. Prayers use points every attack turn while they're on. You get **Prayer XP** from hits that do damage while a prayer is on.

### How it works
- **Burying:** points per item = item points x (1 + % bonus) + flat bonus, rounded down. The only bonus right now is **Prayer Mastery Guild rank 4: +25%**.
- **Blessed logs:** burning them with Firemaking also gives Prayer points.
- **Using points:** each prayer costs its points every turn. Defensive prayers use them on the **enemy's** turn, offensive ones on **yours**.
- **Prayer XP:** every hit that does damage while any prayer is on gives the square root of (3 + 0.2 x damage x total cost of your active prayers).

### What this means for you
- Because XP grows with the **square root** of cost, cheap prayers give the most XP per point, and expensive ones give more XP per hour.
- Some enemies drop enough buryable items to pay for the prayers you use fighting them. The **Prayer** page shows this as *Net with its drops*.
- The Prayer page also shows the best ways to get points per hour, and how long your points last with the prayers you pick.
