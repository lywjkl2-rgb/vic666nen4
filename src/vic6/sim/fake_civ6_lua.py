"""Offline embedded Lua 5.1 Fake Civilization VI harness for CI and FoW leak testing.

Executes the real production `src/vic6/bridge/lua/snapshot_query.lua` inside an actual
Lua 5.1 VM (`lupa.lua51`) against a controllable ground-truth world containing BOTH
visible and hidden/unrevealed entities, proving zero Fog-of-War leakage without launching Civ 6.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from vic6.bridge.parser import parse_snapshot_wire
from vic6.domain.state import GameState, TileVisibility


@dataclass
class FakePlot:
    x: int
    y: int
    visibility: TileVisibility
    terrain: str = "TERRAIN_GRASS"
    feature: str | None = None
    is_hills: bool = False
    is_mountain: bool = False
    is_water: bool = False
    is_fresh_water: bool = False
    is_river: bool = False
    resource: str | None = None
    improvement: str | None = None
    district: str | None = None
    owner: int = -1


@dataclass
class FakeCity:
    city_id: int
    owner: int
    name: str
    x: int
    y: int
    is_capital: bool = False
    population: int = 3
    current_production: str = ""
    production_progress: float = 0.0
    production_cost: float = 60.0
    amenities: int = 2
    amenities_needed: int = 1
    loyalty: float = 100.0
    loyalty_per_turn: float = 20.0


@dataclass
class FakeUnit:
    unit_id: int
    owner: int
    unit_type: str
    x: int
    y: int
    hp: int = 100
    combat: int = 20
    ranged_combat: int = 0
    moves_remaining: float = 2.0
    max_moves: float = 2.0
    build_charges: int = 0


@dataclass
class FakeLuxuryStatus:
    resource_type: str
    owned_improved: int
    owned_total: int
    world_total: int
    has_industry: bool = False
    has_corporation: bool = False
    products_created: int = 0


@dataclass
class FakePlayer:
    player_id: int
    civ_type: str
    leader_type: str
    is_major: bool = True
    met_by_local: bool = False
    at_war_with_local: bool = False
    friend_of_local: bool = False
    delegation_from_local: bool = False
    gold: float = 100.0
    gold_yield: float = 15.0
    maintenance: float = 3.0
    faith: float = 20.0
    faith_yield: float = 4.0
    science_yield: float = 12.0
    culture_yield: float = 8.0
    favor: int = 5
    military_strength: int = 80
    routes_used: int = 1
    routes_cap: int = 1
    governor_points: int = 1
    governor_points_spent: int = 0
    free_policy_swap: bool = False
    current_tech: str | None = "TECH_WRITING"
    current_civic: str | None = "CIVIC_CODE_OF_LAWS"
    joined_society: str = ""
    discovered_societies: list[str] = field(default_factory=list)
    society_level: int = 0
    luxury_monopolies: list[FakeLuxuryStatus] = field(default_factory=list)


@dataclass
class FakeCiv6World:
    """Ground-truth simulated Civ 6 world (may contain unrevealed & hidden entities)."""

    turn: int = 15
    width: int = 10
    height: int = 8
    wrap_x: bool = True
    wrap_y: bool = False
    local_player_id: int = 0
    secret_societies_enabled: bool = True
    monopolies_enabled: bool = True
    players: dict[int, FakePlayer] = field(default_factory=dict)
    plots: dict[tuple[int, int], FakePlot] = field(default_factory=dict)
    cities: list[FakeCity] = field(default_factory=list)
    units: list[FakeUnit] = field(default_factory=list)


def load_snapshot_lua_source() -> str:
    """Read the production `snapshot_query.lua` script from package resources."""
    return (
        resources.files("vic6.bridge.lua")
        .joinpath("snapshot_query.lua")
        .read_text(encoding="utf-8")
    )


def _make_seq(lua: Any, items: list[Any]) -> Any:
    tbl = lua.table()
    for idx, item in enumerate(items, start=1):
        tbl[idx] = item
    return tbl


def _make_indexed_table(lua: Any, mapping: dict[int, Any]) -> Any:
    tbl = lua.table()
    for k, v in mapping.items():
        tbl[k] = v
    return tbl


def _make_city_proxy(lua: Any, city: FakeCity) -> Any:
    build_queue = lua.table_from(
        {
            "CurrentProductionType": lambda _s: city.current_production,
            "GetProductionProgress": lambda _s: city.production_progress,
            "GetProductionCost": lambda _s: city.production_cost,
        }
    )
    growth = lua.table_from(
        {
            "GetAmenities": lambda _s: city.amenities,
            "GetAmenitiesNeeded": lambda _s: city.amenities_needed,
        }
    )
    cultural_id = lua.table_from(
        {
            "GetLoyalty": lambda _s: city.loyalty,
            "GetLoyaltyPerTurn": lambda _s: city.loyalty_per_turn,
        }
    )
    return lua.table_from(
        {
            "GetID": lambda _s: city.city_id,
            "GetName": lambda _s: city.name,
            "GetX": lambda _s: city.x,
            "GetY": lambda _s: city.y,
            "IsCapital": lambda _s: city.is_capital,
            "GetPopulation": lambda _s: city.population,
            "GetBuildQueue": lambda _s: build_queue,
            "GetGrowth": lambda _s: growth,
            "GetCulturalIdentity": lambda _s: cultural_id,
        }
    )


def _make_unit_proxy(lua: Any, unit: FakeUnit, unit_type_index: int) -> Any:
    dmg = 100 - unit.hp
    return lua.table_from(
        {
            "GetID": lambda _s: unit.unit_id,
            "GetType": lambda _s: unit_type_index,
            "GetX": lambda _s: unit.x,
            "GetY": lambda _s: unit.y,
            "GetCombat": lambda _s: unit.combat,
            "GetRangedCombat": lambda _s: unit.ranged_combat,
            "GetMaxDamage": lambda _s: 100,
            "GetDamage": lambda _s: dmg,
            "GetMovesRemaining": lambda _s: unit.moves_remaining,
            "GetMaxMoves": lambda _s: unit.max_moves,
            "GetBuildCharges": lambda _s: unit.build_charges,
        }
    )


def _make_player_proxy(
    lua: Any,
    world: FakeCiv6World,
    fp: FakePlayer,
    members_fn: Any,
    tech_idx: dict[str, int],
    civic_idx: dict[str, int],
    unit_idx: dict[str, int],
) -> tuple[Any, Any]:
    config_proxy = lua.table_from(
        {
            "GetCivilizationTypeName": lambda _s: fp.civ_type,
            "GetLeaderTypeName": lambda _s: fp.leader_type,
        }
    )

    player_cities = [c for c in world.cities if c.owner == fp.player_id]
    city_count = len(player_cities)
    city_arr = _make_seq(lua, [_make_city_proxy(lua, c) for c in player_cities])

    player_units = [u for u in world.units if u.owner == fp.player_id]
    unit_arr = _make_seq(
        lua, [_make_unit_proxy(lua, u, unit_idx[u.unit_type]) for u in player_units]
    )

    lux_arr = _make_seq(
        lua,
        [
            lua.table_from(
                {
                    "resource_type": lx.resource_type,
                    "owned_improved": lx.owned_improved,
                    "owned_total": lx.owned_total,
                    "world_total": lx.world_total,
                    "has_industry": lx.has_industry,
                    "has_corporation": lx.has_corporation,
                    "products_created": lx.products_created,
                }
            )
            for lx in fp.luxury_monopolies
        ],
    )
    disc_arr = _make_seq(lua, list(fp.discovered_societies))

    diplo = lua.table_from(
        {
            "HasMet": lambda _s, target: (
                world.players[int(target)].met_by_local if int(target) in world.players else False
            ),
            "IsAtWarWith": lambda _s, target: (
                world.players[int(target)].at_war_with_local
                if int(target) in world.players
                else False
            ),
            "HasDeclaredFriendship": lambda _s, target: (
                world.players[int(target)].friend_of_local
                if int(target) in world.players
                else False
            ),
            "HasDelegationAt": lambda _s, target: (
                world.players[int(target)].delegation_from_local
                if int(target) in world.players
                else False
            ),
        }
    )
    treasury = lua.table_from(
        {
            "GetGoldBalance": lambda _t: fp.gold,
            "GetGoldYield": lambda _t: fp.gold_yield,
            "GetTotalMaintenance": lambda _t: fp.maintenance,
        }
    )
    cur_tech_id = tech_idx[fp.current_tech] if fp.current_tech is not None else -1
    techs = lua.table_from(
        {
            "GetScienceYield": lambda _t: fp.science_yield,
            "GetResearchingTech": lambda _t: cur_tech_id,
        }
    )
    cur_civic_id = civic_idx[fp.current_civic] if fp.current_civic is not None else -1
    policy_cost = 0 if fp.free_policy_swap else 100
    culture = lua.table_from(
        {
            "GetCultureYield": lambda _t: fp.culture_yield,
            "GetProgressingCivic": lambda _t: cur_civic_id,
            "CostToUnlockPolicies": lambda _t: policy_cost,
        }
    )
    religion = lua.table_from(
        {
            "GetFaithBalance": lambda _t: fp.faith,
            "GetFaithYield": lambda _t: fp.faith_yield,
        }
    )
    trade = lua.table_from(
        {
            "CountOutgoingRoutes": lambda _t: fp.routes_used,
            "GetOutgoingRouteCapacity": lambda _t: fp.routes_cap,
        }
    )
    governors = lua.table_from(
        {
            "GetGovernorPoints": lambda _t: fp.governor_points,
            "GetGovernorPointsSpent": lambda _t: fp.governor_points_spent,
            "GetSecretSociety": lambda _t: fp.joined_society,
            "GetDiscoveredSecretSocieties": lambda _t: disc_arr,
            "GetSecretSocietyLevel": lambda _t: fp.society_level,
        }
    )
    stats = lua.table_from({"GetMilitaryStrength": lambda _t: fp.military_strength})
    cities_proxy = lua.table_from(
        {
            "GetCount": lambda _t: city_count,
            "Members": lambda _t: members_fn(city_arr),
        }
    )
    units_proxy = lua.table_from({"Members": lambda _t: members_fn(unit_arr)})

    player_proxy = lua.table_from(
        {
            "IsMajor": lambda _s: fp.is_major,
            "GetFavor": lambda _s: fp.favor,
            "GetDiplomacy": lambda _s: diplo,
            "GetTreasury": lambda _s: treasury,
            "GetTechs": lambda _s: techs,
            "GetCulture": lambda _s: culture,
            "GetReligion": lambda _s: religion,
            "GetTrade": lambda _s: trade,
            "GetGovernors": lambda _s: governors,
            "GetStats": lambda _s: stats,
            "GetCities": lambda _s: cities_proxy,
            "GetUnits": lambda _s: units_proxy,
            "GetLuxuryMonopolies": lambda _s: lux_arr,
        }
    )
    return config_proxy, player_proxy


class FakeCiv6LuaSource:
    """StateSource executing real `snapshot_query.lua` inside embedded Lua 5.1 (`lupa`)."""

    def __init__(self, world: FakeCiv6World) -> None:
        self.world = world
        self.last_raw_output: str = ""

    def run_snapshot_wire(self) -> str:
        """Execute `snapshot_query.lua` in Lua 5.1 and return its captured stdout."""
        from lupa.lua51 import LuaRuntime

        lua: Any = LuaRuntime(unpack_returned_tuples=True)
        captured: list[str] = []

        def py_print(*args: Any) -> None:
            captured.append("\t".join(str(a) for a in args))

        lua.globals().print = py_print
        self._inject_civ6_globals(lua)

        script = load_snapshot_lua_source()
        lua.execute(script)
        self.last_raw_output = "\n".join(captured)
        return self.last_raw_output

    def capture_state(self) -> GameState:
        """Capture and strictly FoW-validate GameState from the real Lua 5.1 query."""
        wire = self.run_snapshot_wire()
        return parse_snapshot_wire(wire)

    def _inject_civ6_globals(self, lua: Any) -> None:
        world = self.world

        terrains = sorted({p.terrain for p in world.plots.values()} | {"TERRAIN_GRASS"})
        features = sorted({p.feature for p in world.plots.values() if p.feature})
        res_list = sorted({p.resource for p in world.plots.values() if p.resource})
        imps = sorted({p.improvement for p in world.plots.values() if p.improvement})
        dists = sorted({p.district for p in world.plots.values() if p.district})
        units = sorted({u.unit_type for u in world.units} | {"UNIT_WARRIOR"})
        techs = sorted(
            {p.current_tech for p in world.players.values() if p.current_tech} | {"TECH_WRITING"}
        )
        civics = sorted(
            {p.current_civic for p in world.players.values() if p.current_civic}
            | {"CIVIC_CODE_OF_LAWS"}
        )

        terrain_idx = {name: i for i, name in enumerate(terrains)}
        feature_idx = {name: i for i, name in enumerate(features)}
        res_idx = {name: i for i, name in enumerate(res_list)}
        imp_idx = {name: i for i, name in enumerate(imps)}
        dist_idx = {name: i for i, name in enumerate(dists)}
        unit_idx = {name: i for i, name in enumerate(units)}
        tech_idx = {name: i for i, name in enumerate(techs)}
        civic_idx = {name: i for i, name in enumerate(civics)}

        game_info = lua.table()
        game_info.Terrains = _make_indexed_table(
            lua, {i: lua.table_from({"TerrainType": n}) for n, i in terrain_idx.items()}
        )
        game_info.Features = _make_indexed_table(
            lua, {i: lua.table_from({"FeatureType": n}) for n, i in feature_idx.items()}
        )
        game_info.Resources = _make_indexed_table(
            lua, {i: lua.table_from({"ResourceType": n}) for n, i in res_idx.items()}
        )
        game_info.Improvements = _make_indexed_table(
            lua, {i: lua.table_from({"ImprovementType": n}) for n, i in imp_idx.items()}
        )
        game_info.Districts = _make_indexed_table(
            lua, {i: lua.table_from({"DistrictType": n}) for n, i in dist_idx.items()}
        )
        game_info.Units = _make_indexed_table(
            lua, {i: lua.table_from({"UnitType": n}) for n, i in unit_idx.items()}
        )
        game_info.Technologies = _make_indexed_table(
            lua, {i: lua.table_from({"TechnologyType": n}) for n, i in tech_idx.items()}
        )
        game_info.Civics = _make_indexed_table(
            lua, {i: lua.table_from({"CivicType": n}) for n, i in civic_idx.items()}
        )

        lua.globals().Game = lua.table_from(
            {
                "GetLocalPlayer": lambda: world.local_player_id,
                "GetCurrentGameTurn": lambda: world.turn,
            }
        )
        lua.globals().GameConfiguration = lua.table_from(
            {
                "GetValue": lambda key: (
                    world.secret_societies_enabled
                    if key == "GAMEMODE_SECRETSOCIETIES"
                    else world.monopolies_enabled
                    if key == "GAMEMODE_MONOPOLIES"
                    else None
                )
            }
        )
        lua.globals().GameInfo = game_info

        def make_plot_proxy(plot: FakePlot) -> Any:
            return lua.table_from(
                {
                    "GetTerrainType": lambda _s: terrain_idx[plot.terrain],
                    "GetFeatureType": lambda _s: (
                        feature_idx[plot.feature] if plot.feature is not None else -1
                    ),
                    "IsHills": lambda _s: plot.is_hills,
                    "IsMountain": lambda _s: plot.is_mountain,
                    "IsWater": lambda _s: plot.is_water,
                    "IsFreshWater": lambda _s: plot.is_fresh_water,
                    "IsRiver": lambda _s: plot.is_river,
                    "GetResourceType": lambda _s: (
                        res_idx[plot.resource] if plot.resource is not None else -1
                    ),
                    "GetImprovementType": lambda _s: (
                        imp_idx[plot.improvement] if plot.improvement is not None else -1
                    ),
                    "GetDistrictType": lambda _s: (
                        dist_idx[plot.district] if plot.district is not None else -1
                    ),
                    "GetOwner": lambda _s: plot.owner,
                }
            )

        plot_proxies = {xy: make_plot_proxy(p) for xy, p in world.plots.items()}

        lua.globals().Map = lua.table_from(
            {
                "GetGridSize": lambda: (world.width, world.height),
                "IsWrapX": lambda: world.wrap_x,
                "IsWrapY": lambda: world.wrap_y,
                "GetPlot": lambda x, y: plot_proxies.get((int(x), int(y))),
            }
        )

        def is_revealed(_self: Any, x: int, y: int) -> bool:
            p = world.plots.get((int(x), int(y)))
            return p is not None and p.visibility in (
                TileVisibility.REVEALED,
                TileVisibility.VISIBLE,
            )

        def is_visible(_self: Any, x: int, y: int) -> bool:
            p = world.plots.get((int(x), int(y)))
            return p is not None and p.visibility == TileVisibility.VISIBLE

        vis_table = lua.table()
        vis_table[world.local_player_id] = lua.table_from(
            {"IsRevealed": is_revealed, "IsVisible": is_visible}
        )
        lua.globals().PlayersVisibility = vis_table

        alive_ids = sorted(world.players.keys())
        lua.globals().PlayerManager = lua.table_from(
            {"GetAliveIDs": lambda: _make_seq(lua, alive_ids)}
        )

        members_fn = lua.eval(
            "function(arr) "
            "local i = 0; "
            "return function() i = i + 1; if arr[i] ~= nil then return i, arr[i] end end "
            "end"
        )

        p_configs = lua.table()
        p_objs = lua.table()
        for pid, fp in world.players.items():
            cfg, obj = _make_player_proxy(
                lua, world, fp, members_fn, tech_idx, civic_idx, unit_idx
            )
            p_configs[pid] = cfg
            p_objs[pid] = obj

        lua.globals().PlayerConfigurations = p_configs
        lua.globals().Players = p_objs
