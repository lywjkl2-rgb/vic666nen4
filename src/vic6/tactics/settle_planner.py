"""Turn 1-2 Capital & Early City Settle Optimizer (Full-DLC + Monopolies aware).

Evaluates current and 1-2 turn reachable settle sites using exact Civ 6 mechanics:
- City Center yield floor (Plains Hills 2F/2P permanent +1 Prod snowball!)
- Settling on Luxury resources (instant amenity + sellable luxury without tech delay)
- Fresh Water (+3 Housing) vs Coast (+1) vs Dry (0) — overridden for Maya!
- Inner-ring (ring 1) top-2 workable tile quality & ring-2 growth/chops
- Monopolies & Corporations duplicate luxury clustering (>=2 copies -> early Industry!)
- Full-DLC CivProfile modifiers (Russia/Canada Tundra, Mali Desert, Maya 6-tile, Vietnam
  woods/rainforest/marsh requirement, Bull Moose Appeal, Kupe ocean start)
- Legal 4-tile minimum city spacing from all known cities
- Turn-delay snowball penalty so the Settler only moves when the upgrade clearly pays off.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from vic6.domain.actions import Action, UnitFoundCityAction, UnitMoveAction
from vic6.domain.hex_grid import HexCoord, hex_disk, hex_distance
from vic6.domain.state import GameState, TileState, UnitState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES
from vic6.tactics.combat_math import tile_movement_cost


@dataclass(frozen=True, slots=True)
class SettleSiteEvaluation:
    coord: HexCoord
    turns_to_settle: int
    total_score: float
    components: dict[str, float]
    rationale: str


def _base_terrain_yields(tile: TileState) -> tuple[float, float]:
    """Return base (food, prod) of terrain + hills AFTER feature removal (settling clears woods/jungle/marsh)."""
    t = tile.terrain.upper()
    if t == "TERRAIN_GRASS":
        food, prod = 2.0, 0.0
    elif t == "TERRAIN_PLAINS":
        food, prod = 1.0, 1.0
    elif t == "TERRAIN_TUNDRA":
        food, prod = 1.0, 0.0
    elif t == "TERRAIN_DESERT":
        food, prod = 0.0, 0.0
    else:
        food, prod = 0.0, 0.0
    if tile.is_hills:
        prod += 1.0
    return (food, prod)


def _tile_work_score(tile: TileState, profile: CivProfile) -> float:
    """Evaluate a workable ring-1/ring-2 tile's early-game value."""
    if tile.is_mountain:
        return 2.0 if profile.settle_modifiers.mountain_priority > 0.5 else 0.0
    if tile.is_water:
        return 2.5 if tile.resource else 1.0

    # If exact tile yields were reported by Lua, use them; otherwise infer from terrain/hills/feature.
    if tile.yields.total() > 0:
        f = tile.yields.food
        p = tile.yields.production
        extra = (
            tile.yields.science * 1.6
            + tile.yields.culture * 1.6
            + tile.yields.faith * 1.2
            + tile.yields.gold * 0.45
        )
    else:
        f, p = _base_terrain_yields(tile)
        if tile.feature == "FEATURE_FOREST":
            p += 1.0
        elif tile.feature in {"FEATURE_JUNGLE", "FEATURE_MARSH"}:
            f += 1.0
        extra = 0.0
        if tile.resource in LUXURY_INDUSTRY_BONUSES:
            extra += 1.4

    # Early game values Food & Production heavily (2F2P or 3F1P are gold standard).
    score = f * 1.35 + p * 1.55 + extra
    if f >= 2.0 and p >= 2.0:
        score += 2.2  # 2F2P god tile bonus
    elif f >= 3.0 and p >= 1.0:
        score += 1.8  # 3F1P fast-pop bonus

    # Civ-specific tile value adjustments
    if tile.terrain == "TERRAIN_TUNDRA" and profile.settle_modifiers.tundra_bonus > 0:
        score += 2.5 * profile.settle_modifiers.tundra_bonus
    if tile.terrain == "TERRAIN_DESERT" and profile.settle_modifiers.desert_bonus > 0:
        score += 2.2 * profile.settle_modifiers.desert_bonus
    if tile.appeal >= 4 and profile.settle_modifiers.appeal_priority > 0:
        score += 3.5 * profile.settle_modifiers.appeal_priority

    return score


def is_legal_settle_tile(coord: HexCoord, state: GameState) -> bool:
    """Check Civ 6 legal city-founding rules (passable land, unowned, distance >= 4 from all cities)."""
    tile = state.tile_at(coord)
    if tile is None or tile.is_water or tile.is_mountain:
        return False
    if tile.owner_id is not None and tile.owner_id != state.empire.player_id:
        return False

    all_cities = (*state.my_cities, *state.revealed_foreign_cities)
    for city in all_cities:
        if hex_distance(coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 3:
            return False
    return True


def evaluate_settle_site(
    coord: HexCoord,
    state: GameState,
    profile: CivProfile,
    *,
    turns_to_settle: int = 0,
) -> SettleSiteEvaluation:
    """Score one legal settle hex with full Stockfish-style component breakdown."""
    tile = state.tile_at(coord)
    assert tile is not None

    # 1. City Center Floor Bonus (Plains Hills 2F/2P = +8.5!)
    base_f, base_p = _base_terrain_yields(tile)
    cc_food = max(2.0, base_f)
    cc_prod = max(1.0, base_p)
    cc_score = (cc_food - 2.0) * 5.0 + (cc_prod - 1.0) * 8.5

    # Instant Luxury on city center (no tech/builder charge needed!)
    lux_on_cc = 0.0
    if tile.resource in LUXURY_INDUSTRY_BONUSES:
        lux_on_cc = 6.5 * LUXURY_INDUSTRY_BONUSES[tile.resource].strategic_weight
    # Avoid destroying Woods for Bull Moose Teddy / Vietnam if avoidable
    feature_loss_pen = 0.0
    if tile.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE"}:
        if profile.settle_modifiers.appeal_priority >= 0.8 and tile.appeal >= 4:
            feature_loss_pen = -5.0
        elif profile.district_rules.require_feature_woods_rainforest_marsh:
            feature_loss_pen = -2.5

    # 2. Fresh Water / Coastal Housing
    if profile.settle_modifiers.no_fresh_water_housing:
        water_score = 0.0  # Maya ignores fresh water housing!
    elif tile.is_fresh_water:
        water_score = 14.0
    elif tile.is_coastal_land:
        water_score = 4.5 + 4.5 * profile.settle_modifiers.coastal_priority
    else:
        water_score = -6.0

    if tile.is_coastal_land and profile.settle_modifiers.coastal_priority >= 0.8:
        water_score += 5.0  # Portugal / Phoenicia / Maori coastal priority

    # 3. Inner Ring (Ring 1) top-2 worked tiles & Ring 2 potential
    ring1_coords = hex_disk(
        coord,
        1,
        include_center=False,
        map_width=state.map_width,
        map_height=state.map_height,
        wrap_x=state.wrap_x,
    )
    ring1_scores = sorted(
        (
            _tile_work_score(t, profile)
            for c in ring1_coords
            if (t := state.tile_at(c)) is not None
        ),
        reverse=True,
    )
    inner_ring_score = sum(ring1_scores[:2]) * 1.4 + sum(ring1_scores[2:4]) * 0.45

    ring2_coords = hex_disk(
        coord,
        2,
        include_center=False,
        map_width=state.map_width,
        map_height=state.map_height,
        wrap_x=state.wrap_x,
    )
    # 4. Monopolies & Corporations Duplicate Luxury Synergy (within 2 rings)
    lux_counter: Counter[str] = Counter()
    if tile.resource in LUXURY_INDUSTRY_BONUSES:
        lux_counter[tile.resource] += 1
    vietnam_district_tiles = 0
    for c in ring2_coords:
        t2 = state.tile_at(c)
        if t2 is None:
            continue
        if t2.resource in LUXURY_INDUSTRY_BONUSES:
            lux_counter[t2.resource] += 1
        if t2.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE", "FEATURE_MARSH"}:
            vietnam_district_tiles += 1

    monopoly_score = 0.0
    if state.modes.monopolies_and_corporations:
        for lux_name, cnt in lux_counter.items():
            w = LUXURY_INDUSTRY_BONUSES[lux_name].strategic_weight
            if cnt >= 2:
                monopoly_score += (5.0 + 3.0 * (cnt - 2)) * w
            else:
                monopoly_score += 1.5 * w

    # 5. Civ-Specific Macro Modifiers (Maya 6-tile capital radius, Vietnam features)
    civ_score = feature_loss_pen
    if profile.settle_modifiers.capital_six_tile_bonus and state.my_cities:
        cap = next((c for c in state.my_cities if c.is_capital), state.my_cities[0])
        d_cap = hex_distance(coord, cap.coord, map_width=state.map_width, wrap_x=state.wrap_x)
        civ_score += 9.0 if d_cap <= 6 else -10.0
    if profile.district_rules.require_feature_woods_rainforest_marsh and vietnam_district_tiles < 2:
        civ_score -= 8.0

    # 6. Turn-delay snowball penalty
    delay_penalty = -6.5 * turns_to_settle

    components = {
        "city_center": round(cc_score + lux_on_cc, 2),
        "water_housing": round(water_score, 2),
        "inner_ring": round(inner_ring_score, 2),
        "monopoly_lux": round(monopoly_score, 2),
        "civ_synergy": round(civ_score, 2),
        "turn_delay": round(delay_penalty, 2),
    }
    total = round(sum(components.values()), 2)

    tags: list[str] = []
    if cc_prod >= 2.0:
        tags.append("평원언덕 2식2생 도심")
    if tile.resource in LUXURY_INDUSTRY_BONUSES:
        tags.append(f"사치({tile.resource}) 직정착")
    if tile.is_fresh_water:
        tags.append("담수(+3주거)")
    elif tile.is_coastal_land:
        tags.append("해안(+1주거)")
    if monopoly_score >= 5.0:
        tags.append("독점 산업자원 클러스터")
    if turns_to_settle > 0:
        tags.append(f"{turns_to_settle}턴 이동")

    rationale = (
        f"좌표 ({coord.x},{coord.y}) 정착: " + (", ".join(tags) if tags else "표준 입지")
    )
    return SettleSiteEvaluation(
        coord=coord,
        turns_to_settle=turns_to_settle,
        total_score=total,
        components=components,
        rationale=rationale,
    )


def _is_passable_for_settler(
    coord: HexCoord,
    state: GameState,
    *,
    allow_water: bool,
    open_owners: set[int],
    enemy_coords: set[HexCoord],
) -> bool:
    t = state.tile_at(coord)
    if t is None or t.is_mountain:
        return False
    if t.is_water and not allow_water:
        return False
    if coord in enemy_coords:
        return False
    return not (t.owner_id is not None and t.owner_id not in open_owners)


def _bfs_settler_paths(
    settler: UnitState,
    state: GameState,
    *,
    allow_water: bool,
    max_depth: int,
    reserved_step_coords: set[HexCoord] | None = None,
) -> dict[HexCoord, tuple[int, HexCoord]]:
    """Compute shortest obstacle-free paths (`coord -> (steps, first_step)`) for a Settler.

    Respects mountains, water (unless `allow_water`), enemy units, closed foreign borders,
    and avoids stepping onto another civilian or within 1 tile of a visible enemy on step 1.
    """
    from collections import deque

    open_owners: set[int] = {state.empire.player_id}
    for p in state.players:
        if p.at_war or p.open_borders_to_us:
            open_owners.add(p.player_id)

    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    blocked_first: set[HexCoord] = {
        u.coord
        for u in state.my_units
        if u.is_civilian
        and u.unit_type not in ("UNIT_TRADER", "UNIT_SPY")
        and u.unit_id != settler.unit_id
        and u.coord != settler.coord
    }
    if reserved_step_coords:
        blocked_first |= reserved_step_coords

    visited: dict[HexCoord, tuple[int, HexCoord]] = {settler.coord: (0, settler.coord)}
    queue: deque[tuple[HexCoord, int, HexCoord]] = deque()

    for nb in settler.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb in blocked_first:
            continue
        if not _is_passable_for_settler(
            nb, state, allow_water=allow_water, open_owners=open_owners, enemy_coords=enemy_coords
        ):
            continue
        if any(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 1
            for e in enemy_combat
        ):
            continue
        visited[nb] = (1, nb)
        queue.append((nb, 1, nb))

    while queue:
        cur, dist, first_step = queue.popleft()
        if dist >= max_depth:
            continue
        for nb in cur.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            if nb in visited:
                continue
            if not _is_passable_for_settler(
                nb,
                state,
                allow_water=allow_water,
                open_owners=open_owners,
                enemy_coords=enemy_coords,
            ):
                continue
            visited[nb] = (dist + 1, first_step)
            queue.append((nb, dist + 1, first_step))

    return visited


def plan_settler_action(
    settler: UnitState,
    state: GameState,
    profile: CivProfile,
    *,
    max_search_radius: int | None = None,
    reserved_targets: set[HexCoord] | None = None,
    reserved_step_coords: set[HexCoord] | None = None,
) -> tuple[Action | None, DecisionTrace | None]:
    """Choose the optimal action (Found City now vs BFS-verified Move toward best reachable site)."""
    # Special case: Maori (Kupe) starting on ocean -> steer toward nearest revealed land!
    cur_tile = state.tile_at(settler.coord)
    if cur_tile is not None and cur_tile.is_water:
        land_tiles = [
            t.coord
            for t in state.tiles.values()
            if not t.is_water and not t.is_mountain and is_legal_settle_tile(t.coord, state)
        ]
        if land_tiles:
            target_land = min(
                land_tiles,
                key=lambda c: hex_distance(
                    settler.coord, c, map_width=state.map_width, wrap_x=state.wrap_x
                ),
            )
            step = _first_step_toward(
                settler,
                target_land,
                state,
                allow_water=True,
                reserved_step_coords=reserved_step_coords,
            )
            if step is not None:
                act = UnitMoveAction(unit_id=settler.unit_id, target=step)
                return act, DecisionTrace(
                    turn=state.turn,
                    subsystem="SETTLE_KUPE",
                    subject=f"Unit #{settler.unit_id} (Kupe Settler)",
                    chosen=CandidateEval(
                        action=act,
                        score=10.0,
                        components={"to_land": 10.0},
                        rationale=f"마오리 해상 시작 -> 가장 가까운 육지 ({target_land.x},{target_land.y})로 항해",
                    ),
                )
        return None, None

    # CRITICAL: Unescorted Settlers MUST flee immediately if a hostile combat unit is within 2 tiles!
    # (Unless we can legally found a city right here or are escorted by a friendly combat unit!)
    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    has_escort = any(
        not u.is_civilian and not u.is_religious and u.coord == settler.coord
        for u in state.my_units
    )
    is_expansion = len(state.my_cities) > 0
    if is_expansion and not has_escort and enemy_combat:
        min_enemy_d = min(
            hex_distance(settler.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
            for e in enemy_combat
        )
        if min_enemy_d <= 2:
            if is_legal_settle_tile(settler.coord, state):
                return UnitFoundCityAction(unit_id=settler.unit_id), None
            flee = _flee_from_hostiles(
                settler, enemy_combat, state, reserved_step_coords=reserved_step_coords
            )
            if flee is not None:
                return UnitMoveAction(unit_id=settler.unit_id, target=flee), None

    # CRITICAL: Turn-1 capital Settler (0 cities) searches radius 2 to settle fast,
    # whereas expansion Settlers use true land-BFS (up to 14 steps) so they NEVER chase
    # unreachable islands across water or stall on mountains/closed borders!
    eff_radius = max_search_radius if max_search_radius is not None else (14 if is_expansion else 2)
    taken = reserved_targets or set()
    bfs_paths = _bfs_settler_paths(
        settler,
        state,
        allow_water=False,
        max_depth=eff_radius,
        reserved_step_coords=reserved_step_coords,
    )

    if is_expansion:
        search_coords = list(bfs_paths.keys())
    else:
        search_coords = [
            c
            for c in hex_disk(
                settler.coord,
                eff_radius,
                include_center=True,
                map_width=state.map_width,
                map_height=state.map_height,
                wrap_x=state.wrap_x,
            )
            if c in bfs_paths
        ]

    candidates: list[tuple[SettleSiteEvaluation, HexCoord]] = []
    for coord in search_coords:
        if not is_legal_settle_tile(coord, state):
            continue
        # Don't send two Settlers to the exact same or overlapping (<4) future city site
        if any(
            hex_distance(coord, r, map_width=state.map_width, wrap_x=state.wrap_x) <= 3
            for r in taken
        ):
            continue
        # Avoid walking an unescorted Settler right into visible enemy combat units
        if is_expansion and any(
            hex_distance(coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 2
            for e in enemy_combat
        ):
            continue
        step_dist, first_step = bfs_paths[coord]
        t_obj = state.tile_at(coord)
        if step_dist == 0:
            turns_delay = 0
        elif (
            step_dist == 1
            and t_obj is not None
            and tile_movement_cost(t_obj) == 1.0
            and settler.moves_remaining >= 2.0
        ):
            turns_delay = 0  # Move onto flat tile & settle same turn!
        else:
            turns_delay = max(1, (step_dist + 1) // 2) if is_expansion else step_dist

        ev_site = evaluate_settle_site(coord, state, profile, turns_to_settle=turns_delay)
        if is_expansion and step_dist == 0:
            # Decisively found City #2 as soon as standing on a legal tile (prevents endless wandering!)
            here_bonus = 25.0 if len(state.my_cities) == 1 else 6.0
            ev_site = SettleSiteEvaluation(
                coord=ev_site.coord,
                turns_to_settle=ev_site.turns_to_settle,
                total_score=round(ev_site.total_score + here_bonus, 2),
                components={**ev_site.components, "settle_here_tempo": here_bonus},
                rationale=ev_site.rationale,
            )
        candidates.append((ev_site, first_step))

    if not candidates:
        # Fallback for cramped/fogged starts: march via BFS toward farthest reachable land/fog-frontier!
        if is_expansion:
            best_frontier: tuple[float, HexCoord] | None = None
            for c, (s_dist, f_step) in bfs_paths.items():
                if s_dist <= 0:
                    continue
                min_city_d = min(
                    (
                        hex_distance(c, city.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                        for city in state.my_cities
                    ),
                    default=0,
                )
                adj_fog = sum(
                    1
                    for n2 in c.neighbors(
                        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
                    )
                    if state.tile_at(n2) is None
                )
                sc = float(min_city_d) * 3.0 + float(adj_fog) * 2.5 - float(s_dist) * 0.4
                if best_frontier is None or sc > best_frontier[0]:
                    best_frontier = (sc, f_step)
            if best_frontier is not None:
                return UnitMoveAction(unit_id=settler.unit_id, target=best_frontier[1]), None
            step = _step_away_from_cities(settler, state, reserved_step_coords=reserved_step_coords)
            if step is not None:
                return UnitMoveAction(unit_id=settler.unit_id, target=step), None
        return None, None

    candidates.sort(key=lambda item: item[0].total_score, reverse=True)
    if reserved_targets is not None:
        reserved_targets.add(candidates[0][0].coord)

    can_settle_here = is_legal_settle_tile(settler.coord, state)

    def _action_for_site(site: SettleSiteEvaluation, f_step: HexCoord) -> Action:
        if site.coord == settler.coord:
            return UnitFoundCityAction(unit_id=settler.unit_id)
        if f_step == settler.coord and can_settle_here:
            return UnitFoundCityAction(unit_id=settler.unit_id)
        return UnitMoveAction(unit_id=settler.unit_id, target=f_step)

    pv = [
        CandidateEval(
            action=_action_for_site(site, f_step),
            score=site.total_score,
            components=site.components,
            rationale=site.rationale,
        )
        for site, f_step in candidates[:3]
    ]
    trace = DecisionTrace(
        turn=state.turn,
        subsystem="SETTLE_PLANNER",
        subject=f"Unit #{settler.unit_id} (Settler)",
        chosen=pv[0],
        alternatives=tuple(pv[1:]),
    )
    return pv[0].action, trace


def _flee_from_hostiles(
    unit: UnitState,
    enemy_combat: list[UnitState],
    state: GameState,
    *,
    reserved_step_coords: set[HexCoord] | None = None,
) -> HexCoord | None:
    """Move an endangered civilian away from nearby hostiles and toward our nearest city."""
    open_owners = {state.empire.player_id} | {
        p.player_id for p in state.players if p.at_war or p.open_borders_to_us
    }
    other_civs = {
        u.coord
        for u in state.my_units
        if u.is_civilian and u.unit_type not in ("UNIT_TRADER", "UNIT_SPY") and u.unit_id != unit.unit_id
    }
    if reserved_step_coords:
        other_civs |= reserved_step_coords
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    best: HexCoord | None = None
    best_score = -999.0
    for nb in unit.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb in other_civs:
            continue
        if not _is_passable_for_settler(
            nb, state, allow_water=False, open_owners=open_owners, enemy_coords=enemy_coords
        ):
            continue
        min_e = min(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
            for e in enemy_combat
        )
        min_c = min(
            (
                hex_distance(nb, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for c in state.my_cities
            ),
            default=0,
        )
        sc = float(min_e) * 10.0 - float(min_c) * 1.5
        if sc > best_score:
            best_score = sc
            best = nb
    return best


def _step_away_from_cities(
    unit: UnitState,
    state: GameState,
    *,
    reserved_step_coords: set[HexCoord] | None = None,
) -> HexCoord | None:
    """Step an expansion Settler outward from existing cities onto a safe passable tile."""
    open_owners = {state.empire.player_id} | {
        p.player_id for p in state.players if p.at_war or p.open_borders_to_us
    }
    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    other_civs = {
        u.coord
        for u in state.my_units
        if u.is_civilian and u.unit_type not in ("UNIT_TRADER", "UNIT_SPY") and u.unit_id != unit.unit_id
    }
    if reserved_step_coords:
        other_civs |= reserved_step_coords
    best: HexCoord | None = None
    best_dist = -1
    for nb in unit.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb in other_civs:
            continue
        if not _is_passable_for_settler(
            nb, state, allow_water=False, open_owners=open_owners, enemy_coords=enemy_coords
        ):
            continue
        if any(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 1
            for e in enemy_combat
        ):
            continue
        min_c = min(
            (
                hex_distance(nb, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for c in state.my_cities
            ),
            default=0,
        )
        if min_c > best_dist:
            best_dist = min_c
            best = nb
    return best


def _first_step_toward(
    unit: UnitState,
    goal: HexCoord,
    state: GameState,
    *,
    allow_water: bool,
    reserved_step_coords: set[HexCoord] | None = None,
) -> HexCoord | None:
    open_owners = {state.empire.player_id} | {
        p.player_id for p in state.players if p.at_war or p.open_borders_to_us
    }
    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    other_civs = {
        u.coord
        for u in state.my_units
        if u.is_civilian
        and u.unit_type not in ("UNIT_TRADER", "UNIT_SPY")
        and u.unit_id != unit.unit_id
        and u.coord != unit.coord
    }
    if reserved_step_coords:
        other_civs |= reserved_step_coords
    best: HexCoord | None = None
    best_dist = 9999
    for nb in unit.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        if nb in other_civs:
            continue
        if not _is_passable_for_settler(
            nb, state, allow_water=allow_water, open_owners=open_owners, enemy_coords=enemy_coords
        ):
            continue
        if any(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 1
            for e in enemy_combat
        ):
            continue
        d = hex_distance(nb, goal, map_width=state.map_width, wrap_x=state.wrap_x)
        if d < best_dist:
            best_dist = d
            best = nb
    return best
