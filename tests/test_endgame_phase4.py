"""Comprehensive Phase 4 tests: Victory Strategy FSM, Science/Culture/Diplo Finishers,
Royal Society Builder Rushing, Adaptive Timing-War & Siege/Pillage/Loyalty,
Rival Victory Counterplay & Spy Manager, Stockfish Live Advisor PV, and Endgame Benchmark.
"""

from __future__ import annotations

from vic6.bridge.action_compiler import compile_action_lua
from vic6.domain.actions import (
    AppointGovernorAction,
    AssignSpyMissionAction,
    CityPurchaseAction,
    CitySetProductionAction,
    DeclareWarAction,
    ProposeDealAction,
    UnitMoveAction,
    UnitPillageAction,
    UnitRushProjectAction,
)
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameState,
    MonopolyCorporationState,
    PlayerPublicState,
    TechCivicItemProgress,
    TileState,
    TileVisibility,
    UnitState,
    VictoryPath,
    VictoryProgressSnapshot,
    YieldVector,
)
from vic6.endgame.counterplay_and_spies import plan_rival_counterplay_and_spies
from vic6.endgame.timing_war import (
    assess_timing_war_pivot,
    evaluate_city_capture,
    plan_loyalty_stabilization,
    plan_siege_and_pillage_actions,
)
from vic6.endgame.victory_finisher import (
    plan_culture_finisher,
    plan_diplomacy_finisher,
    plan_science_finisher,
    select_victory_strategy,
)
from vic6.engine.civfish_planner import CivFishPlanner, evaluate_with_live_advisor
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.endgame_sim import benchmark_endgame_finisher


def _grid(width: int = 12, height: int = 10, owner_id: int = 0) -> dict[tuple[int, int], TileState]:
    return {
        (x, y): TileState(
            coord=HexCoord(x=x, y=y),
            visibility=TileVisibility.VISIBLE,
            owner_id=owner_id,
            terrain="TERRAIN_GRASS",
        )
        for y in range(height)
        for x in range(width)
    }


def _done(item_type: str) -> TechCivicItemProgress:
    return TechCivicItemProgress(item_type=item_type, cost=100.0, progress=100.0, completed=True)


# ---------------------------------------------------------------------------
# 1. Victory Strategy Macro FSM & Science / Culture / Diplomacy Finishers
# ---------------------------------------------------------------------------


def test_victory_strategy_fsm_switches_science_culture_domination_diplomacy() -> None:
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    # Diplomacy pivot at 16 DVP
    st_diplo = GameState(
        turn=190,
        empire=EmpirePrivateState(),
        players=(
            PlayerPublicState(
                player_id=0,
                civ_type="CIVILIZATION_GERMANY",
                leader_type="LEADER_BARBAROSSA",
                victory_progress=VictoryProgressSnapshot(diplo_points=16),
            ),
        ),
    )
    assert select_victory_strategy(st_diplo, profile).primary_path == VictoryPath.DIPLOMACY

    # Monopolies Culture pivot (>= +100% Monopoly Tourism + strong Culture)
    st_cul = GameState(
        turn=155,
        empire=EmpirePrivateState(
            culture_per_turn=180.0,
            monopolies=MonopolyCorporationState(total_monopoly_tourism_pct=145.0),
        ),
    )
    assert select_victory_strategy(st_cul, profile).primary_path == VictoryPath.CULTURE

    # Cramped spawn Timing-War pivot (T75 with <= 4 cities)
    st_cramp = GameState(
        turn=75,
        empire=EmpirePrivateState(),
        my_cities=(
            CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=2, y=2)),
            CityState(city_id=2, owner_id=0, name="Berlin", coord=HexCoord(x=6, y=2)),
            CityState(city_id=3, owner_id=0, name="Hamburg", coord=HexCoord(x=4, y=6)),
        ),
    )
    assert select_victory_strategy(st_cramp, profile).primary_path == VictoryPath.DOMINATION

    # Default Deity backbone: Science Victory
    st_sci = GameState(
        turn=165,
        empire=EmpirePrivateState(),
        my_cities=tuple(
            CityState(city_id=i, owner_id=0, name=f"City{i}", coord=HexCoord(x=i % 10, y=i // 10))
            for i in range(1, 11)
        ),
    )
    assert select_victory_strategy(st_sci, profile).primary_path == VictoryPath.SCIENCE


def test_science_finisher_royal_society_pingala_multi_spaceport_and_lasers() -> None:
    tiles = _grid()
    # Hub 1 has placed Spaceport at (3,2); Hub 2 has Spaceport at (7,2); Hub 3 needs flatland Spaceport!
    tiles[(3, 2)] = tiles[(3, 2)].model_copy(update={"district": "DISTRICT_SPACEPORT", "city_id": 1})
    tiles[(7, 2)] = tiles[(7, 2)].model_copy(update={"district": "DISTRICT_SPACEPORT", "city_id": 2})

    c1 = CityState(
        city_id=1,
        owner_id=0,
        name="Aachen",
        coord=HexCoord(x=2, y=2),
        is_capital=True,
        population=15,
        districts=("DISTRICT_SPACEPORT", "DISTRICT_HANSA", "DISTRICT_GOVERNMENT"),
        buildings=("BUILDING_GOV_SCIENCE", "BUILDING_KILWA_KISIWANI"),
        yields=YieldVector(production=110.0),
    )
    c2 = CityState(
        city_id=2,
        owner_id=0,
        name="Berlin",
        coord=HexCoord(x=6, y=2),
        population=12,
        districts=("DISTRICT_SPACEPORT", "DISTRICT_HANSA"),
        yields=YieldVector(production=80.0),
    )
    c3 = CityState(
        city_id=3,
        owner_id=0,
        name="Munich",
        coord=HexCoord(x=2, y=7),
        population=10,
        districts=("DISTRICT_HANSA",),
        yields=YieldVector(production=65.0),
    )
    # Builder standing directly on Aachen Spaceport (3,2) + Builder walking toward Berlin Spaceport (7,2)
    b_on_sp = UnitState(
        unit_id=10, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=3, y=2), build_charges=4, is_civilian=True
    )
    b_walk = UnitState(
        unit_id=11, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=5, y=2), build_charges=5, is_civilian=True
    )

    state = GameState(
        turn=195,
        map_width=12,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            current_government="GOVERNMENT_DEMOCRACY",
            strategic_resources={"RESOURCE_ALUMINUM": 45},
            techs={
                "TECH_ROCKETRY": _done("TECH_ROCKETRY"),
                "TECH_SATELLITES": _done("TECH_SATELLITES"),
                "TECH_NANOTECHNOLOGY": _done("TECH_NANOTECHNOLOGY"),
                "TECH_SMART_MATERIALS": _done("TECH_SMART_MATERIALS"),
                "TECH_OFFWORLD_MISSION": _done("TECH_OFFWORLD_MISSION"),
            },
        ),
        players=(
            PlayerPublicState(
                player_id=0,
                civ_type="CIVILIZATION_GERMANY",
                leader_type="LEADER_BARBAROSSA",
                victory_progress=VictoryProgressSnapshot(science_stage=4, exoplanet_lightyears=12.0),
            ),
        ),
        my_cities=(c1, c2, c3),
        my_units=(b_on_sp, b_walk),
        tiles=tiles,
    )
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    res = plan_science_finisher(state, profile)
    # 1. Assigns Pingala to #1 Spaceport hub Aachen
    assert any(
        isinstance(a, AppointGovernorAction) and a.governor_type == "GOVERNOR_THE_EDUCATOR" and a.city_id == 1
        for a in res.actions
    )
    # 2. Runs parallel PROJECT_ORBITAL_LASER (Lagrange, since Aluminum >= 30) in BOTH Aachen & Berlin!
    laser_cities = {
        a.city_id
        for a in res.actions
        if isinstance(a, CitySetProductionAction) and a.item_type == "PROJECT_ORBITAL_LASER"
    }
    assert laser_cities == {1, 2}
    # 3. Places 3rd Spaceport in Munich on flatland!
    assert any(
        isinstance(a, CitySetProductionAction) and a.city_id == 3 and a.item_type == "DISTRICT_SPACEPORT"
        for a in res.actions
    )
    # 4. Royal Society Builder #10 on Spaceport rushes project; Builder #11 moves toward Spaceport!
    assert any(isinstance(a, UnitRushProjectAction) and a.unit_id == 10 for a in res.actions)
    assert any(isinstance(a, UnitMoveAction) and a.unit_id == 11 for a in res.actions)


def test_culture_and_diplomacy_finishers() -> None:
    c_harbor = CityState(
        city_id=1,
        owner_id=0,
        name="Venice",
        coord=HexCoord(x=2, y=2),
        districts=("DISTRICT_HARBOR", "DISTRICT_THEATER"),
        yields=YieldVector(production=55.0),
    )
    st_cul = GameState(
        turn=175,
        empire=EmpirePrivateState(
            faith=800.0,
            civics={"CIVIC_COLD_WAR": _done("CIVIC_COLD_WAR")},
            monopolies=MonopolyCorporationState(total_monopoly_tourism_pct=130.0),
        ),
        my_cities=(c_harbor,),
    )
    cul_res = plan_culture_finisher(st_cul)
    assert any(isinstance(a, CityPurchaseAction) and a.item_type == "UNIT_ROCK_BAND" for a in cul_res.actions)
    assert any(isinstance(a, CitySetProductionAction) and a.item_type == "BUILDING_BROADCAST_CENTER" for a in cul_res.actions)

    dip_res = plan_diplomacy_finisher(st_cul)
    assert any(isinstance(a, CitySetProductionAction) and a.item_type == "BUILDING_STATUE_LIBERTY" for a in dip_res.actions)


# ---------------------------------------------------------------------------
# 2. Adaptive Timing-War Pivot, Pillage-Before-Capture, Siege & Loyalty
# ---------------------------------------------------------------------------


def test_timing_war_pivot_pillage_before_capture_keep_raze_and_victor_loyalty() -> None:
    tiles = _grid()
    # Enemy Campus owned by player 1 at (6,3), unpillaged!
    tiles[(6, 3)] = tiles[(6, 3)].model_copy(update={"owner_id": 1, "district": "DISTRICT_CAMPUS"})

    my_cap = CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=2, y=2), yields=YieldVector(production=25.0))
    my_c2 = CityState(city_id=2, owner_id=0, name="Berlin", coord=HexCoord(x=2, y=5), yields=YieldVector(production=15.0))
    # Newly conquered low-loyalty city!
    my_conq = CityState(
        city_id=3,
        owner_id=0,
        name="CapturedTown",
        coord=HexCoord(x=4, y=3),
        loyalty=52.0,
        loyalty_per_turn=-8.5,
    )
    enemy_city = CityState(
        city_id=50, owner_id=1, name="Paris", coord=HexCoord(x=7, y=3), population=7, max_wall_hp=100, wall_hp=100
    )

    state = GameState(
        turn=75,
        map_width=12,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(techs={"TECH_IRON_WORKING": _done("TECH_IRON_WORKING")}),
        my_cities=(my_cap, my_c2, my_conq),
        revealed_foreign_cities=(enemy_city,),
        players=(
            PlayerPublicState(player_id=0, civ_type="CIVILIZATION_GERMANY", leader_type="LEADER_BARBAROSSA", military_strength=240),
            PlayerPublicState(player_id=1, civ_type="CIVILIZATION_FRANCE", leader_type="LEADER_CATHERINE_DE_MEDICI", is_met=True, military_strength=200),
        ),
        my_units=(
            UnitState(unit_id=1, owner_id=0, unit_type="UNIT_SWORDSMAN", coord=HexCoord(x=6, y=3), combat_strength=35),
            UnitState(unit_id=2, owner_id=0, unit_type="UNIT_SWORDSMAN", coord=HexCoord(x=5, y=3), combat_strength=35),
            UnitState(unit_id=3, owner_id=0, unit_type="UNIT_ARCHER", coord=HexCoord(x=5, y=2), combat_strength=15, ranged_strength=25),
            UnitState(unit_id=4, owner_id=0, unit_type="UNIT_SWORDSMAN", coord=HexCoord(x=4, y=4), combat_strength=35),
            UnitState(unit_id=5, owner_id=0, unit_type="UNIT_BATTERING_RAM", coord=HexCoord(x=5, y=4), combat_strength=0),
        ),
        tiles=tiles,
    )
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    assess = assess_timing_war_pivot(state, profile)
    assert assess.active is True
    assert assess.target_player_id == 1
    assert assess.should_declare_war_now is True

    war_acts, _, _, _ = plan_siege_and_pillage_actions(state, assess)
    # Declares timing war + unit #1 on enemy Campus pillages BEFORE capture!
    assert any(isinstance(a, DeclareWarAction) and a.target_player_id == 1 for a in war_acts)
    assert any(isinstance(a, UnitPillageAction) and a.unit_id == 1 for a in war_acts)

    # Loyalty stabilizer assigns Victor (+8 loyalty in 3 turns!), garrisons unit #4, and queues Monument!
    loy_acts, _, _, _ = plan_loyalty_stabilization(state)
    assert any(isinstance(a, AppointGovernorAction) and a.governor_type == "GOVERNOR_THE_DEFENDER" and a.city_id == 3 for a in loy_acts)
    assert any(isinstance(a, CitySetProductionAction) and a.city_id == 3 and a.item_type == "BUILDING_MONUMENT" for a in loy_acts)

    # Keep vs Raze evaluator
    good_cap, _ = evaluate_city_capture(
        CityState(city_id=50, owner_id=1, name="Paris", coord=HexCoord(x=7, y=3), population=8, districts=("DISTRICT_CAMPUS",), loyalty_per_turn=-6.0),
        state,
    )
    junk_cap, _ = evaluate_city_capture(
        CityState(city_id=51, owner_id=1, name="TundraJunk", coord=HexCoord(x=9, y=9), population=1, districts=(), loyalty_per_turn=-18.0),
        state,
    )
    assert good_cap.decision == "KEEP"
    assert junk_cap.decision == "RAZE"


# ---------------------------------------------------------------------------
# 3. Rival Victory Counter-Interdiction & Automated Espionage (Spy) Manager
# ---------------------------------------------------------------------------


def test_rival_counterplay_counterspy_disrupt_rocketry_anti_religion_and_culture_block() -> None:
    tiles = _grid()
    # My Spaceport at (3,2); Rival #1 (Korea) Spaceport at (9,6)
    tiles[(3, 2)] = tiles[(3, 2)].model_copy(update={"owner_id": 0, "district": "DISTRICT_SPACEPORT"})
    tiles[(9, 6)] = tiles[(9, 6)].model_copy(update={"owner_id": 1, "district": "DISTRICT_SPACEPORT"})

    state = GameState(
        turn=190,
        map_width=12,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            faith=450.0,
            civics={"CIVIC_DIPLOMATIC_SERVICE": _done("CIVIC_DIPLOMATIC_SERVICE")},
        ),
        my_cities=(
            CityState(
                city_id=1,
                owner_id=0,
                name="Aachen",
                coord=HexCoord(x=2, y=2),
                districts=("DISTRICT_SPACEPORT", "DISTRICT_HOLY_SITE"),
            ),
        ),
        my_units=(
            UnitState(unit_id=30, owner_id=0, unit_type="UNIT_SPY", coord=HexCoord(x=2, y=2), is_civilian=True),
            UnitState(unit_id=31, owner_id=0, unit_type="UNIT_SPY", coord=HexCoord(x=2, y=2), is_civilian=True),
        ),
        players=(
            PlayerPublicState(
                player_id=1,
                civ_type="CIVILIZATION_KOREA",
                leader_type="LEADER_SEONDEOK",
                is_met=True,
                science_per_turn=320.0,
                victory_progress=VictoryProgressSnapshot(science_stage=4, exoplanet_lightyears=25.0, exoplanet_speed=2.0),
            ),
            PlayerPublicState(
                player_id=2,
                civ_type="CIVILIZATION_RUSSIA",
                leader_type="LEADER_PETER_GREAT",
                is_met=True,
                victory_progress=VictoryProgressSnapshot(religion_civs_converted=7, religion_civs_total=8),
            ),
            PlayerPublicState(
                player_id=3,
                civ_type="CIVILIZATION_FRANCE",
                leader_type="LEADER_CATHERINE_DE_MEDICI",
                is_met=True,
                gold=300.0,
                gold_per_turn=30.0,
                victory_progress=VictoryProgressSnapshot(monopoly_tourism_modifier_pct=90.0),
            ),
            PlayerPublicState(
                player_id=4,
                civ_type="CIVILIZATION_CANADA",
                leader_type="LEADER_LAURIER",
                is_met=True,
                victory_progress=VictoryProgressSnapshot(diplo_points=18, diplo_needed=20),
            ),
        ),
        tiles=tiles,
    )
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    cp = plan_rival_counterplay_and_spies(state, profile)
    spy_acts = [a for a in cp.actions if isinstance(a, AssignSpyMissionAction)]
    # Spy #1 guards OUR Spaceport with Counterspy; Spy #2 executes Disrupt Rocketry on Korea's Spaceport!
    assert any(a.mission_type == "SPY_COUNTERSPY" and a.target_coord == HexCoord(x=3, y=2) for a in spy_acts)
    assert any(a.mission_type == "SPY_DISRUPT_ROCKETRY" and a.target_coord == HexCoord(x=9, y=6) for a in spy_acts)
    # Anti-Religion Faith-buys Apostle!
    assert any(isinstance(a, CityPurchaseAction) and a.item_type == "UNIT_APOSTLE" for a in cp.actions)
    # Flags Culture threat France for Open Borders block & Canada for World Congress -2 DVP vote!
    assert 3 in cp.block_open_borders_player_ids
    assert cp.world_congress_downvote_player_id == 4

    # Unified CivFishPlanner respects Open Borders block AND compiles Phase 4 actions cleanly to Lua!
    planner = CivFishPlanner()
    full_acts = planner.plan_turn(state, profile)
    assert not any(
        isinstance(a, ProposeDealAction) and a.target_player_id == 3 and "OPEN_BORDERS" in a.offer_items
        for a in full_acts
    )
    for act in spy_acts:
        lua = compile_action_lua(act)
        assert "__VIC6_ACT__|OK|spy:" in lua
    assert "__VIC6_ACT__|OK|rush_project:" in compile_action_lua(UnitRushProjectAction(unit_id=10))


# ---------------------------------------------------------------------------
# 4. Stockfish Read-Only Live Advisor PV & Endgame Finisher Benchmark Gate
# ---------------------------------------------------------------------------


def test_live_advisor_pv_and_endgame_benchmark_exit_gate() -> None:
    tiles = _grid()
    state = GameState(
        turn=45,
        map_width=12,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_GERMANY",
            leader_type="LEADER_BARBAROSSA",
            can_change_policies_free=True,
            unlocked_policies=("POLICY_DISCIPLINE", "POLICY_URBAN_PLANNING", "POLICY_SERFDOM"),
        ),
        my_cities=(CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=2, y=2), is_capital=True, population=4),),
        tiles=tiles,
    )
    ev = evaluate_with_live_advisor(state)
    assert "civfish_pv_v4" in ev.model_source
    assert len(ev.decisions) >= 2
    rendered = ev.format_korean_summary()
    assert "핵심 추천 수 / PV" in rendered
    assert "차선:" in rendered

    # Phase 4 Exit Gate: 40-trial Endgame Space Race vs Racing Deity AI
    rep = benchmark_endgame_finisher(num_trials=40)
    assert rep.phase4_win_rate >= 0.90
    assert rep.phase4_avg_finish_turn <= 220.0
    assert rep.phase4_avg_peak_ly >= 5.0
    assert rep.avg_turns_saved >= 45.0
