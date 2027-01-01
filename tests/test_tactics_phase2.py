"""Comprehensive Phase 2 tests: 1UPT combat physics, BeamCombatSolver, SettlePlanner, Survival FSM, and Combat Arena."""

from __future__ import annotations

from vic6.domain.actions import (
    CityPurchaseAction,
    CityRangedAttackAction,
    CitySetProductionAction,
    UnitAttackAction,
    UnitMoveAction,
    UnitRangedAttackAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameState,
    PlayerPublicState,
    TileState,
    TileVisibility,
    UnitState,
)
from vic6.engine.tactical_planner import TacticalSurvivalPlanner
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.combat_arena import benchmark_combat_arena
from vic6.tactics.beam_solver import BeamCombatSolver
from vic6.tactics.combat_math import (
    has_ranged_line_of_sight,
    is_city_besieged_by_units,
    reachable_hexes,
)
from vic6.tactics.early_survival import (
    SurvivalStance,
    assess_early_survival,
    plan_non_engaged_unit_movement,
    plan_survival_production_and_purchases,
)
from vic6.tactics.settle_planner import (
    evaluate_settle_site,
    is_legal_settle_tile,
    plan_settler_action,
)


def _flat_grid(width: int = 8, height: int = 8) -> dict[tuple[int, int], TileState]:
    return {
        (x, y): TileState(coord=HexCoord(x=x, y=y), visibility=TileVisibility.VISIBLE)
        for y in range(height)
        for x in range(width)
    }


def test_zoc_stopping_and_cavalry_bypass() -> None:
    tiles = _flat_grid()
    enemy = UnitState(unit_id=99, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=3))
    warrior = UnitState(
        unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=2, y=3), moves_remaining=2.0, max_moves=2.0
    )
    horseman = UnitState(
        unit_id=2,
        owner_id=0,
        unit_type="UNIT_HORSEMAN",
        unit_class="PROMOTION_CLASS_LIGHT_CAVALRY",
        coord=HexCoord(x=2, y=3),
        moves_remaining=4.0,
        max_moves=4.0,
    )
    state = GameState(
        turn=10,
        map_width=8,
        map_height=8,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_units=(warrior, horseman),
        visible_enemy_units=(enemy,),
        tiles=tiles,
    )

    occ = {enemy.coord}
    # Warrior starts in enemy ZoC at (2,3). Moving to (3,4) — also in enemy ZoC — zeroes movement!
    w_reach = reachable_hexes(warrior, state, occupied=occ)
    assert w_reach[HexCoord(x=3, y=4)] == 0.0

    # Light Cavalry ignores ZoC -> still has 3.0 moves left at (3,4)!
    h_reach = reachable_hexes(horseman, state, occupied=occ)
    assert h_reach[HexCoord(x=3, y=4)] == 3.0


def test_ranged_los_and_city_siege_encirclement() -> None:
    tiles = _flat_grid()
    att = HexCoord(x=2, y=2)
    tgt = HexCoord(x=4, y=2)

    # Flatland archer blocked by Forest on intermediate tile
    tiles[(3, 2)] = tiles[(3, 2)].model_copy(update={"feature": "FEATURE_FOREST"})
    assert not has_ranged_line_of_sight(att, tgt, tiles, map_width=8, map_height=8, wrap_x=False)

    # Archer on Hills sees over flat Forest!
    tiles[(2, 2)] = tiles[(2, 2)].model_copy(update={"is_hills": True})
    assert has_ranged_line_of_sight(att, tgt, tiles, map_width=8, map_height=8, wrap_x=False)

    # Hills + Forest STILL blocks even a Hill archer!
    tiles[(3, 2)] = tiles[(3, 2)].model_copy(update={"is_hills": True})
    assert not has_ranged_line_of_sight(att, tgt, tiles, map_width=8, map_height=8, wrap_x=False)

    # City Siege check: surround (4,4) with 2 melee units on opposite sides covering all 6 adjacent tiles
    city_pos = HexCoord(x=4, y=4)
    u1 = UnitState(unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=4))
    u2 = UnitState(unit_id=2, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=4))
    assert not is_city_besieged_by_units(city_pos, (u1,), tiles, map_width=8, map_height=8, wrap_x=False)
    assert is_city_besieged_by_units(city_pos, (u1, u2), tiles, map_width=8, map_height=8, wrap_x=False)


def test_beam_solver_orders_city_and_ranged_before_melee_kill_confirm() -> None:
    tiles = _flat_grid()
    city = CityState(
        city_id=1, owner_id=0, name="Rome", coord=HexCoord(x=2, y=2), defense_strength=22, can_ranged_strike=True
    )
    warrior = UnitState(unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=2), combat_strength=20)
    archer = UnitState(
        unit_id=2,
        owner_id=0,
        unit_type="UNIT_ARCHER",
        unit_class="PROMOTION_CLASS_RANGED",
        coord=HexCoord(x=2, y=3),
        combat_strength=15,
        ranged_strength=25,
        attack_range=2,
    )
    enemy = UnitState(unit_id=99, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=4, y=2), hp=75, combat_strength=20)

    state = GameState(
        turn=20,
        map_width=8,
        map_height=8,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_cities=(city,),
        my_units=(warrior, archer),
        visible_enemy_units=(enemy,),
        tiles=tiles,
    )

    plan = BeamCombatSolver().solve_turn(state)
    assert len(plan.actions) >= 2
    # City strike MUST fire before unit actions, and Archer MUST fire before Warrior!
    assert isinstance(plan.actions[0], CityRangedAttackAction)
    ranged_indices = [i for i, a in enumerate(plan.actions) if isinstance(a, UnitRangedAttackAction)]
    melee_indices = [i for i, a in enumerate(plan.actions) if isinstance(a, UnitAttackAction)]
    assert ranged_indices, "Archer should execute ranged attack"
    if melee_indices:
        assert ranged_indices[0] < melee_indices[0]
    assert len(plan.decision_traces) >= 1


def test_beam_solver_captures_unescorted_enemy_settler() -> None:
    tiles = _flat_grid()
    warrior = UnitState(unit_id=1, owner_id=0, unit_type="UNIT_WARRIOR", coord=HexCoord(x=2, y=2))
    enemy_settler = UnitState(
        unit_id=50, owner_id=1, unit_type="UNIT_SETTLER", coord=HexCoord(x=3, y=2), combat_strength=0, is_civilian=True
    )
    state = GameState(
        turn=12,
        map_width=8,
        map_height=8,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_units=(warrior,),
        visible_enemy_units=(enemy_settler,),
        tiles=tiles,
    )
    plan = BeamCombatSolver().solve_turn(state)
    assert any(
        isinstance(a, UnitAttackAction) and a.target == enemy_settler.coord for a in plan.actions
    )


def test_settle_planner_prefers_plains_hills_fresh_water_and_respects_civ_rules() -> None:
    tiles = _flat_grid()
    # Current tile (2,2): dry grassland flat (weak)
    tiles[(2, 2)] = TileState(coord=HexCoord(x=2, y=2), visibility=TileVisibility.VISIBLE, terrain="TERRAIN_GRASS")
    # Adjacent tile (3,2): Plains Hills + Fresh Water + Tea luxury (god tier 2F2P!)
    tiles[(3, 2)] = TileState(
        coord=HexCoord(x=3, y=2),
        visibility=TileVisibility.VISIBLE,
        terrain="TERRAIN_PLAINS",
        is_hills=True,
        is_fresh_water=True,
        resource="RESOURCE_TEA",
    )
    # Second Tea nearby for Monopolies Industry cluster!
    tiles[(4, 2)] = TileState(
        coord=HexCoord(x=4, y=2),
        visibility=TileVisibility.VISIBLE,
        terrain="TERRAIN_GRASS",
        is_hills=True,
        feature="FEATURE_FOREST",
        resource="RESOURCE_TEA",
    )
    settler = UnitState(
        unit_id=1, owner_id=0, unit_type="UNIT_SETTLER", coord=HexCoord(x=2, y=2), combat_strength=0, is_civilian=True
    )
    state = GameState(
        turn=1,
        map_width=8,
        map_height=8,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_units=(settler,),
        tiles=tiles,
    )
    prof = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")
    act, trace = plan_settler_action(settler, state, prof)
    assert isinstance(act, UnitMoveAction)
    assert act.target == HexCoord(x=3, y=2)
    assert trace is not None and len(trace.alternatives) >= 1

    # Maya should NOT get Fresh Water bonus vs standard civ
    maya_prof = resolve_civ_profile("CIVILIZATION_MAYA", "LEADER_LADY_SIX_SKY")
    ev_std = evaluate_settle_site(HexCoord(x=3, y=2), state, prof)
    ev_maya = evaluate_settle_site(HexCoord(x=3, y=2), state, maya_prof)
    assert ev_std.components["water_housing"] == 14.0
    assert ev_maya.components["water_housing"] == 0.0

    # Legal 4-tile spacing: placing a city at (2,2) makes (4,2) illegal (distance 2 <= 3)
    s_with_city = state.model_copy(
        update={"my_cities": (CityState(city_id=1, owner_id=0, name="Cap", coord=HexCoord(x=2, y=2)),)}
    )
    assert not is_legal_settle_tile(HexCoord(x=4, y=2), s_with_city)
    assert is_legal_settle_tile(HexCoord(x=6, y=2), s_with_city)


def test_early_survival_fsm_switches_to_emergency_defense_and_goody_hut_hunt() -> None:
    tiles = _flat_grid()
    tiles[(5, 5)] = tiles[(5, 5)].model_copy(update={"has_goody_hut": True})
    city = CityState(
        city_id=1, owner_id=0, name="Capital", coord=HexCoord(x=2, y=2), is_capital=True, current_production="BUILDING_MONUMENT"
    )
    scout = UnitState(unit_id=5, owner_id=0, unit_type="UNIT_SCOUT", coord=HexCoord(x=4, y=5), combat_strength=10)
    enemy_warrior = UnitState(unit_id=90, owner_id=1, unit_type="UNIT_AZTEC_EAGLE_WARRIOR", coord=HexCoord(x=4, y=2), combat_strength=28)

    state = GameState(
        turn=16,
        map_width=8,
        map_height=8,
        wrap_x=False,
        empire=EmpirePrivateState(treasury_gold=180.0),
        my_cities=(city,),
        my_units=(scout,),
        visible_enemy_units=(enemy_warrior,),
        players=(
            PlayerPublicState(player_id=0, civ_type="CIVILIZATION_ROME", leader_type="LEADER_TRAJAN", is_met=True, military_strength=40),
            PlayerPublicState(player_id=1, civ_type="CIVILIZATION_AZTEC", leader_type="LEADER_MONTEZUMA", is_met=True, military_strength=160, at_war=True),
        ),
        tiles=tiles,
    )
    prof = resolve_civ_profile("CIVILIZATION_ROME", "LEADER_TRAJAN")
    assessment = assess_early_survival(state)
    assert assessment.stance == SurvivalStance.EMERGENCY_SURVIVAL

    prod_acts, _ = plan_survival_production_and_purchases(state, prof, assessment)
    assert any(isinstance(a, CityPurchaseAction) and a.item_type == "UNIT_SLINGER" for a in prod_acts)
    assert any(isinstance(a, CitySetProductionAction) and a.item_type == "UNIT_SLINGER" for a in prod_acts)

    # Unengaged scout steps directly onto adjacent Goody Hut (5,5)!
    move_act = plan_non_engaged_unit_movement(scout, state, assessment, reserved_coords=set())
    assert isinstance(move_act, UnitMoveAction)
    assert hex_distance(move_act.target, HexCoord(x=5, y=5), map_width=8, wrap_x=False) == 0

    # TacticalSurvivalPlanner orchestrates everything cleanly
    planner = TacticalSurvivalPlanner()
    turn_acts = planner.plan_turn(state, prof)
    assert len(turn_acts) >= 2


def test_combat_arena_beam_solver_crushes_greedy_on_deity_rush() -> None:
    report = benchmark_combat_arena(scenario="deity_5_warrior_rush", num_trials=8, base_seed=200)
    assert report.beam_win_rate >= 0.85, f"Expected >=85% win rate on Deity rush, got {report}"
    assert report.beam_survival_rate > report.greedy_survival_rate, f"Beam should out-survive greedy: {report}"
    assert report.beam_exchange_ratio >= report.greedy_exchange_ratio, f"Beam should beat greedy K/L: {report}"
