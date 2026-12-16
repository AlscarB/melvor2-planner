-- =====================================================================
-- views.sql - saved queries the app reads from.
-- A view is a stored SELECT that behaves like a read-only table.
-- load_gamedata.py runs this after every load.
--
-- GP VALUES: items are valued at what the bank buys them for (sell_gp),
-- because Melvor 2 is single player: that is the only "market price".
-- So "profit" means: sell everything you make, minus the sell value of
-- what you used up (you could have sold those instead).
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. GP value in and out of one cycle of each action
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_action_value AS
SELECT
    a.action_id,
    COALESCE(inp.input_value, 0)  AS input_value_gp,    -- sell value of items used up
    COALESCE(outp.output_value, 0) AS output_value_gp,  -- sell value of items made
    a.currency_gp_per_cycle        AS coins_gp          -- coins gained (+) or paid (-)
FROM action a
LEFT JOIN (
    SELECT ai.action_id, SUM(ai.qty * i.sell_gp) AS input_value
    FROM action_input ai
    JOIN item i ON i.item_id = ai.item_id
    GROUP BY ai.action_id
) inp  ON inp.action_id = a.action_id
LEFT JOIN (
    SELECT ao.action_id, SUM(ao.qty_per_cycle * i.sell_gp) AS output_value
    FROM action_output ao
    JOIN item i ON i.item_id = ao.item_id
    GROUP BY ao.action_id
) outp ON outp.action_id = a.action_id;


-- ---------------------------------------------------------------------
-- 2. Base rates per hour for every modelled action
--    (no bonuses, and 100% success for Cooking/Thieving)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_action_base_rates AS
SELECT
    a.action_id,
    a.skill_id,
    a.name,
    a.category,
    a.level_req,
    a.success_model,
    a.difficulty,
    a.cycle_ms,
    ROUND(3600000 / a.cycle_ms, 2)                                AS cycles_per_hr,
    ROUND(a.base_xp * 3600000 / a.cycle_ms, 0)                    AS xp_per_hr,
    ROUND(v.output_value_gp - v.input_value_gp + v.coins_gp, 4)   AS profit_per_cycle,
    ROUND((v.output_value_gp - v.input_value_gp + v.coins_gp) * 3600000 / a.cycle_ms, 0) AS gp_per_hr,
    -- XP per GP: only meaningful when the action COSTS money (negative profit).
    -- "How much XP do I get for each GP I burn?"  Higher = cheaper training.
    CASE
        WHEN (v.output_value_gp - v.input_value_gp + v.coins_gp) < 0
        THEN ROUND(a.base_xp / -(v.output_value_gp - v.input_value_gp + v.coins_gp), 4)
    END                                                           AS xp_per_gp_spent,
    -- TRUE if any ingredient can't be made by a skill (only from enemy
    -- drops, quests etc.). Those recipes can look hugely profitable on
    -- paper but you can't repeat them for an hour. The app hides them
    -- from "best money" lists by default.
    EXISTS (
        SELECT 1 FROM action_input ai
        WHERE ai.action_id = a.action_id
          AND NOT EXISTS (SELECT 1 FROM action_output ao
                          WHERE ao.item_id = ai.item_id AND ao.action_id <> a.action_id)
    )                                                             AS has_limited_input,
    a.mechanic_note
FROM action a
JOIN v_action_value v ON v.action_id = a.action_id
WHERE a.cycle_ms IS NOT NULL;


-- ---------------------------------------------------------------------
-- 3. Every way to get an item: recipes/gathering, shop, quest rewards.
--    (Enemy drops get added when combat lands.)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_item_sources AS
SELECT
    ao.item_id,
    'action'          AS source_type,
    a.action_id       AS source_id,
    a.name            AS source_name,
    a.skill_id        AS skill_id,
    a.level_req       AS level_req,
    ao.kind           AS detail,
    ao.qty_per_cycle  AS qty_per_cycle,
    CASE WHEN a.cycle_ms IS NOT NULL
         THEN ROUND(ao.qty_per_cycle * 3600000 / a.cycle_ms, 3) END AS qty_per_hr
FROM action_output ao
JOIN action a ON a.action_id = ao.action_id
UNION ALL
SELECT sp.item_id, 'shop', p.purchase_id, p.name, NULL, NULL,
       CONCAT('costs ', (SELECT GROUP_CONCAT(CONCAT(c.qty, ' ', c.cost_id) SEPARATOR ', ')
                         FROM shop_cost c WHERE c.purchase_id = p.purchase_id)),
       sp.qty, NULL
FROM shop_provides sp
JOIN shop_purchase p ON p.purchase_id = sp.purchase_id
UNION ALL
SELECT qr.reward_id, 'quest', q.quest_id, q.name, NULL, NULL, 'quest reward', qr.qty, NULL
FROM quest_reward qr
JOIN quest q ON q.quest_id = qr.quest_id
WHERE qr.is_currency = FALSE;


-- ---------------------------------------------------------------------
-- 4. Astrology nodes with their bonuses in one readable row each
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW v_astrology_nodes AS
SELECT
    c.constellation_id,
    c.astro_level_req,
    n.node_id,
    n.node_type,
    n.unlock_order,
    n.unlock_knowledge,
    n.minors_needed,
    b.ctx_skill  AS target_skill,
    b.stat_name,
    b.value,
    b.ctx_json   AS target_detail,
    n.description
FROM astrology_node n
JOIN constellation c ON c.constellation_id = n.constellation_id
LEFT JOIN bonus b ON b.source_type = 'astro_node' AND b.source_id = n.node_id;
