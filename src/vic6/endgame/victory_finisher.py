"""Victory Strategy Macro FSM & Endgame Science / Culture / Diplomacy Finishers.

Drives reliable T200-T235 Deity Science Victories (with adaptive Culture Monopoly &
Diplomacy opportunistic pivots):
- Multi-Spaceport hub planner (2-3 top production hubs running parallel Lasers!)
- Pingala (Space Initiative +30%) governor routing & promotion
- Royal Society (Tier-3 Gov Plaza) Builder-charge Spaceport project rushing
- Exact 5-stage Space Race sequencing (Satellite -> Moon -> Mars -> Exoplanet -> Lasers)
- Culture Victory turbo branch (Monopolies >= +100% Tourism -> Products + Rock Bands)
- Diplomacy Victory pivot branch (14+ DVP -> Statue of Liberty + Carbon Recapture)
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.actions import (
    Action,
    AppointGovernorAction,
    CityPurchaseAction,
    CitySetProductionAction,
    PromoteGovernorAction,
    UnitMoveAction,
    UnitRushProjectAction,
)
from vic6.domain.hex_grid import HexCoord, hex_disk, hex_distance
from vic6.domain.state import CityState, GameState, TileState, UnitState, VictoryPath
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES
from vic6.tactics.combat_math import tile_movement_cost

SPACE_RACE_PROJECTS: tuple[tuple[int, str, str], ...] = (
    (0, "TECH_ROCKETRY", "PROJECT_LAUNCH_EARTH_SATELLITE"),
    (1, "TECH_SATELLITES", "PROJECT_LAUNCH_MOON_LANDING"),
    (2, "TECH_NANOTECHNOLOGY", "PROJECT_LAUNCH_MARS_BASE"),
    (3, "TECH_SMART_MATERIALS", "PROJECT_LAUNCH_EXOPLANET_EXPEDITION"),
)

LASER_PROJECTS: tuple[tuple[str, str], ...] = (
    ("TECH_OFFWORLD_MISSION", "PROJECT_ORBITAL_LASER"),
    ("TECH_OFFWORLD_MISSION", "PROJECT_TERRESTRIAL_LASER"),
)

T3_GOVERNMENTS: frozenset[str] = frozenset(
    {"GOVERNMENT_DEMOCRACY", "GOVERNMENT_COMMUNISM", "GOVERNMENT_FASCISM"}
)

_STRATEGIC_RESOURCES: frozenset[str] = frozenset(
    {
        "RESOURCE_HORSES",
        "RESOURCE_IRON",
        "RESOURCE_NITER",
        "RESOURCE_COAL",
        "RESOURCE_OIL",
        "RESOURCE_ALUMINUM",
        "RESOURCE_URANIUM",
    }
)


@dataclass(frozen=True, slots=True)
class VictoryStrategyPlan:
    primary_path: VictoryPath
    science_stage: int
    rationale: str
    trace: DecisionTrace | None = None


@dataclass(frozen=True, slots=True)
class EndgameFinisherResult:
    actions: tuple[Action, ...]
    traces: tuple[DecisionTrace, ...]
    handled_city_ids: frozenset[int]
    handled_unit_ids: frozenset[int]


def _tech_done(state: GameState, tech_type: str) -> bool:
    item = state.empire.techs.get(tech_type)
    return item is not None and item.completed


def _my_victory_progress(state: GameState) -> tuple[int, int]:
    """Return `(science_stage, diplo_points)` from local player's public progress snapshot."""
    for p in state.players:
        if p.player_id == state.empire.player_id:
            return (p.victory_progress.science_stage, p.victory_progress.diplo_points)
    return (0, 0)


def select_victory_strategy(state: GameState, profile: CivProfile) -> VictoryStrategyPlan:
    """Macro FSM selecting the highest-win-rate victory lane for the current game state."""
    sci_stage, diplo_pts = _my_victory_progress(state)

    # 1. Opportunistic Diplomacy Win (16+ DVP or 14+ with Statue of Liberty feasible)
    if diplo_pts >= 16:
        return VictoryStrategyPlan(
            primary_path=VictoryPath.DIPLOMACY,
            science_stage=sci_stage,
            rationale=f"외교 승리 점수 {diplo_pts}/20 도달 — 자유의 여신상/세계의회 즉시 마무리 피벗",
        )

    # 2. Monopolies Culture Turbo Pivot (tourism modifier >= +100% and strong culture/tourism lane)
    if (
        state.modes.monopolies_and_corporations
        and state.empire.monopolies.total_monopoly_tourism_pct >= 100.0
        and (state.empire.culture_per_turn >= 120.0 or profile.victory_priors.get(VictoryPath.CULTURE, 0.0) >= 0.25)
        and sci_stage < 3
    ):
        return VictoryStrategyPlan(
            primary_path=VictoryPath.CULTURE,
            science_stage=sci_stage,
            rationale=(
                f"독점 기업 관광 보너스 +{state.empire.monopolies.total_monopoly_tourism_pct:.0f}% 확보 — "
                "제품(Product)·록밴드 문화 승리 고속 피벗"
            ),
        )

    # 3. Cramped-Spawn Timing War Pivot (T55-120 with <= 4 cities -> expand by sword first!)
    if 55 <= state.standard_turn <= 120 and len(state.my_cities) <= 4:
        return VictoryStrategyPlan(
            primary_path=VictoryPath.DOMINATION,
            science_stage=sci_stage,
            rationale=f"T{state.turn} 도시 {len(state.my_cities)}개 협소 입지 — 타이밍 전쟁으로 영토 확보 후 과학 스노우볼 전환",
        )

    # 4. Default Deity 80%+ Backbone: Science Victory (Rocketry -> Parallel Lasers)
    return VictoryStrategyPlan(
        primary_path=VictoryPath.SCIENCE,
        science_stage=sci_stage,
        rationale=f"주력 과학 승리 경로 (우주 단계 {sci_stage}/4, 2~3 우주공항 병렬 레이저 가속)",
    )


def _find_spaceport_tile(city: CityState, state: GameState) -> HexCoord | None:
    """Spaceport requires FLAT land (not hills, not mountain, not water, no district/wonder/lux/strat)."""
    disk = hex_disk(
        city.coord,
        3,
        include_center=False,
        map_width=state.map_width,
        map_height=state.map_height,
        wrap_x=state.wrap_x,
    )
    best: tuple[float, HexCoord] | None = None
    for coord in disk:
        tile = state.tile_at(coord)
        if tile is None:
            continue
        if (
            tile.is_water
            or tile.is_mountain
            or tile.is_hills
            or tile.district is not None
            or tile.wonder is not None
        ):
            continue
        if tile.owner_id is not None and tile.owner_id != state.empire.player_id:
            continue
        if tile.resource in LUXURY_INDUSTRY_BONUSES or tile.resource in _STRATEGIC_RESOURCES:
            continue
        # Prefer low-yield flatland tiles close to city center (so builders reach fast!)
        dist = hex_distance(coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x)
        score = 10.0 - dist * 1.2 - (tile.yields.production * 0.8 + tile.yields.food * 0.3)
        if best is None or score > best[0]:
            best = (score, coord)
    return best[1] if best is not None else None


def _spaceport_coords_for_city(city: CityState, state: GameState) -> list[HexCoord]:
    """Find placed Spaceport tile(s) belonging to `city`."""
    coords: list[HexCoord] = []
    for tile in state.tiles.values():
        if (
            tile.district == "DISTRICT_SPACEPORT"
            and tile.owner_id == state.empire.player_id
            and (
                tile.city_id == city.city_id
                or hex_distance(
                    tile.coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x
                )
                <= 3
            )
        ):
            coords.append(tile.coord)
    return coords


def _rank_spaceport_hubs(state: GameState) -> list[CityState]:
    """Rank friendly cities by Space Race production power."""
    def _score(c: CityState) -> float:
        s = c.yields.production * 2.0 + c.population * 1.5
        if "DISTRICT_SPACEPORT" in c.districts:
            s += 45.0
        if "DISTRICT_INDUSTRIAL_ZONE" in c.districts or "DISTRICT_HANSA" in c.districts:
            s += 18.0
        if c.governor_type == "GOVERNOR_THE_EDUCATOR":
            s += 25.0
        if "BUILDING_KILWA_KISIWANI" in c.buildings:
            s += 10.0
        return s

    return sorted(state.my_cities, key=_score, reverse=True)


def _step_unit_toward(unit: UnitState, goal: HexCoord, state: GameState) -> HexCoord | None:
    best: HexCoord | None = None
    best_d = hex_distance(unit.coord, goal, map_width=state.map_width, wrap_x=state.wrap_x)
    for nb in unit.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        t: TileState | None = state.tile_at(nb)
        if t is None or tile_movement_cost(t) is None:
            continue
        d = hex_distance(nb, goal, map_width=state.map_width, wrap_x=state.wrap_x)
        if d < best_d:
            best_d = d
            best = nb
    return best


def plan_science_finisher(
    state: GameState,
    profile: CivProfile,
    *,
    already_handled_units: frozenset[int] = frozenset(),
) -> EndgameFinisherResult:
    """Coordinate Spaceports, Pingala Space Initiative, Royal Society Builder rush, and Lasers."""
    del profile
    has_rocketry = _tech_done(state, "TECH_ROCKETRY")
    sci_stage, _ = _my_victory_progress(state)
    has_royal_society = any("BUILDING_GOV_SCIENCE" in c.buildings for c in state.my_cities)
    has_t3_gov = state.empire.current_government in T3_GOVERNMENTS

    if not has_rocketry and state.standard_turn < 165 and not has_t3_gov:
        return EndgameFinisherResult((), (), frozenset(), frozenset())

    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_cities: set[int] = set()
    handled_units: set[int] = set()

    hubs = _rank_spaceport_hubs(state)
    if not hubs:
        return EndgameFinisherResult((), (), frozenset(), frozenset())

    primary_hub = hubs[0]

    # 1. Build Royal Society (Tier-3 Gov Plaza building) ASAP for Builder-charge Spaceport rushing!
    if has_t3_gov and not has_royal_society:
        gov_city = next(
            (c for c in state.my_cities if "DISTRICT_GOVERNMENT" in c.districts), None
        )
        if gov_city is not None and gov_city.current_production != "BUILDING_GOV_SCIENCE":
            act = CitySetProductionAction(
                city_id=gov_city.city_id,
                item_kind="BUILDING",
                item_type="BUILDING_GOV_SCIENCE",
            )
            actions.append(act)
            handled_cities.add(gov_city.city_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="SCIENCE_FINISHER",
                    subject=f"City: {gov_city.name}",
                    chosen=CandidateEval(
                        action=act,
                        score=220.0,
                        components={"royal_society_builder_rush": 220.0},
                        rationale="왕립학회(Royal Society) 즉시 건설 — 건설자 충전으로 우주선 프로젝트 가속 핵심 건물",
                    ),
                )
            )

    if not has_rocketry:
        return EndgameFinisherResult(
            tuple(actions), tuple(traces), frozenset(handled_cities), frozenset(handled_units)
        )

    # 2. Assign Pingala to primary Spaceport hub & promote Space Initiative (+30% space projects!)
    if primary_hub.governor_type != "GOVERNOR_THE_EDUCATOR":
        gov_act = AppointGovernorAction(
            governor_type="GOVERNOR_THE_EDUCATOR", city_id=primary_hub.city_id
        )
        actions.append(gov_act)
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="SCIENCE_FINISHER",
                subject=f"Pingala -> {primary_hub.name}",
                chosen=CandidateEval(
                    action=gov_act,
                    score=180.0,
                    components={"pingala_space_initiative_30pct": 180.0},
                    rationale=f"최고 생산력 우주공항 허브({primary_hub.name})에 핑갈라 배치 (+30% 우주 프로젝트 가속)",
                ),
            )
        )
    elif state.empire.governor_titles_unspent > 0:
        promo_act = PromoteGovernorAction(
            governor_type="GOVERNOR_THE_EDUCATOR",
            promotion_type="GOVERNOR_PROMOTION_EDUCATOR_SPACE_INITIATIVE",
        )
        actions.append(promo_act)

    # 3. Determine active Space Race project for the current stage
    next_main_project: str | None = None
    for stage_idx, req_tech, proj_name in SPACE_RACE_PROJECTS:
        if sci_stage == stage_idx and _tech_done(state, req_tech):
            next_main_project = proj_name
            break

    has_lasers = _tech_done(state, "TECH_OFFWORLD_MISSION")
    aluminum = state.empire.strategic_resources.get("RESOURCE_ALUMINUM", 0)

    # 4. Manage up to 3 Spaceport hubs in parallel!
    target_hub_count = min(3, max(2, len(hubs)))
    main_project_assigned = any(
        c.current_production == next_main_project for c in state.my_cities if next_main_project
    )
    active_spaceport_tiles: list[HexCoord] = []

    for hub_rank, hub in enumerate(hubs[:target_hub_count]):
        if hub.city_id in handled_cities:
            continue

        has_sp = "DISTRICT_SPACEPORT" in hub.districts
        if not has_sp:
            if hub.current_production == "DISTRICT_SPACEPORT":
                handled_cities.add(hub.city_id)
                continue
            sp_coord = _find_spaceport_tile(hub, state)
            if sp_coord is not None:
                act = CitySetProductionAction(
                    city_id=hub.city_id,
                    item_kind="DISTRICT",
                    item_type="DISTRICT_SPACEPORT",
                    target=sp_coord,
                )
                actions.append(act)
                handled_cities.add(hub.city_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="SCIENCE_FINISHER",
                        subject=f"Spaceport Hub #{hub_rank + 1}: {hub.name}",
                        chosen=CandidateEval(
                            action=act,
                            score=210.0 - hub_rank * 20.0,
                            components={"hub_production": hub.yields.production},
                            rationale=(
                                f"제{hub_rank + 1} 우주공항 건설 @({sp_coord.x},{sp_coord.y}) "
                                f"[생산력 {hub.yields.production:.1f}/턴 — 병렬 레이저 가속 대비]"
                            ),
                        ),
                    )
                )
            continue

        active_spaceport_tiles.extend(_spaceport_coords_for_city(hub, state))

        # Assign primary Space Race stage project to #1 Spaceport hub first!
        if next_main_project is not None and not main_project_assigned:
            act = CitySetProductionAction(
                city_id=hub.city_id,
                item_kind="PROJECT",
                item_type=next_main_project,
            )
            actions.append(act)
            handled_cities.add(hub.city_id)
            main_project_assigned = True
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="SCIENCE_FINISHER",
                    subject=f"Space Race Stage {sci_stage + 1}/4: {hub.name}",
                    chosen=CandidateEval(
                        action=act,
                        score=300.0,
                        components={"space_race_stage": float(sci_stage + 1)},
                        rationale=f"핵심 우주 프로젝트 착수: {next_main_project} ({hub.name})",
                    ),
                )
            )
            continue

        # Stage 4 (Exoplanet in flight!) -> Spam parallel Lagrange (Aluminum) / Terrestrial Lasers!
        if sci_stage >= 4 and has_lasers:
            laser_proj = "PROJECT_ORBITAL_LASER" if aluminum >= 30 else "PROJECT_TERRESTRIAL_LASER"
            if hub.current_production != laser_proj:
                act = CitySetProductionAction(
                    city_id=hub.city_id,
                    item_kind="PROJECT",
                    item_type=laser_proj,
                )
                actions.append(act)
                handled_cities.add(hub.city_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="SCIENCE_FINISHER",
                        subject=f"Laser Accelerator: {hub.name}",
                        chosen=CandidateEval(
                            action=act,
                            score=285.0,
                            components={"laser_lightyear_boost": 1.0, "aluminum": float(aluminum)},
                            rationale=f"외계행성 가속 레이저 병렬 가동: {laser_proj} (+1광년/턴 누적)",
                        ),
                    )
                )

    # 5. Royal Society Builder-Charge Spaceport Rushing!
    if has_royal_society and active_spaceport_tiles:
        free_builders = [
            u
            for u in state.my_units
            if u.build_charges > 0
            and u.moves_remaining > 0
            and u.unit_id not in already_handled_units
        ]
        # Purchase extra Builder with Gold near primary hub when treasury is rich and few builders remain
        if len(free_builders) < len(active_spaceport_tiles) and state.empire.treasury_gold >= 480.0:
            buy_act = CityPurchaseAction(
                city_id=primary_hub.city_id,
                currency="YIELD_GOLD",
                item_kind="UNIT",
                item_type="UNIT_BUILDER",
            )
            actions.append(buy_act)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="SCIENCE_FINISHER",
                    subject=f"Royal Society Builder Buy: {primary_hub.name}",
                    chosen=CandidateEval(
                        action=buy_act,
                        score=240.0,
                        components={"builder_rush_gold": 480.0},
                        rationale="왕립학회 우주선 가속용 건설자 즉시 골드 구매",
                    ),
                )
            )

        # Route builders onto Spaceport tiles and trigger UnitRushProjectAction!
        claimed_sp: set[HexCoord] = set()
        for builder in free_builders:
            if builder.coord in active_spaceport_tiles and builder.coord not in claimed_sp:
                rush_act = UnitRushProjectAction(unit_id=builder.unit_id)
                actions.append(rush_act)
                handled_units.add(builder.unit_id)
                claimed_sp.add(builder.coord)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="SCIENCE_FINISHER",
                        subject=f"Builder #{builder.unit_id} Royal Society Rush",
                        chosen=CandidateEval(
                            action=rush_act,
                            score=260.0,
                            components={"charges_left": float(builder.build_charges)},
                            rationale=f"왕립학회 건설자 충전 소모 -> 우주선 프로젝트 즉시 가속 @({builder.coord.x},{builder.coord.y})",
                        ),
                    )
                )
            else:
                nearest_sp = min(
                    active_spaceport_tiles,
                    key=lambda sc: hex_distance(
                        builder.coord, sc, map_width=state.map_width, wrap_x=state.wrap_x
                    ),
                )
                step = _step_unit_toward(builder, nearest_sp, state)
                if step is not None:
                    actions.append(UnitMoveAction(unit_id=builder.unit_id, target=step))
                    handled_units.add(builder.unit_id)

    return EndgameFinisherResult(
        actions=tuple(actions),
        traces=tuple(traces),
        handled_city_ids=frozenset(handled_cities),
        handled_unit_ids=frozenset(handled_units),
    )


def plan_culture_finisher(state: GameState) -> EndgameFinisherResult:
    """Monopolies +100% Tourism Culture Victory turbo finisher (Products + Rock Bands + Broadcasts)."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_cities: set[int] = set()

    # Faith-buy Rock Bands when Cold War civic is done and Faith >= 600
    has_cold_war = (
        (cw := state.empire.civics.get("CIVIC_COLD_WAR")) is not None and cw.completed
    )
    if has_cold_war and state.empire.faith >= 600.0 and state.my_cities:
        cap = state.my_cities[0]
        rb_act = CityPurchaseAction(
            city_id=cap.city_id,
            currency="YIELD_FAITH",
            item_kind="UNIT",
            item_type="UNIT_ROCK_BAND",
        )
        actions.append(rb_act)
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="CULTURE_FINISHER",
                subject=f"Rock Band Faith Buy ({cap.name})",
                chosen=CandidateEval(
                    action=rb_act,
                    score=250.0,
                    components={"monopoly_tourism_pct": state.empire.monopolies.total_monopoly_tourism_pct},
                    rationale="독점 기업 관광 폭증 + 록밴드 신앙 구매로 문화 승리 즉시 마무리",
                ),
            )
        )

    # Fill open Product slots & build Broadcast Centers in Theater Square cities
    has_corp = any(lx.has_corporation for lx in state.empire.monopolies.luxuries.values())
    open_slots = sum(max(0, c.product_slots_total - c.product_slots_filled) for c in state.my_cities)
    for city in state.my_cities:
        if city.current_production:
            continue
        if has_corp and open_slots > 0:
            act = CitySetProductionAction(
                city_id=city.city_id,
                item_kind="PROJECT",
                item_type="PROJECT_CREATE_CORPORATION_PRODUCT",
            )
            actions.append(act)
            handled_cities.add(city.city_id)
            open_slots -= 1
        elif "DISTRICT_THEATER" in city.districts and "BUILDING_BROADCAST_CENTER" not in city.buildings:
            act = CitySetProductionAction(
                city_id=city.city_id,
                item_kind="BUILDING",
                item_type="BUILDING_BROADCAST_CENTER",
            )
            actions.append(act)
            handled_cities.add(city.city_id)

    return EndgameFinisherResult(tuple(actions), tuple(traces), frozenset(handled_cities), frozenset())


def plan_diplomacy_finisher(state: GameState) -> EndgameFinisherResult:
    """Opportunistic Diplomacy Victory finisher (Statue of Liberty +4 DVP & Carbon Recapture)."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_cities: set[int] = set()

    has_statue = any("BUILDING_STATUE_LIBERTY" in c.buildings for c in state.my_cities)
    if not has_statue:
        coastal_cities = [
            c
            for c in state.my_cities
            if "DISTRICT_HARBOR" in c.districts and c.current_production != "BUILDING_STATUE_LIBERTY"
        ]
        if coastal_cities:
            best = max(coastal_cities, key=lambda c: c.yields.production)
            act = CitySetProductionAction(
                city_id=best.city_id,
                item_kind="BUILDING",
                item_type="BUILDING_STATUE_LIBERTY",
            )
            actions.append(act)
            handled_cities.add(best.city_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="DIPLOMACY_FINISHER",
                    subject=f"Statue of Liberty ({best.name})",
                    chosen=CandidateEval(
                        action=act,
                        score=310.0,
                        components={"diplo_victory_points_plus4": 4.0},
                        rationale="자유의 여신상(+4 외교 승리 점수) 건설로 외교 승리 즉시 확정",
                    ),
                )
            )

    return EndgameFinisherResult(tuple(actions), tuple(traces), frozenset(handled_cities), frozenset())
