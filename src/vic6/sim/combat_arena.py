"""Offline 1UPT Hex Tactical Combat Arena Simulator & Benchmark Suite.

Simulates multi-turn Civilization VI tactical battles with exact combat physics:
- Damage formula `30 * exp(0.04 * dCS) * uniform(0.8, 1.2)`
- Counter-damage on melee, zero counter-damage on ranged/city strikes
- Terrain defense (+3 Hills, +3 Woods/Rainforest, +5 River), Fortify (+3/+6), Flanking/Support
- Exact ZoC stopping & Ranged LoS checks
- Deity AI opponent receiving +4 Combat Strength on every unit

Enables benchmarking `BeamCombatSolver` head-to-head against a Greedy baseline across
dozens of seeded Deity Rush & Skirmish scenarios in seconds.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from vic6.domain.actions import (
    Action,
    CityRangedAttackAction,
    UnitAttackAction,
    UnitFortifyAction,
    UnitHealAction,
    UnitMoveAction,
    UnitRangedAttackAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameState,
    TileState,
    TileVisibility,
    UnitState,
)
from vic6.rules.formulas import expected_combat_damage
from vic6.tactics.beam_solver import BeamCombatSolver
from vic6.tactics.combat_math import (
    has_ranged_line_of_sight,
    is_ranged_unit,
    preview_combat,
    reachable_hexes,
    tile_movement_cost,
    unit_attack_range,
)


@dataclass(frozen=True, slots=True)
class ArenaBattleOutcome:
    scenario: str
    seed: int
    controller: str
    won: bool
    turns_played: int
    friendly_start: int
    friendly_survived: int
    enemies_start: int
    enemies_killed: int
    civilians_survived: int

    @property
    def survival_rate(self) -> float:
        return self.friendly_survived / max(1, self.friendly_start)


@dataclass(frozen=True, slots=True)
class ArenaBenchmarkReport:
    scenario: str
    num_trials: int
    beam_win_rate: float
    greedy_win_rate: float
    beam_survival_rate: float
    greedy_survival_rate: float
    beam_exchange_ratio: float
    greedy_exchange_ratio: float


def _build_arena_tiles(width: int, height: int, rng: random.Random) -> dict[tuple[int, int], TileState]:
    tiles: dict[tuple[int, int], TileState] = {}
    for y in range(height):
        for x in range(width):
            is_hills = rng.random() < 0.28
            feat: str | None = None
            r = rng.random()
            if r < 0.22:
                feat = "FEATURE_FOREST"
            elif r < 0.30:
                feat = "FEATURE_JUNGLE"
            # Place a defensive hill/river ridge near x == 3 for classic Deity city defense
            is_river = x in (3, 4) and 1 <= y <= height - 2
            tiles[(x, y)] = TileState(
                coord=HexCoord(x=x, y=y),
                visibility=TileVisibility.VISIBLE,
                terrain="TERRAIN_PLAINS" if is_hills else "TERRAIN_GRASS",
                feature=feat,
                is_hills=is_hills,
                is_river_adjacent=is_river,
                is_fresh_water=is_river,
            )
    # Keep defender capital tile clear flat/hill
    tiles[(2, 4)] = tiles[(2, 4)].model_copy(update={"is_hills": True, "feature": None})
    return tiles


def build_scenario(scenario: str, seed: int) -> GameState:
    """Create a reproducible Deity tactical combat scenario."""
    rng = random.Random(seed)
    width, height = 10, 8
    tiles = _build_arena_tiles(width, height, rng)

    cities: tuple[CityState, ...]
    friendly: tuple[UnitState, ...]
    enemies: tuple[UnitState, ...]

    if scenario == "deity_5_warrior_rush":
        # Classic T18 Deity Rush: 2 Warriors + 2 Archers (+ City strike) vs 5 Deity Warriors (+4 CS)!
        cities = (
            CityState(
                city_id=1,
                owner_id=0,
                name="Capital",
                coord=HexCoord(x=2, y=4),
                is_capital=True,
                defense_strength=22,
                can_ranged_strike=True,
            ),
        )
        friendly = (
            UnitState(unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=4), combat_strength=20),
            UnitState(unit_id=2, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=3), combat_strength=20),
            UnitState(unit_id=3, owner_id=0, unit_type="UNIT_ARCHER", unit_class="PROMOTION_CLASS_RANGED", coord=HexCoord(x=2, y=4), combat_strength=15, ranged_strength=25, attack_range=2),
            UnitState(unit_id=4, owner_id=0, unit_type="UNIT_ARCHER", unit_class="PROMOTION_CLASS_RANGED", coord=HexCoord(x=2, y=3), combat_strength=15, ranged_strength=25, attack_range=2),
        )
        enemies = (
            UnitState(unit_id=101, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=4), combat_strength=20),
            UnitState(unit_id=102, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=3), combat_strength=20),
            UnitState(unit_id=103, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=5), combat_strength=20),
            UnitState(unit_id=104, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=6, y=4), combat_strength=20),
            UnitState(unit_id=105, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=6, y=2), combat_strength=20),
        )
    elif scenario == "open_field_skirmish":
        # Open-field 4v4 battle: 2 Warriors + 2 Archers vs 3 Deity Warriors + 1 Deity Archer (+4 CS)
        cities = ()
        friendly = (
            UnitState(unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=4), combat_strength=20),
            UnitState(unit_id=2, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=3), combat_strength=20),
            UnitState(unit_id=3, owner_id=0, unit_type="UNIT_ARCHER", unit_class="PROMOTION_CLASS_RANGED", coord=HexCoord(x=2, y=4), combat_strength=15, ranged_strength=25, attack_range=2),
            UnitState(unit_id=4, owner_id=0, unit_type="UNIT_ARCHER", unit_class="PROMOTION_CLASS_RANGED", coord=HexCoord(x=2, y=3), combat_strength=15, ranged_strength=25, attack_range=2),
        )
        enemies = (
            UnitState(unit_id=101, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=4), combat_strength=20),
            UnitState(unit_id=102, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=3), combat_strength=20),
            UnitState(unit_id=103, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=5), combat_strength=20),
            UnitState(unit_id=104, owner_id=1, unit_type="UNIT_ARCHER", unit_class="PROMOTION_CLASS_RANGED", coord=HexCoord(x=6, y=4), combat_strength=15, ranged_strength=25, attack_range=2),
        )
    else:
        raise ValueError(f"Unknown arena scenario: {scenario!r}")

    return GameState(
        turn=18,
        map_width=width,
        map_height=height,
        wrap_x=False,
        empire=EmpirePrivateState(player_id=0),
        my_cities=cities,
        my_units=friendly,
        visible_enemy_units=enemies,
        tiles=tiles,
    )


def _greedy_friendly_actions(state: GameState) -> list[Action]:
    """Naive unit-by-unit greedy baseline (mirrors typical naive bot / vanilla AI errors).

    Deliberately acts in unit-ID order (melee charges first without waiting for ranged soften,
    no kiting, no retreat when wounded, no city-strike-first coordination).
    """
    actions: list[Action] = []
    enemies = list(state.visible_enemy_units)
    occupied = {u.coord for u in state.my_units} | {e.coord for e in enemies}

    for unit in state.my_units:
        if unit.hp <= 0 or unit.moves_remaining <= 0 or not enemies:
            continue
        nearest = min(
            enemies,
            key=lambda e: hex_distance(unit.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x),
        )
        d = hex_distance(unit.coord, nearest.coord, map_width=state.map_width, wrap_x=state.wrap_x)
        if is_ranged_unit(unit):
            rng = unit_attack_range(unit)
            if d <= rng and has_ranged_line_of_sight(
                unit.coord,
                nearest.coord,
                state.tiles,
                map_width=state.map_width,
                map_height=state.map_height,
                wrap_x=state.wrap_x,
            ):
                actions.append(UnitRangedAttackAction(unit_id=unit.unit_id, target=nearest.coord))
                continue
        elif d == 1:
            actions.append(UnitAttackAction(unit_id=unit.unit_id, target=nearest.coord))
            continue

        # Otherwise blindly march toward nearest enemy
        best_nb: HexCoord | None = None
        best_d = d
        for nb in unit.coord.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            if nb in occupied:
                continue
            t = state.tile_at(nb)
            if t is None or tile_movement_cost(t) is None:
                continue
            nd = hex_distance(nb, nearest.coord, map_width=state.map_width, wrap_x=state.wrap_x)
            if nd < best_d:
                best_d = nd
                best_nb = nb
        if best_nb is not None:
            occupied.discard(unit.coord)
            occupied.add(best_nb)
            actions.append(UnitMoveAction(unit_id=unit.unit_id, target=best_nb))

    return actions


def _apply_friendly_actions(
    state: GameState,
    actions: list[Action] | tuple[Action, ...],
    rng: random.Random,
) -> GameState:
    friendly = {u.unit_id: u for u in state.my_units if u.hp > 0}
    enemies = {e.unit_id: e for e in state.visible_enemy_units if e.hp > 0}
    cities = {c.city_id: c for c in state.my_cities}

    for act in actions:
        if isinstance(act, CityRangedAttackAction):
            city = cities.get(act.city_id)
            target_e = next((e for e in enemies.values() if e.coord == act.target and e.hp > 0), None)
            if city is None or not city.can_ranged_strike or target_e is None:
                continue
            dmg = expected_combat_damage(
                float(city.defense_strength),
                float(target_e.combat_strength) + 4.0,
                defender_hp=target_e.hp,
            )
            actual = max(1, round(dmg.expected_damage * rng.uniform(0.8, 1.2)))
            enemies[target_e.unit_id] = target_e.model_copy(update={"hp": max(0, target_e.hp - actual)})
            cities[city.city_id] = city.model_copy(update={"can_ranged_strike": False})

        elif isinstance(act, UnitMoveAction):
            u = friendly.get(act.unit_id)
            if u is None or u.hp <= 0 or u.moves_remaining <= 0:
                continue
            occ = {x.coord for x in friendly.values() if x.unit_id != u.unit_id and x.hp > 0} | {
                e.coord for e in enemies.values() if e.hp > 0
            }
            if act.target in occ:
                continue
            sim_s = state.model_copy(
                update={
                    "my_units": tuple(friendly.values()),
                    "visible_enemy_units": tuple(e for e in enemies.values() if e.hp > 0),
                }
            )
            reach = reachable_hexes(u, sim_s, occupied=occ)
            if act.target in reach:
                friendly[u.unit_id] = u.model_copy(
                    update={"coord": act.target, "moves_remaining": reach[act.target], "fortified_turns": 0}
                )

        elif isinstance(act, UnitRangedAttackAction):
            u = friendly.get(act.unit_id)
            target_e = next((e for e in enemies.values() if e.coord == act.target and e.hp > 0), None)
            if u is None or u.hp <= 0 or u.has_attacked or target_e is None:
                continue
            prev = preview_combat(
                u,
                target_e,
                attacker_pos=u.coord,
                all_friendly=tuple(x for x in friendly.values() if x.hp > 0),
                all_enemies=tuple(e for e in enemies.values() if e.hp > 0),
                tiles=state.tiles,
                map_width=state.map_width,
                wrap_x=state.wrap_x,
                defender_is_deity_ai=True,
                is_ranged=True,
            )
            actual = max(1, round(prev.damage_to_defender.expected_damage * rng.uniform(0.8, 1.2)))
            enemies[target_e.unit_id] = target_e.model_copy(update={"hp": max(0, target_e.hp - actual)})
            friendly[u.unit_id] = u.model_copy(update={"moves_remaining": 0.0, "has_attacked": True})

        elif isinstance(act, UnitAttackAction):
            u = friendly.get(act.unit_id)
            target_e = next((e for e in enemies.values() if e.coord == act.target and e.hp > 0), None)
            if u is None or u.hp <= 0 or u.has_attacked or target_e is None:
                continue
            if hex_distance(u.coord, target_e.coord, map_width=state.map_width, wrap_x=state.wrap_x) != 1:
                continue
            prev = preview_combat(
                u,
                target_e,
                attacker_pos=u.coord,
                all_friendly=tuple(x for x in friendly.values() if x.hp > 0),
                all_enemies=tuple(e for e in enemies.values() if e.hp > 0),
                tiles=state.tiles,
                map_width=state.map_width,
                wrap_x=state.wrap_x,
                defender_is_deity_ai=True,
                is_ranged=False,
            )
            dmg_e = max(1, round(prev.damage_to_defender.expected_damage * rng.uniform(0.8, 1.2)))
            dmg_u = max(1, round(prev.damage_to_attacker.expected_damage * rng.uniform(0.8, 1.2)))
            new_e_hp = max(0, target_e.hp - dmg_e)
            new_u_hp = max(0, u.hp - dmg_u)
            enemies[target_e.unit_id] = target_e.model_copy(update={"hp": new_e_hp})
            new_coord = target_e.coord if (new_e_hp == 0 and new_u_hp > 0) else u.coord
            friendly[u.unit_id] = u.model_copy(
                update={
                    "coord": new_coord,
                    "hp": new_u_hp,
                    "moves_remaining": 0.0,
                    "has_attacked": True,
                    "fortified_turns": 0,
                }
            )

        elif isinstance(act, UnitHealAction):
            u = friendly.get(act.unit_id)
            if u is not None and u.hp > 0 and u.moves_remaining > 0:
                friendly[u.unit_id] = u.model_copy(
                    update={
                        "hp": min(u.max_hp, u.hp + 12),
                        "moves_remaining": 0.0,
                        "fortified_turns": min(2, u.fortified_turns + 1),
                    }
                )

        elif isinstance(act, UnitFortifyAction):
            u = friendly.get(act.unit_id)
            if u is not None and u.hp > 0 and u.moves_remaining > 0:
                friendly[u.unit_id] = u.model_copy(
                    update={"moves_remaining": 0.0, "fortified_turns": min(2, u.fortified_turns + 1)}
                )

    return state.model_copy(
        update={
            "my_cities": tuple(cities.values()),
            "my_units": tuple(u for u in friendly.values() if u.hp > 0),
            "visible_enemy_units": tuple(e for e in enemies.values() if e.hp > 0),
        }
    )


def _apply_deity_enemy_turn(state: GameState, rng: random.Random) -> GameState:
    """Simulate the Deity AI opponent turn (+4 CS on every unit, aggressive targeting)."""
    friendly = {u.unit_id: u for u in state.my_units if u.hp > 0}
    enemies = {e.unit_id: e for e in state.visible_enemy_units if e.hp > 0}

    for eid in list(enemies.keys()):
        enemy = enemies[eid]
        if enemy.hp <= 0 or not friendly:
            continue

        alive_f = [u for u in friendly.values() if u.hp > 0]
        if not alive_f:
            break

        # Ranged Deity AI unit fires at weakest in-range friendly
        if is_ranged_unit(enemy):
            rng_val = unit_attack_range(enemy)
            in_rng = [
                u
                for u in alive_f
                if hex_distance(enemy.coord, u.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= rng_val
                and has_ranged_line_of_sight(
                    enemy.coord,
                    u.coord,
                    state.tiles,
                    map_width=state.map_width,
                    map_height=state.map_height,
                    wrap_x=state.wrap_x,
                )
            ]
            if in_rng:
                target = min(in_rng, key=lambda u: (u.hp, u.combat_strength))
                prev = preview_combat(
                    enemy.model_copy(update={"ranged_strength": enemy.ranged_strength + 4}),
                    target,
                    attacker_pos=enemy.coord,
                    all_friendly=tuple(e for e in enemies.values() if e.hp > 0),
                    all_enemies=tuple(alive_f),
                    tiles=state.tiles,
                    map_width=state.map_width,
                    wrap_x=state.wrap_x,
                    defender_is_deity_ai=False,
                    is_ranged=True,
                )
                dmg = max(1, round(prev.damage_to_defender.expected_damage * rng.uniform(0.8, 1.2)))
                friendly[target.unit_id] = target.model_copy(update={"hp": max(0, target.hp - dmg)})
                continue

        # Melee Deity unit: attack adjacent weakest friendly (preferring squishy ranged!)
        adj_f = [
            u
            for u in alive_f
            if hex_distance(enemy.coord, u.coord, map_width=state.map_width, wrap_x=state.wrap_x) == 1
        ]
        if not adj_f:
            # Step 1 tile closer to nearest friendly
            nearest = min(
                alive_f,
                key=lambda u: hex_distance(enemy.coord, u.coord, map_width=state.map_width, wrap_x=state.wrap_x),
            )
            occ = {u.coord for u in alive_f} | {e.coord for e in enemies.values() if e.hp > 0}
            best_nb: HexCoord | None = None
            best_d = hex_distance(enemy.coord, nearest.coord, map_width=state.map_width, wrap_x=state.wrap_x)
            for nb in enemy.coord.neighbors(
                map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
            ):
                if nb in occ:
                    continue
                t = state.tile_at(nb)
                if t is None or tile_movement_cost(t) is None:
                    continue
                nd = hex_distance(nb, nearest.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                if nd < best_d:
                    best_d = nd
                    best_nb = nb
            if best_nb is not None:
                enemy = enemy.model_copy(update={"coord": best_nb})
                enemies[eid] = enemy
                adj_f = [
                    u
                    for u in alive_f
                    if hex_distance(enemy.coord, u.coord, map_width=state.map_width, wrap_x=state.wrap_x) == 1
                ]

        if adj_f:
            target = min(adj_f, key=lambda u: (0 if is_ranged_unit(u) else 1, u.hp))
            prev = preview_combat(
                enemy.model_copy(update={"combat_strength": enemy.combat_strength + 4}),
                target,
                attacker_pos=enemy.coord,
                all_friendly=tuple(e for e in enemies.values() if e.hp > 0),
                all_enemies=tuple(alive_f),
                tiles=state.tiles,
                map_width=state.map_width,
                wrap_x=state.wrap_x,
                defender_is_deity_ai=False,
                is_ranged=False,
            )
            dmg_f = max(1, round(prev.damage_to_defender.expected_damage * rng.uniform(0.8, 1.2)))
            dmg_e = max(1, round(prev.damage_to_attacker.expected_damage * rng.uniform(0.8, 1.2)))
            new_f_hp = max(0, target.hp - dmg_f)
            new_e_hp = max(0, enemy.hp - dmg_e)
            friendly[target.unit_id] = target.model_copy(update={"hp": new_f_hp})
            enemies[eid] = enemy.model_copy(
                update={
                    "hp": new_e_hp,
                    "coord": target.coord if (new_f_hp == 0 and new_e_hp > 0) else enemy.coord,
                }
            )

    # Reset movement & city strikes for next turn
    next_friendly = tuple(
        u.model_copy(update={"moves_remaining": u.max_moves, "has_attacked": False})
        for u in friendly.values()
        if u.hp > 0
    )
    next_enemies = tuple(
        e.model_copy(update={"moves_remaining": e.max_moves, "has_attacked": False})
        for e in enemies.values()
        if e.hp > 0
    )
    next_cities = tuple(c.model_copy(update={"can_ranged_strike": True}) for c in state.my_cities)
    return state.model_copy(
        update={
            "turn": state.turn + 1,
            "my_cities": next_cities,
            "my_units": next_friendly,
            "visible_enemy_units": next_enemies,
        }
    )


def run_arena_battle(
    scenario: str,
    seed: int,
    *,
    use_beam_solver: bool = True,
    max_turns: int = 16,
) -> ArenaBattleOutcome:
    """Run one complete multi-turn battle in the offline 1UPT Combat Arena."""
    state = build_scenario(scenario, seed)
    rng = random.Random(seed * 997 + 13)
    solver = BeamCombatSolver(beam_width=14, max_candidates_per_unit=7, defender_is_deity_ai=True)

    f_start = len(state.my_units)
    e_start = len(state.visible_enemy_units)
    turns = 0

    for _ in range(max_turns):
        if not state.my_units or not state.visible_enemy_units:
            break
        turns += 1
        actions = (
            solver.solve_turn(state).actions
            if use_beam_solver
            else _greedy_friendly_actions(state)
        )
        state = _apply_friendly_actions(state, actions, rng)
        if not state.visible_enemy_units:
            break
        state = _apply_deity_enemy_turn(state, rng)

    f_surv = len(state.my_units)
    e_killed = e_start - len(state.visible_enemy_units)
    won = len(state.visible_enemy_units) == 0 and f_surv > 0
    civ_surv = sum(1 for u in state.my_units if u.is_civilian)

    return ArenaBattleOutcome(
        scenario=scenario,
        seed=seed,
        controller="beam" if use_beam_solver else "greedy",
        won=won,
        turns_played=turns,
        friendly_start=f_start,
        friendly_survived=f_surv,
        enemies_start=e_start,
        enemies_killed=e_killed,
        civilians_survived=civ_surv,
    )


def benchmark_combat_arena(
    scenario: str = "deity_5_warrior_rush",
    num_trials: int = 20,
    base_seed: int = 100,
) -> ArenaBenchmarkReport:
    """Head-to-head benchmark: BeamCombatSolver vs Greedy baseline on identical seeds."""
    beam_outcomes = [
        run_arena_battle(scenario, base_seed + i, use_beam_solver=True) for i in range(num_trials)
    ]
    greedy_outcomes = [
        run_arena_battle(scenario, base_seed + i, use_beam_solver=False) for i in range(num_trials)
    ]

    def _stats(outcomes: list[ArenaBattleOutcome]) -> tuple[float, float, float]:
        win_rate = sum(1 for o in outcomes if o.won) / max(1, len(outcomes))
        surv_rate = sum(o.friendly_survived for o in outcomes) / max(
            1, sum(o.friendly_start for o in outcomes)
        )
        total_kills = sum(o.enemies_killed for o in outcomes)
        total_losses = sum(o.friendly_start - o.friendly_survived for o in outcomes)
        exchange = total_kills / max(1, total_losses)
        return (round(win_rate, 4), round(surv_rate, 4), round(exchange, 2))

    b_wr, b_sr, b_ex = _stats(beam_outcomes)
    g_wr, g_sr, g_ex = _stats(greedy_outcomes)
    return ArenaBenchmarkReport(
        scenario=scenario,
        num_trials=num_trials,
        beam_win_rate=b_wr,
        greedy_win_rate=g_wr,
        beam_survival_rate=b_sr,
        greedy_survival_rate=g_sr,
        beam_exchange_ratio=b_ex,
        greedy_exchange_ratio=g_ex,
    )
