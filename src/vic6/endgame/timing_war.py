"""Adaptive Timing-War Pivot, Siege Encirclement & Post-Capture Loyalty Stabilizer.

Handles the #1 map-RNG failure mode on Deity (getting boxed into <=4 cities):
1. Detects cramped spawns (T55-120, <=4 cities) or exposed high-value neighbor targets
   aligned with a tech power spike (Swordsman+Ram, Crossbow, Knight, Trebuchet, Artillery).
2. Coordinates Pillage-Before-Capture (instant Science/Gold/HP burst) & City Siege
   encirclement (`is_city_besieged_by_units` stopping +20 HP/turn regen).
3. Evaluates KEEP vs RAZE on capture and stabilizes newly conquered cities via Victor
   (3-turn +8 Loyalty), Garrison units, Monuments, and Bread & Circuses.
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.actions import (
    Action,
    AppointGovernorAction,
    CityCaptureDecisionAction,
    CitySetProductionAction,
    DeclareWarAction,
    UnitMoveAction,
    UnitPillageAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import CityState, GameState, TileState, UnitState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.tactics.combat_math import is_city_besieged_by_units, tile_movement_cost


@dataclass(frozen=True, slots=True)
class TimingWarAssessment:
    active: bool
    target_player_id: int | None
    target_city: CityState | None
    power_spike: str
    required_siege_unit: str | None
    should_declare_war_now: bool
    rationale: str


def _tech_done(state: GameState, tech_type: str) -> bool:
    item = state.empire.techs.get(tech_type)
    return item is not None and item.completed


def _detect_power_spike(state: GameState) -> tuple[str, str]:
    """Return `(spike_label, preferred_siege_unit)` based on unlocked military techs."""
    if _tech_done(state, "TECH_STEEL"):
        return ("ARTILLERY_SPIKE", "UNIT_ARTILLERY")
    if _tech_done(state, "TECH_METAL_CASTING"):
        return ("BOMBARD_SPIKE", "UNIT_BOMBARD")
    if _tech_done(state, "TECH_MILITARY_ENGINEERING"):
        return ("TREBUCHET_KNIGHT_SPIKE", "UNIT_TREBUCHET")
    if _tech_done(state, "TECH_STIRRUPS"):
        return ("KNIGHT_RAM_SPIKE", "UNIT_BATTERING_RAM")
    if _tech_done(state, "TECH_MACHINERY"):
        return ("CROSSBOW_RAM_SPIKE", "UNIT_BATTERING_RAM")
    if _tech_done(state, "TECH_IRON_WORKING"):
        return ("SWORDSMAN_RAM_SPIKE", "UNIT_BATTERING_RAM")
    return ("EARLY_ARCHER_SPIKE", "UNIT_CATAPULT")


def assess_timing_war_pivot(
    state: GameState,
    profile: CivProfile,
) -> TimingWarAssessment:
    """Decide whether to execute or continue a Timing-War breakout against a reachable rival."""
    del profile
    if not state.my_cities:
        return TimingWarAssessment(False, None, None, "NONE", None, False, "아군 도시 없음")

    spike_label, siege_unit = _detect_power_spike(state)
    my_mil = max(1, state.my_military_strength)
    cap = state.my_cities[0]

    # Case 1: Already at war with a major rival whose city we can see -> coordinate siege!
    war_rivals = {r.player_id: r for r in state.met_major_rivals if r.at_war}
    if war_rivals:
        war_cities = [c for c in state.revealed_foreign_cities if c.owner_id in war_rivals]
        if war_cities:
            target_city = min(
                war_cities,
                key=lambda c: hex_distance(c.coord, cap.coord, map_width=state.map_width, wrap_x=state.wrap_x),
            )
            return TimingWarAssessment(
                active=True,
                target_player_id=target_city.owner_id,
                target_city=target_city,
                power_spike=spike_label,
                required_siege_unit=siege_unit if target_city.max_wall_hp > 0 else None,
                should_declare_war_now=False,
                rationale=f"교전 중 공성 목표 {target_city.name} ({spike_label}) — 포위 및 사전 약탈 실행",
            )

    # Case 2: Cramped spawn (T55-125, <=4 cities) -> pick weakest reachable non-friend/non-ally neighbor!
    cramped = 55 <= state.standard_turn <= 125 and len(state.my_cities) <= 4
    if not cramped:
        return TimingWarAssessment(False, None, None, spike_label, None, False, "평화 스노우볼 충분 (도시 수 정상)")

    best_target: tuple[float, int, CityState] | None = None
    for rival in state.met_major_rivals:
        if rival.is_friend or rival.is_ally or rival.at_war:
            continue
        # Safety gate: never suicide-declare into >1.35x military unless we have clear parity/edge!
        if my_mil < rival.military_strength * 0.75:
            continue
        r_cities = [c for c in state.revealed_foreign_cities if c.owner_id == rival.player_id]
        if not r_cities:
            continue
        nearest = min(
            r_cities,
            key=lambda c: hex_distance(c.coord, cap.coord, map_width=state.map_width, wrap_x=state.wrap_x),
        )
        dist = hex_distance(nearest.coord, cap.coord, map_width=state.map_width, wrap_x=state.wrap_x)
        if dist > 14:
            continue
        wall_penalty = 20.0 if nearest.max_wall_hp >= 200 else (8.0 if nearest.max_wall_hp > 0 else 0.0)
        score = (
            (my_mil / max(1.0, float(rival.military_strength))) * 50.0
            + nearest.population * 3.0
            + len(nearest.districts) * 8.0
            - dist * 2.5
            - wall_penalty
        )
        if best_target is None or score > best_target[0]:
            best_target = (score, rival.player_id, nearest)

    if best_target is None:
        return TimingWarAssessment(
            False, None, None, spike_label, None, False, "협소 입지이나 군사력 우위·사거리 충족 목표 없음 (군비 증강 대기)"
        )

    _sc, target_pid, target_city = best_target
    combat_ready = sum(
        1
        for u in state.my_units
        if not u.is_civilian and max(u.combat_strength, u.ranged_strength, u.bombard_strength) >= 20
    )
    needs_siege = target_city.max_wall_hp > 0
    has_siege = any(
        u.unit_type in {"UNIT_BATTERING_RAM", "UNIT_SIEGE_TOWER", "UNIT_CATAPULT", "UNIT_TREBUCHET", "UNIT_BOMBARD", "UNIT_ARTILLERY"}
        for u in state.my_units
    )
    ready_to_declare = combat_ready >= 4 and (not needs_siege or has_siege)

    return TimingWarAssessment(
        active=True,
        target_player_id=target_pid,
        target_city=target_city,
        power_spike=spike_label,
        required_siege_unit=siege_unit if (needs_siege and not has_siege) else None,
        should_declare_war_now=ready_to_declare,
        rationale=(
            f"협소 입지 타이밍 전쟁 피벗 ({spike_label}): 대상 {target_city.name} "
            f"[병력 {combat_ready}기, 공성준비={'완료' if (not needs_siege or has_siege) else '공성유닛 필요'}]"
        ),
    )


def plan_siege_and_pillage_actions(
    state: GameState,
    assessment: TimingWarAssessment,
    *,
    already_handled_units: frozenset[int] = frozenset(),
    assigned_city_ids: frozenset[int] = frozenset(),
) -> tuple[list[Action], list[DecisionTrace], set[int], set[int]]:
    """Coordinate War declaration, Siege unit production, Pillage-before-Capture, and Encirclement."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_units: set[int] = set()
    handled_cities: set[int] = set()

    if not assessment.active or assessment.target_player_id is None or assessment.target_city is None:
        return actions, traces, handled_units, handled_cities

    target_pid = assessment.target_player_id
    target_city = assessment.target_city

    # 1. Queue required siege unit if target city has walls and we lack siege support
    if assessment.required_siege_unit is not None:
        idle_cities = [
            c
            for c in state.my_cities
            if c.city_id not in assigned_city_ids and not c.current_production
        ]
        if idle_cities:
            prod_city = max(idle_cities, key=lambda c: c.yields.production)
            s_act = CitySetProductionAction(
                city_id=prod_city.city_id,
                item_kind="UNIT",
                item_type=assessment.required_siege_unit,
            )
            actions.append(s_act)
            handled_cities.add(prod_city.city_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="TIMING_WAR",
                    subject=f"Siege Support: {prod_city.name}",
                    chosen=CandidateEval(
                        action=s_act,
                        score=190.0,
                        components={"target_wall_hp": float(target_city.max_wall_hp)},
                        rationale=f"성벽 돌파용 공성 유닛 생산: {assessment.required_siege_unit} (목표 {target_city.name})",
                    ),
                )
            )

    # 2. Declare Timing War once assault stack + siege unit are ready!
    if assessment.should_declare_war_now:
        war_act = DeclareWarAction(target_player_id=target_pid, war_type="FORMAL_WAR")
        actions.append(war_act)
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="TIMING_WAR",
                subject=f"Timing War -> Player #{target_pid} ({target_city.name})",
                chosen=CandidateEval(
                    action=war_act,
                    score=205.0,
                    components={"my_cities": float(len(state.my_cities))},
                    rationale=assessment.rationale,
                ),
            )
        )

    # 3. Pillage-Before-Capture & Siege Encirclement when at war (or declaring now)
    at_war_now = assessment.should_declare_war_now or any(
        r.player_id == target_pid and r.at_war for r in state.met_major_rivals
    )
    if not at_war_now:
        return actions, traces, handled_units, handled_cities

    free_combat = [
        u
        for u in state.my_units
        if not u.is_civilian
        and u.moves_remaining > 0
        and u.unit_id not in already_handled_units
    ]

    # 3A. Pillage unpillaged enemy districts/improvements BEFORE capturing the city!
    for unit in free_combat:
        tile = state.tile_at(unit.coord)
        if (
            tile is not None
            and tile.owner_id == target_pid
            and not tile.is_pillaged
            and (tile.district is not None or tile.improvement is not None)
            and tile.coord != target_city.coord
        ):
            p_act = UnitPillageAction(unit_id=unit.unit_id)
            actions.append(p_act)
            handled_units.add(unit.unit_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="TIMING_WAR",
                    subject=f"Pillage Before Capture: {unit.unit_type} #{unit.unit_id}",
                    chosen=CandidateEval(
                        action=p_act,
                        score=165.0,
                        components={"pillage_burst": 165.0},
                        rationale=f"점령 전 약탈 보너스 회수 ({tile.district or tile.improvement}) @({tile.coord.x},{tile.coord.y})",
                    ),
                )
            )

    # 3B. Establish full City Siege (stop +20 HP/turn regen) by moving melee into open adjacent ring
    already_besieged = is_city_besieged_by_units(
        target_city.coord,
        state.my_units,
        state.tiles,
        map_width=state.map_width,
        map_height=state.map_height,
        wrap_x=state.wrap_x,
    )
    if not already_besieged:
        ring = [
            nb
            for nb in target_city.coord.neighbors(
                map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
            )
            if (t := state.tile_at(nb)) is not None and not t.is_water and not t.is_mountain
        ]
        occupied = {u.coord for u in state.my_units} | {e.coord for e in state.visible_enemy_units}
        open_ring = [c for c in ring if c not in occupied]
        for unit in free_combat:
            if unit.unit_id in handled_units or unit.ranged_strength > 0 or not open_ring:
                continue
            goal = min(
                open_ring,
                key=lambda c: hex_distance(unit.coord, c, map_width=state.map_width, wrap_x=state.wrap_x),
            )
            d = hex_distance(unit.coord, goal, map_width=state.map_width, wrap_x=state.wrap_x)
            if 1 <= d <= 3:
                step = _step_toward(unit, goal, state, occupied)
                if step is not None:
                    actions.append(UnitMoveAction(unit_id=unit.unit_id, target=step))
                    handled_units.add(unit.unit_id)
                    occupied.add(step)
                    if step in open_ring:
                        open_ring.remove(step)

    return actions, traces, handled_units, handled_cities


def evaluate_city_capture(city: CityState, state: GameState) -> tuple[CityCaptureDecisionAction, DecisionTrace]:
    """Decide KEEP vs RAZE on enemy city capture based on value vs Loyalty collapse risk."""
    del state
    if city.is_capital:
        act = CityCaptureDecisionAction(city_id=city.city_id, decision="KEEP")
        return act, DecisionTrace(
            turn=0,
            subsystem="TIMING_WAR",
            subject=f"Capture Decision: {city.name}",
            chosen=CandidateEval(action=act, score=100.0, rationale="수도 도시는 파괴 불가 — 즉시 점령 유지(KEEP)"),
        )

    keep_score = (
        city.population * 12.0
        + len(city.districts) * 35.0
        + len(city.buildings) * 10.0
        + (0.0 if city.loyalty_per_turn >= -12.0 else (city.loyalty_per_turn + 12.0) * 6.0)
    )
    decision: str = "KEEP" if keep_score >= 35.0 else "RAZE"
    act = CityCaptureDecisionAction(
        city_id=city.city_id,
        decision="KEEP" if decision == "KEEP" else "RAZE",
    )
    trace = DecisionTrace(
        turn=0,
        subsystem="TIMING_WAR",
        subject=f"Capture Decision: {city.name}",
        chosen=CandidateEval(
            action=act,
            score=round(keep_score, 1),
            components={"keep_score": round(keep_score, 1), "loyalty_pt": city.loyalty_per_turn},
            rationale=(
                f"점령 유지(KEEP): 인구 {city.population}, 구획 {len(city.districts)}개 가치 충분"
                if decision == "KEEP"
                else f"도시 파괴(RAZE): 저가치({city.population}인구/구획 {len(city.districts)}) + 극심한 충성도 압박({city.loyalty_per_turn:+.1f}/턴)"
            ),
        ),
    )
    return act, trace


def plan_loyalty_stabilization(
    state: GameState,
    *,
    already_handled_units: frozenset[int] = frozenset(),
) -> tuple[list[Action], list[DecisionTrace], set[int], set[int]]:
    """Stabilize newly conquered or low-loyalty cities (Victor +8, Garrison, Monument)."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_cities: set[int] = set()
    handled_units: set[int] = set()

    unstable = [
        c
        for c in state.my_cities
        if c.loyalty < 75.0 or c.loyalty_per_turn < -1.0
    ]
    if not unstable:
        return actions, traces, handled_cities, handled_units

    unstable.sort(key=lambda c: (c.loyalty, c.loyalty_per_turn))
    victor_in_use = any(c.governor_type == "GOVERNOR_THE_DEFENDER" for c in state.my_cities)

    for city in unstable:
        # 1. Assign Victor (establishes in 3 turns -> +8 Loyalty/turn!) if city has no Governor
        if city.governor_type is None and not victor_in_use:
            gov_act = AppointGovernorAction(
                governor_type="GOVERNOR_THE_DEFENDER", city_id=city.city_id
            )
            actions.append(gov_act)
            victor_in_use = True
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="LOYALTY_STABILIZER",
                    subject=f"Victor -> {city.name} (충성도 {city.loyalty:.0f}, {city.loyalty_per_turn:+.1f}/턴)",
                    chosen=CandidateEval(
                        action=gov_act,
                        score=210.0,
                        components={"victor_loyalty": 8.0, "turns_to_establish": 3.0},
                        rationale="충성도 붕괴 방어: 빅토르 총독 즉시 파견 (3턴 부임, +8 충성도/턴)",
                    ),
                )
            )

        # 2. Move nearest idle combat unit into City Center for Garrison (+2 / +5 Limitanei)
        has_garrison = any(
            not u.is_civilian and u.coord == city.coord for u in state.my_units
        )
        if not has_garrison:
            candidates = [
                u
                for u in state.my_units
                if not u.is_civilian
                and u.moves_remaining > 0
                and u.unit_id not in already_handled_units
                and u.unit_id not in handled_units
                and hex_distance(u.coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 2
            ]
            if candidates:
                guard = min(
                    candidates,
                    key=lambda u: hex_distance(
                        u.coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x
                    ),
                )
                step = _step_toward(guard, city.coord, state, set())
                if step is not None:
                    actions.append(UnitMoveAction(unit_id=guard.unit_id, target=step))
                    handled_units.add(guard.unit_id)

        # 3. Queue Monument (+1/+2 Loyalty) or Bread & Circuses if idle
        if not city.current_production:
            if "BUILDING_MONUMENT" not in city.buildings:
                m_act = CitySetProductionAction(
                    city_id=city.city_id, item_kind="BUILDING", item_type="BUILDING_MONUMENT"
                )
                actions.append(m_act)
                handled_cities.add(city.city_id)
            elif "DISTRICT_ENTERTAINMENT_COMPLEX" in city.districts:
                bc_act = CitySetProductionAction(
                    city_id=city.city_id,
                    item_kind="PROJECT",
                    item_type="PROJECT_BREAD_AND_CIRCUSES",
                )
                actions.append(bc_act)
                handled_cities.add(city.city_id)

    return actions, traces, handled_cities, handled_units


def _step_toward(
    unit: UnitState, goal: HexCoord, state: GameState, occupied: set[HexCoord]
) -> HexCoord | None:
    best: HexCoord | None = None
    best_d = hex_distance(unit.coord, goal, map_width=state.map_width, wrap_x=state.wrap_x)
    for nb in unit.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb != goal and nb in occupied:
            continue
        t: TileState | None = state.tile_at(nb)
        if t is None or tile_movement_cost(t) is None:
            continue
        d = hex_distance(nb, goal, map_width=state.map_width, wrap_x=state.wrap_x)
        if d < best_d:
            best_d = d
            best = nb
    return best
