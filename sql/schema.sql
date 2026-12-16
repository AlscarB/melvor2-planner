-- =====================================================================
-- schema.sql - Melvor Idle 2 Planner database
--
-- Works on MySQL 8, MariaDB 10.6+ and TiDB Cloud (all MySQL-compatible).
--
-- HOW THE DATA FLOWS
--   Your PC:  game extract (MelvorBase.json)  --load_gamedata.py-->  this DB
--   Online:   Streamlit app  --reads-->  this DB  (never touches your PC)
--
-- NAMING
--   IDs are the game's own IDs with the "MelvorBase:" prefix removed,
--   e.g. item 'NormalLog', skill 'Woodcutting'.
--   Action IDs are '<RecipeType>:<Id>' so they stay unique across skills,
--   e.g. 'WoodcuttingRecipe:NormalTree'.
--
-- "CYCLE"
--   One cycle = the time it takes to earn ONE lot of base XP.
--   e.g. Woodcutting: a tree has 3 health and you hit once per second,
--   so a Normal Tree cycle is 3 hits = 3,000 ms, and gives 3 XP.
--   All numbers here are BASE values: no mastery, Astrology, gear or
--   potions yet. Those come in batch 2.
-- =====================================================================

-- Running this file again starts fresh. Child tables first so foreign
-- keys don't block the drops.
DROP TABLE IF EXISTS node_bonus;
DROP TABLE IF EXISTS astrology_node;
DROP TABLE IF EXISTS constellation;
DROP TABLE IF EXISTS quest_reward;
DROP TABLE IF EXISTS quest_step;
DROP TABLE IF EXISTS quest;
DROP TABLE IF EXISTS shop_cost;
DROP TABLE IF EXISTS shop_provides;
DROP TABLE IF EXISTS shop_purchase;
DROP TABLE IF EXISTS requirement;
DROP TABLE IF EXISTS action_output;
DROP TABLE IF EXISTS action_input;
DROP TABLE IF EXISTS action;
DROP TABLE IF EXISTS item;
DROP TABLE IF EXISTS skill;
DROP TABLE IF EXISTS data_version;
-- action_history is NOT dropped: it keeps every past game version so we
-- can build the patch diff tracker later.

-- ---------------------------------------------------------------------
-- Which game version is currently loaded (one row per load)
-- ---------------------------------------------------------------------
CREATE TABLE data_version (
    version      VARCHAR(40)  NOT NULL PRIMARY KEY,  -- e.g. '0.11.9-alpha.1'
    loaded_at    DATETIME     NOT NULL,
    item_count   INT          NOT NULL,
    action_count INT          NOT NULL
);

-- ---------------------------------------------------------------------
-- Skills
-- ---------------------------------------------------------------------
CREATE TABLE skill (
    skill_id        VARCHAR(40) NOT NULL PRIMARY KEY,  -- 'Woodcutting'
    name            VARCHAR(60) NOT NULL,
    skill_group     ENUM('Combat','Passive','Non-Combat') NOT NULL,
    -- TRUE once we've read the game code and know how its rates work.
    -- The app shows "rates coming soon" for skills where this is FALSE.
    rates_supported BOOLEAN     NOT NULL DEFAULT FALSE
);

-- ---------------------------------------------------------------------
-- Items
-- ---------------------------------------------------------------------
CREATE TABLE item (
    item_id     VARCHAR(80)  NOT NULL PRIMARY KEY,   -- 'NormalLog'
    name        VARCHAR(120) NOT NULL,               -- 'Normal Log'
    sell_gp     INT          NOT NULL DEFAULT 0,     -- what the bank pays
    icon_path   VARCHAR(255) NULL,                   -- game path, e.g. res://Assets/Items/NormalLog.png
    bank_tags   VARCHAR(500) NULL                    -- comma list: skills that make/use it
);

-- ---------------------------------------------------------------------
-- Actions: every trainable thing (cut a tree, smith a sword, steal...)
-- One table for all skills because every recipe type shares the same
-- core shape: skill, level, XP, time.
-- ---------------------------------------------------------------------
CREATE TABLE action (
    action_id        VARCHAR(120) NOT NULL PRIMARY KEY,   -- 'WoodcuttingRecipe:NormalTree'
    skill_id         VARCHAR(40)  NOT NULL,
    source_type      VARCHAR(40)  NOT NULL,               -- recipe type in the game data
    game_id          VARCHAR(80)  NOT NULL,               -- 'NormalTree'
    name             VARCHAR(120) NOT NULL,
    category         VARCHAR(80)  NULL,                   -- 'Trees', 'StoneGear'...
    level_req        INT          NOT NULL DEFAULT 1,
    base_xp          DECIMAL(12,3) NOT NULL,              -- XP per cycle
    base_interval_ms INT          NULL,                   -- the raw timer from game data
    cycle_ms         DECIMAL(14,2) NULL,                  -- time per cycle (see top of file); NULL = not modelled yet
    currency_gp_per_cycle DECIMAL(14,4) NOT NULL DEFAULT 0, -- expected GP picked up per cycle (e.g. Thieving coins)
    -- Some actions can fail. Base rates assume success; the app applies
    -- your level using these numbers.
    success_model    ENUM('none','cooking','thieving') NOT NULL DEFAULT 'none',
    difficulty       INT          NULL,    -- Cooking: Difficulty. Thieving: Perception.
    successes_per_cycle INT       NOT NULL DEFAULT 1,     -- Thieving: stages needed for the XP
    mechanic_note    VARCHAR(255) NULL,                   -- plain-English reminder of how the maths works
    icon_path        VARCHAR(255) NULL,
    INDEX idx_action_skill (skill_id, level_req),
    FOREIGN KEY (skill_id) REFERENCES skill(skill_id)
);

-- What one cycle uses up (expected amounts)
CREATE TABLE action_input (
    action_id VARCHAR(120) NOT NULL,
    item_id   VARCHAR(80)  NOT NULL,
    qty       DECIMAL(14,4) NOT NULL,
    PRIMARY KEY (action_id, item_id),
    FOREIGN KEY (action_id) REFERENCES action(action_id),
    FOREIGN KEY (item_id)   REFERENCES item(item_id)
);

-- What one cycle produces (expected amounts, already multiplied by chance)
CREATE TABLE action_output (
    action_id    VARCHAR(120) NOT NULL,
    item_id      VARCHAR(80)  NOT NULL,
    kind         VARCHAR(20)  NOT NULL,      -- primary / random / common / rare / junk / special
    chance       DECIMAL(12,8) NOT NULL,     -- chance per roll (1 = always)
    qty_per_cycle DECIMAL(16,6) NOT NULL,    -- expected quantity per cycle
    PRIMARY KEY (action_id, item_id, kind),
    INDEX idx_output_item (item_id),         -- fast "where does item X come from?"
    FOREIGN KEY (action_id) REFERENCES action(action_id),
    FOREIGN KEY (item_id)   REFERENCES item(item_id)
);

-- ---------------------------------------------------------------------
-- Requirements for anything (actions, quests, shop items, constellations)
-- req_type examples: Level, ShopPurchase, QuestComplete, MasteryGuildRank
-- ---------------------------------------------------------------------
CREATE TABLE requirement (
    req_id     INT AUTO_INCREMENT PRIMARY KEY,
    owner_type VARCHAR(30)  NOT NULL,   -- 'action', 'quest', 'shop', 'constellation'
    owner_id   VARCHAR(120) NOT NULL,
    req_type   VARCHAR(60)  NOT NULL,
    target_id  VARCHAR(120) NULL,       -- skill / quest / shop purchase it points at
    level      INT          NULL,
    amount     INT          NULL,
    is_or      BOOLEAN      NOT NULL DEFAULT FALSE,  -- TRUE = "this OR the previous one"
    is_secondary BOOLEAN    NOT NULL DEFAULT FALSE,  -- Astrology's extra skill requirements
    INDEX idx_req_owner (owner_type, owner_id)
);

-- ---------------------------------------------------------------------
-- Shop
-- ---------------------------------------------------------------------
CREATE TABLE shop_purchase (
    purchase_id VARCHAR(80)  NOT NULL PRIMARY KEY,
    name        VARCHAR(120) NOT NULL,
    subcategory VARCHAR(80)  NULL,
    description TEXT         NULL,
    buy_limit   INT          NULL       -- 0 = unlimited
);

CREATE TABLE shop_cost (
    purchase_id VARCHAR(80) NOT NULL,
    cost_id     VARCHAR(80) NOT NULL,   -- item ID or currency ID (GoldPieces, SlayerCoins...)
    is_currency BOOLEAN     NOT NULL,
    qty         BIGINT      NOT NULL,
    PRIMARY KEY (purchase_id, cost_id),
    FOREIGN KEY (purchase_id) REFERENCES shop_purchase(purchase_id)
);

CREATE TABLE shop_provides (
    purchase_id VARCHAR(80) NOT NULL,
    item_id     VARCHAR(80) NOT NULL,
    qty         INT         NOT NULL,
    PRIMARY KEY (purchase_id, item_id),
    FOREIGN KEY (purchase_id) REFERENCES shop_purchase(purchase_id)
);

-- ---------------------------------------------------------------------
-- Quests
-- ---------------------------------------------------------------------
CREATE TABLE quest (
    quest_id    VARCHAR(80)  NOT NULL PRIMARY KEY,   -- 'MQ1'
    name        VARCHAR(120) NOT NULL,
    category    VARCHAR(60)  NULL,                   -- 'Act1', 'SideQuests'
    description TEXT         NULL,
    sort_order  INT          NOT NULL
);

CREATE TABLE quest_step (
    quest_id    VARCHAR(80) NOT NULL,
    step_no     INT         NOT NULL,
    description TEXT        NULL,
    tasks_json  JSON        NULL,       -- raw task data; decoded properly in a later batch
    PRIMARY KEY (quest_id, step_no),
    FOREIGN KEY (quest_id) REFERENCES quest(quest_id)
);

CREATE TABLE quest_reward (
    quest_id    VARCHAR(80) NOT NULL,
    reward_id   VARCHAR(80) NOT NULL,   -- item or currency ID
    is_currency BOOLEAN     NOT NULL,
    qty         BIGINT      NOT NULL,
    PRIMARY KEY (quest_id, reward_id),
    FOREIGN KEY (quest_id) REFERENCES quest(quest_id)
);

-- ---------------------------------------------------------------------
-- Astrology
-- ---------------------------------------------------------------------
CREATE TABLE constellation (
    constellation_id VARCHAR(40) NOT NULL PRIMARY KEY,  -- 'Deedree'
    name             VARCHAR(60) NOT NULL,
    astro_level_req  INT         NOT NULL,
    base_xp          INT         NOT NULL,
    base_interval_ms INT         NOT NULL,
    base_knowledge   INT         NOT NULL,              -- knowledge per study
    sort_order       INT         NOT NULL,
    icon_path        VARCHAR(255) NULL
);

CREATE TABLE astrology_node (
    node_id          VARCHAR(60) NOT NULL PRIMARY KEY,  -- 'DeedreeA1'
    constellation_id VARCHAR(40) NOT NULL,
    node_type        ENUM('Minor','Major') NOT NULL,
    display_name     VARCHAR(60) NOT NULL,
    unlock_order     INT         NOT NULL,              -- 1..16 for minors, 1..4 for majors
    unlock_knowledge INT         NULL,                  -- Minor: total knowledge needed
    minors_needed    INT         NULL,                  -- Major: minors unlocked first (4 per major)
    description      TEXT        NULL,
    FOREIGN KEY (constellation_id) REFERENCES constellation(constellation_id)
);

CREATE TABLE node_bonus (
    bonus_id      INT AUTO_INCREMENT PRIMARY KEY,
    node_id       VARCHAR(60)  NOT NULL,
    scope         ENUM('Global','Component','CombatEffect') NOT NULL,
    stat_type     VARCHAR(80)  NULL,    -- e.g. 'Experience', 'WoodcuttingAction'
    stat_name     VARCHAR(80)  NULL,    -- e.g. 'PercentXPGained'
    value         DECIMAL(14,6) NULL,   -- 0.02 = +2%
    target_skill  VARCHAR(40)  NULL,    -- which skill it applies to, if any
    target_detail VARCHAR(120) NULL,    -- narrower target (category/recipe/item)
    raw_json      JSON         NULL,    -- full original, for anything we don't decode yet
    INDEX idx_bonus_node (node_id),
    INDEX idx_bonus_skill (target_skill),
    FOREIGN KEY (node_id) REFERENCES astrology_node(node_id)
);

-- ---------------------------------------------------------------------
-- Patch history (kept between loads) - feeds the patch diff tracker
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS action_history (
    version   VARCHAR(40)  NOT NULL,
    action_id VARCHAR(120) NOT NULL,
    level_req INT          NOT NULL,
    base_xp   DECIMAL(12,3) NOT NULL,
    cycle_ms  DECIMAL(14,2) NULL,
    PRIMARY KEY (version, action_id)
);
