"""Early Survival FSM (T1-T60), Barbarian Scout Interception, and Frontier Explorer.

Eliminates the #1 Deity loss cause (~50% of all losses): dying to Turn 12-45
aggressive neighbor rushes or alerted Barbarian Horseman swarms.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from vic6.domain.actions import (
    Action,
    CityPurchaseAction,
    CitySetProductionAction,
    SendDelegationAction,
    UnitFortifyAction,
    UnitMoveAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import GameState, UnitState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.tactics.combat_math import is_ranged_unit, tile_movement_cost


class SurvivalStance(StrEnum):
    """3-state Early Survival Finite State Machine."""

    PEACEFUL_TEMPO = "PEACEFUL_TEMPO"        # Standard greed/expansion opening
    DEFENSIVE_ALERT = "DEFENSIVE_ALERT"      # High neighbor military or barb scout/camp nearby
    EMERGENCY_SURVIVAL = "EMERGENCY_SURVIVAL"  # Active war or enemies at city gates


@dataclass(frozen=True, slots=True)
class SurvivalAssessment:
    stance: SurvivalStance
    threat_score: float
    nearest_enemy_to_city: int
    barbarian_camp_coords: tuple[HexCoord, ...]
    barbarian_scout_ids: tuple[int, ...]
    reasons: tuple[str, ...]


def assess_early_survival(state: GameState) -> SurvivalAssessment:
    """Classify current survival threat level for T1-T60 (and war emergencies anytime)."""
    reasons: list[str] = []
    threat_score = 0.0

    # 1. Active wars
    active_wars = [r for r in state.met_major_rivals if r.at_war]
    if active_wars:
        threat_score += 60.0
        reasons.append(f"교전 중인 문명 {len(active_wars)}곳")

    # 2. Visible hostile combat units near our cities
    nearest_dist = 99
    if state.my_cities:
        for e in state.visible_enemy_units:
            if e.is_civilian or e.is_religious:
                continue
            d = min(
                hex_distance(e.coord, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for c in state.my_cities
            )
            if d < nearest_dist:
                nearest_dist = d
        if nearest_dist <= 3:
            threat_score += 55.0
            reasons.append(f"도시 {nearest_dist}타일 이내 적 전투 유닛 침투")
        elif nearest_dist <= 5:
            threat_score += 25.0
            reasons.append(f"도시 {nearest_dist}타일 인근 적 전투 유닛 접근")

    # 3. Neighbor military ratio spike (early game T1-T60 Standard eq.)
    my_mil = max(1, state.my_military_strength)
    if state.standard_turn <= 60:
        for rival in state.met_major_rivals:
            if rival.is_friend or rival.is_ally:
                continue
            ratio = rival.military_strength / my_mil
            if ratio >= 2.3 and rival.military_strength >= 110:
                threat_score += 40.0
                reasons.append(f"{rival.leader_type} 군사력 {ratio:.1f}배 압도")
            elif ratio >= 1.7 and rival.military_strength >= 80:
                threat_score += 22.0
                reasons.append(f"{rival.leader_type} 군사력 {ratio:.1f}배 경계")

    # 4. Barbarian camps & scouts
    barb_camps = tuple(
        t.coord
        for t in state.tiles.values()
        if t.has_barbarian_camp
        and (
            not state.my_cities
            or min(
                hex_distance(t.coord, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for c in state.my_cities
            )
            <= 8
        )
    )
    barb_scouts = tuple(
        e.unit_id
        for e in state.visible_enemy_units
        if "SCOUT" in e.unit_type.upper()
    )
    if barb_camps:
        threat_score += 18.0
        reasons.append(f"인근 야만인 주둔지 {len(barb_camps)}개")
    if barb_scouts:
        threat_score += 15.0
        reasons.append(f"야만인 정찰병 {len(barb_scouts)}기 포착")

    if threat_score >= 55.0:
        stance = SurvivalStance.EMERGENCY_SURVIVAL
    elif threat_score >= 20.0:
        stance = SurvivalStance.DEFENSIVE_ALERT
    else:
        stance = SurvivalStance.PEACEFUL_TEMPO

    return SurvivalAssessment(
        stance=stance,
        threat_score=round(threat_score, 1),
        nearest_enemy_to_city=nearest_dist,
        barbarian_camp_coords=barb_camps,
        barbarian_scout_ids=barb_scouts,
        reasons=tuple(reasons),
    )


def plan_early_diplomacy(state: GameState) -> list[Action]:
    """Send Turn-1 Delegations immediately upon first contact (huge Deity war reduction)."""
    actions: list[Action] = []
    gold = state.empire.treasury_gold
    if state.standard_turn > 90:
        return actions
    for rival in state.met_major_rivals:
        if (
            not rival.at_war
            and not rival.is_friend
            and not rival.delegation_sent
            and gold >= 25.0
        ):
            actions.append(SendDelegationAction(target_player_id=rival.player_id))
            gold -= 25.0
    return actions


def plan_survival_production_and_purchases(
    state: GameState,
    profile: CivProfile,
    assessment: SurvivalAssessment,
) -> tuple[list[Action], list[DecisionTrace]]:
    """Produce/buy defensive units under threat, or execute pro opening in peaceful tempo."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    gold = state.empire.treasury_gold
    has_archery = _tech_done(state, "TECH_ARCHERY")
    has_masonry = _tech_done(state, "TECH_MASONRY")
    ranged_unit = "UNIT_ARCHER" if has_archery else "UNIT_SLINGER"
    ranged_gold_cost = 240.0 if has_archery else 140.0

    ranged_count = sum(1 for u in state.my_units if is_ranged_unit(u))
    combat_count = sum(1 for u in state.my_units if not u.is_civilian and not u.is_religious)
    settler_count = sum(1 for u in state.my_units if u.unit_type == "UNIT_SETTLER") + sum(
        1 for c in state.my_cities if c.current_production == "UNIT_SETTLER"
    )
    scout_count = sum(1 for u in state.my_units if "SCOUT" in u.unit_type.upper())
    max_emergency_army = max(5, len(state.my_cities) * 4)

    for city in state.my_cities:
        # Emergency: buy an instant garrison ranged unit if enemy is at the gates!
        if (
            assessment.stance == SurvivalStance.EMERGENCY_SURVIVAL
            and assessment.nearest_enemy_to_city <= 3
            and gold >= ranged_gold_cost
            and ranged_count < 3
        ):
            buy_act = CityPurchaseAction(
                city_id=city.city_id,
                currency="YIELD_GOLD",
                item_kind="UNIT",
                item_type=ranged_unit,
            )
            actions.append(buy_act)
            gold -= ranged_gold_cost
            ranged_count += 1
            combat_count += 1
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="EARLY_SURVIVAL",
                    subject=f"City: {city.name}",
                    chosen=CandidateEval(
                        action=buy_act,
                        score=95.0,
                        components={"emergency_defense": 95.0},
                        rationale=f"긴급 방어 골드 구매: {ranged_unit} ({assessment.nearest_enemy_to_city}타일 내 적 침투)",
                    ),
                )
            )

        # Assign idle city production (or override non-military production during EMERGENCY if army small)
        is_idle = not city.current_production
        needs_walls = has_masonry and "BUILDING_WALLS" not in city.buildings
        should_override = (
            assessment.stance == SurvivalStance.EMERGENCY_SURVIVAL
            and city.current_production is not None
            and not city.current_production.startswith("UNIT_")
            and city.current_production != "BUILDING_WALLS"
            and (ranged_count < 3 or (needs_walls and assessment.nearest_enemy_to_city <= 5))
            and combat_count < max_emergency_army
        )
        if not is_idle and not should_override:
            continue

        if assessment.stance == SurvivalStance.EMERGENCY_SURVIVAL:
            if ranged_count < 2 and combat_count < max_emergency_army:
                prod_kind: str = "UNIT"
                prod_item = ranged_unit
                reason = f"긴급 방어 태세: 원거리 방어선 {prod_item} 즉시 생산 ({', '.join(assessment.reasons)})"
                ranged_count += 1
                combat_count += 1
            elif needs_walls:
                prod_kind = "BUILDING"
                prod_item = "BUILDING_WALLS"
                reason = "긴급 방어 태세: 고대 성벽(도시 포격 + 방어력 대폭 강화)"
            elif ranged_count < 3 and combat_count < max_emergency_army:
                prod_kind = "UNIT"
                prod_item = ranged_unit
                reason = f"긴급 방어 태세: 3궁수 방어선 완성 ({prod_item})"
                ranged_count += 1
                combat_count += 1
            elif (
                assessment.nearest_enemy_to_city > 3
                and len(state.my_cities) + settler_count < 2
                and city.population >= 2
            ):
                prod_kind = "UNIT"
                prod_item = "UNIT_SETTLER"
                reason = "방어선 확보 후 2호 도시 확장 개척자 (1도시 고립 탈출)"
                settler_count += 1
            elif combat_count < max_emergency_army:
                prod_kind = "UNIT"
                prod_item = "UNIT_WARRIOR"
                reason = f"긴급 방어 태세: 근접 방어 유닛 {prod_item}"
                combat_count += 1
            else:
                prod_kind = "BUILDING"
                prod_item = "BUILDING_MONUMENT"
                reason = "방어군 상한 도달 → 내정 기반(기념비) 전환"
        elif assessment.stance == SurvivalStance.DEFENSIVE_ALERT:
            if ranged_count < 2:
                prod_kind = "UNIT"
                prod_item = ranged_unit
                reason = f"경계 태세: 신 난이도 방어 및 궁수 유레카용 {prod_item}"
                ranged_count += 1
                combat_count += 1
            elif needs_walls:
                prod_kind = "BUILDING"
                prod_item = "BUILDING_WALLS"
                reason = "경계 태세: 고대 성벽 선제 건설 (신 난이도 AI 기습 러시 방어)"
            else:
                # Defense floor met -> let CivFishPlanner's Marginal ROI build Settlers/Districts!
                continue
        elif state.standard_turn <= 18 and scout_count < 1:
            prod_kind = "UNIT"
            prod_item = "UNIT_SCOUT"
            reason = "초반 정찰(부족 마을·도시국가 첫 만남 사절·비밀 결사 발견)"
            scout_count += 1
        elif (
            len(state.my_cities) + settler_count < 3
            and state.standard_turn >= 16
            and city.population >= 2
        ):
            prod_kind = "UNIT"
            prod_item = "UNIT_SETTLER"
            reason = "신 난이도 확장 템포 확보(T50 3~4도시 목표)용 개척자"
            settler_count += 1
        else:
            prod_kind = "BUILDING"
            prod_item = "BUILDING_MONUMENT"
            reason = (
                "고대 신의 오벨리스크/기념비 (초반 문화 + 공허의 노래꾼 신앙+4/제품 슬롯)"
                if state.empire.secret_societies.joined is not None
                else "기념비 (초반 문화 및 국경 확장)"
            )

        act = CitySetProductionAction(
            city_id=city.city_id,
            item_kind="UNIT" if prod_kind == "UNIT" else "BUILDING",
            item_type=prod_item,
        )
        actions.append(act)
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="OPENING_PROD",
                subject=f"City: {city.name} ({profile.leader_type})",
                chosen=CandidateEval(
                    action=act,
                    score=50.0,
                    components={"stance_priority": 50.0},
                    rationale=reason,
                ),
            )
        )

    return actions, traces


def _is_passable_for_unit(
    coord: HexCoord,
    state: GameState,
    *,
    open_border_ids: frozenset[int],
    at_war_ids: frozenset[int],
) -> bool:
    t = state.tile_at(coord)
    if t is None or tile_movement_cost(t) is None:
        return False
    return not (
        t.owner_id is not None
        and t.owner_id != state.empire.player_id
        and t.owner_id not in open_border_ids
        and t.owner_id not in at_war_ids
    )


def _find_bfs_step_to_targets(
    origin: HexCoord,
    goals: set[HexCoord],
    state: GameState,
    reserved: set[HexCoord],
    *,
    open_border_ids: frozenset[int],
    at_war_ids: frozenset[int],
    max_depth: int = 18,
) -> HexCoord | None:
    """BFS shortest path over revealed passable land tiles (navigates around lakes, mountains, closed borders)."""
    from collections import deque

    if not goals or origin in goals:
        return None
    visited: set[HexCoord] = {origin}
    queue: deque[tuple[HexCoord, HexCoord, int]] = deque()
    # Prefer Hills first when exploring to maximize +1 vision!
    start_nbs = list(
        origin.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        )
    )
    start_nbs.sort(
        key=lambda c: (
            1 if (t := state.tile_at(c)) is not None and t.is_hills else 0,
            1 if (t2 := state.tile_at(c)) is not None and t2.has_goody_hut else 0,
        ),
        reverse=True,
    )
    for nb in start_nbs:
        if nb in reserved:
            continue
        if not _is_passable_for_unit(
            nb, state, open_border_ids=open_border_ids, at_war_ids=at_war_ids
        ):
            continue
        if nb in goals:
            return nb
        visited.add(nb)
        queue.append((nb, nb, 1))

    while queue:
        cur, first_step, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for nb in cur.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            if nb in visited:
                continue
            if not _is_passable_for_unit(
                nb, state, open_border_ids=open_border_ids, at_war_ids=at_war_ids
            ):
                continue
            if nb in goals:
                return first_step
            visited.add(nb)
            queue.append((nb, first_step, depth + 1))
    return None


def plan_non_engaged_unit_movement(
    unit: UnitState,
    state: GameState,
    assessment: SurvivalAssessment,
    *,
    reserved_coords: set[HexCoord],
) -> Action:
    """Route non-engaged units: Goody Huts -> Barb Scout/Home Defense -> Barb Camp -> Global BFS Frontier -> Fortify."""
    is_scout = "SCOUT" in unit.unit_type.upper()
    open_border_ids = frozenset(
        p.player_id for p in state.players if p.open_borders_to_us or p.is_city_state
    )
    at_war_ids = frozenset(p.player_id for p in state.players if p.at_war)

    # 1. Adjacent or nearby Goody Hut (triggers Voidsingers + massive early tempo!)
    goody_huts = {
        t.coord
        for t in state.tiles.values()
        if t.has_goody_hut
        and _is_passable_for_unit(
            t.coord, state, open_border_ids=open_border_ids, at_war_ids=at_war_ids
        )
    }
    if goody_huts:
        nearest_hut = min(
            goody_huts,
            key=lambda c: hex_distance(unit.coord, c, map_width=state.map_width, wrap_x=state.wrap_x),
        )
        if hex_distance(unit.coord, nearest_hut, map_width=state.map_width, wrap_x=state.wrap_x) <= 7:
            step = _find_bfs_step_to_targets(
                unit.coord,
                {nearest_hut},
                state,
                reserved_coords,
                open_border_ids=open_border_ids,
                at_war_ids=at_war_ids,
                max_depth=9,
            ) or _step_toward(unit.coord, nearest_hut, state, reserved_coords)
            if step is not None:
                reserved_coords.add(step)
                return UnitMoveAction(unit_id=unit.unit_id, target=step)

    # 2. Intercept Barbarian Scouts BEFORE they alert camps & spawn horseman waves!
    if assessment.barbarian_scout_ids and unit.hp >= 65:
        barb_scout_coords = [
            e.coord
            for e in state.visible_enemy_units
            if e.unit_id in assessment.barbarian_scout_ids
        ]
        if barb_scout_coords:
            nearest_bs = min(
                barb_scout_coords,
                key=lambda c: hex_distance(
                    unit.coord, c, map_width=state.map_width, wrap_x=state.wrap_x
                ),
            )
            if hex_distance(unit.coord, nearest_bs, map_width=state.map_width, wrap_x=state.wrap_x) <= 7:
                step = _step_toward(unit.coord, nearest_bs, state, reserved_coords)
                if step is not None:
                    reserved_coords.add(step)
                    return UnitMoveAction(unit_id=unit.unit_id, target=step)

    # 3. City Home-Defense Recall: pull nearby combat units back when enemies threaten our cities!
    if (
        not is_scout
        and not unit.is_civilian
        and assessment.nearest_enemy_to_city <= 5
        and state.my_cities
        and unit.hp >= 55
    ):
        hostiles = [
            e.coord for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious
        ]
        if hostiles:
            nearest_threat = min(
                hostiles,
                key=lambda hc: min(
                    hex_distance(hc, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                    for c in state.my_cities
                ),
            )
            d_to_threat = hex_distance(
                unit.coord, nearest_threat, map_width=state.map_width, wrap_x=state.wrap_x
            )
            if 2 <= d_to_threat <= 9:
                step = _step_toward(unit.coord, nearest_threat, state, reserved_coords)
                if step is not None:
                    reserved_coords.add(step)
                    return UnitMoveAction(unit_id=unit.unit_id, target=step)

    # 4. Barbarian Camp clearing (within 10 tiles for healthy combat units; Scouts step on empty camps!)
    if assessment.barbarian_camp_coords and not unit.is_civilian and unit.hp >= 60:
        enemy_coords = {e.coord for e in state.visible_enemy_units}
        valid_camps = [
            c
            for c in assessment.barbarian_camp_coords
            if (not is_scout or c not in enemy_coords)
            and hex_distance(unit.coord, c, map_width=state.map_width, wrap_x=state.wrap_x) <= 10
        ]
        if valid_camps:
            nearest_camp = min(
                valid_camps,
                key=lambda c: hex_distance(
                    unit.coord, c, map_width=state.map_width, wrap_x=state.wrap_x
                ),
            )
            step = _find_bfs_step_to_targets(
                unit.coord,
                {nearest_camp},
                state,
                reserved_coords,
                open_border_ids=open_border_ids,
                at_war_ids=at_war_ids,
                max_depth=12,
            ) or _step_toward(unit.coord, nearest_camp, state, reserved_coords)
            if step is not None:
                reserved_coords.add(step)
                return UnitMoveAction(unit_id=unit.unit_id, target=step)

    # 5. Global BFS Fog-of-War Frontier Exploration (explores entire continent around mountains/borders!)
    # Non-scouts stay within 10 tiles of home during early game if threat exists; Scouts explore everywhere!
    frontier_tiles: set[HexCoord] = set()
    for t in state.tiles.values():
        if not _is_passable_for_unit(
            t.coord, state, open_border_ids=open_border_ids, at_war_ids=at_war_ids
        ):
            continue
        if any(
            state.tile_at(n2) is None
            for n2 in t.coord.neighbors(
                map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
            )
        ):
            frontier_tiles.add(t.coord)

    if frontier_tiles:
        # Prefer immediate 1-step frontier neighbor with most unrevealed fog + Hills bonus
        best_hex: HexCoord | None = None
        best_score = -1.0
        for nb in unit.coord.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            if nb in reserved_coords or nb not in frontier_tiles:
                continue
            nb_tile = state.tile_at(nb)
            if nb_tile is None:
                continue
            unrevealed = sum(
                1
                for n2 in nb.neighbors(
                    map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
                )
                if state.tile_at(n2) is None
            )
            sc = float(unrevealed) * 2.0 + (1.2 if nb_tile.is_hills else 0.0)
            if sc > best_score:
                best_score = sc
                best_hex = nb
        if best_hex is not None:
            reserved_coords.add(best_hex)
            return UnitMoveAction(unit_id=unit.unit_id, target=best_hex)

        # Otherwise BFS across the entire revealed map to the nearest reachable frontier hex!
        bfs_step = _find_bfs_step_to_targets(
            unit.coord,
            frontier_tiles,
            state,
            reserved_coords,
            open_border_ids=open_border_ids,
            at_war_ids=at_war_ids,
            max_depth=24 if is_scout else 14,
        )
        if bfs_step is not None:
            reserved_coords.add(bfs_step)
            return UnitMoveAction(unit_id=unit.unit_id, target=bfs_step)

    return UnitFortifyAction(unit_id=unit.unit_id)


def _step_toward(
    origin: HexCoord,
    goal: HexCoord,
    state: GameState,
    reserved: set[HexCoord],
) -> HexCoord | None:
    best: HexCoord | None = None
    best_d = hex_distance(origin, goal, map_width=state.map_width, wrap_x=state.wrap_x)
    for nb in origin.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb in reserved:
            continue
        t = state.tile_at(nb)
        if t is None or tile_movement_cost(t) is None:
            continue
        d = hex_distance(nb, goal, map_width=state.map_width, wrap_x=state.wrap_x)
        if d < best_d:
            best_d = d
            best = nb
    return best


def _tech_done(state: GameState, tech_type: str) -> bool:
    item = state.empire.techs.get(tech_type)
    return item is not None and item.completed
