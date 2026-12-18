"""
gamedata.py - pull the game data back out of the database into memory.

The website loads this once and keeps it (it's only a few MB), so working
out someone's rates doesn't need hundreds of database queries.
"""
import json
from dataclasses import dataclass, field


@dataclass
class GameData:
    version: str = ""
    items: dict = field(default_factory=dict)          # item_id -> {name, sell_gp, icon_path}
    actions: list = field(default_factory=list)        # one dict per action, incl. raw recipe
    bonuses: list = field(default_factory=list)        # every bonus row
    guild_tasks: dict = field(default_factory=dict)    # skill -> [task dicts]
    guild_ranks: dict = field(default_factory=dict)    # skill -> [rank dicts in order]
    guild_bonus_rank: dict = field(default_factory=dict)  # guild bonus id -> rank id
    constellations: dict = field(default_factory=dict)    # id -> row
    nodes: dict = field(default_factory=dict)              # node id -> row
    skills: dict = field(default_factory=dict)             # skill id -> row
    category_reqs: dict = field(default_factory=dict)      # category id -> raw requirement list
    category_names: dict = field(default_factory=dict)     # category id -> display name
    quest_names: dict = field(default_factory=dict)        # quest id -> name
    combat: dict = field(default_factory=dict)             # kind -> {id: raw game record} (combat_object)


def _rows(cur, sql):
    cur.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _json(value):
    """JSON columns come back as text from some drivers, dicts from others."""
    if value is None or isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def load_gamedata(conn) -> GameData:
    gd = GameData()
    with conn.cursor() as cur:
        v = _rows(cur, "SELECT version FROM data_version ORDER BY loaded_at DESC LIMIT 1")
        gd.version = v[0]["version"] if v else "?"

        for r in _rows(cur, "SELECT * FROM skill"):
            gd.skills[r["skill_id"]] = r
        for r in _rows(cur, "SELECT item_id, name, sell_gp, icon_path FROM item"):
            gd.items[r["item_id"]] = r

        for r in _rows(cur, "SELECT action_id, skill_id, source_type, game_id, name, category, "
                            "level_req, icon_path, raw_json FROM action"):
            r["raw"] = _json(r.pop("raw_json"))
            gd.actions.append(r)

        for r in _rows(cur, "SELECT * FROM bonus"):
            r["ctx_json"] = _json(r["ctx_json"]) or {}
            r["condition_json"] = _json(r["condition_json"])
            r["value"] = float(r["value"])
            gd.bonuses.append(r)

        for r in _rows(cur, "SELECT * FROM guild_task"):
            r["check_json"] = _json(r["check_json"]) or {}
            gd.guild_tasks.setdefault(r["skill_id"], []).append(r)
        for r in _rows(cur, "SELECT * FROM guild_rank ORDER BY skill_id, rank_order"):
            r["pct_required"] = float(r["pct_required"])
            gd.guild_ranks.setdefault(r["skill_id"], []).append(r)
        for r in _rows(cur, "SELECT guild_bonus_id, rank_id FROM guild_bonus"):
            gd.guild_bonus_rank[r["guild_bonus_id"]] = r["rank_id"]

        for r in _rows(cur, "SELECT category_id, name, requirements_json FROM recipe_category"):
            gd.category_names[r["category_id"]] = r["name"]
            if r["requirements_json"] is not None:
                gd.category_reqs[r["category_id"]] = _json(r["requirements_json"])
        for r in _rows(cur, "SELECT kind, object_id, raw_json FROM combat_object"):
            gd.combat.setdefault(r["kind"], {})[r["object_id"]] = _json(r["raw_json"])
        for r in _rows(cur, "SELECT quest_id, name FROM quest"):
            gd.quest_names[r["quest_id"]] = r["name"]
        for r in _rows(cur, "SELECT * FROM constellation"):
            gd.constellations[r["constellation_id"]] = r
        for r in _rows(cur, "SELECT * FROM astrology_node"):
            gd.nodes[r["node_id"]] = r
    return gd
