"""Comprehensive Phase 3 tests: Multi-city District Cluster Solver, 40% District Discount Lock-in,
60%/50%/0% Eureka/Inspiration Stop, Marginal ROI Production & Builder/Monopoly Router,
Policy Card Delta Optimizer, Trade Arbitrage, Era Score Pacer, CivFishPlanner, and Macro Snowball KPIs.
"""

from __future__ import annotations

from vic6.domain.actions import (
    CitySetProductionAction,
    JoinSecretSocietyAction,
    ProposeDealAction,
    SetCivicAction,
    SetPoliciesAction,
    SetTechAction,
    UnitBuildImprovementAction,
    UnitHarvestAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import (
    CityState,
    DistrictDiscountTracker,
    EmpirePrivateState,
    GameState,
    LuxuryMonopolyStatus,
    MonopolyCorporationState,
    PlayerPublicState,
    SecretSocietyState,
    SecretSocietyType,
    TechCivicItemProgress,
    TileState,
    TileVisibility,
    UnitState,
    VictoryProgressSnapshot,
    YieldVector,
)
from vic6.economy.discount_and_tech import (
    plan_civic_choice,
    plan_district_discount_lock_ins,
    plan_tech_choice,
)
from vic6.economy.district_solver import compute_district_adjacency, plan_district_cluster
from vic6.economy.policies_and_trade import (
    EraPacingMode,
    evaluate_era_score_pacing,
    government_slot_counts,
    optimize_policy_cards,
    plan_trade_arbitrage,
)
from vic6.economy.production_roi import (
    discover_builder_tasks,
    plan_builder_actions,
    plan_city_production_roi,
)
from vic6.engine.civfish_planner import CivFishPlanner
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.macro_sim import simulate_macro_curve


def _owned_grid(width: int = 10, height: int = 10, owner_id: int = 0) -> dict[tuple[int, int], TileState]:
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


def _prog(item_type: str, ratio: float, *, boosted: bool = False, completed: bool = False) -> TechCivicItemProgress:
    return TechCivicItemProgress(
        item_type=item_type,
        cost=100.0,
        progress=100.0 if completed else ratio * 100.0,
        boosted=boosted,
        completed=completed,
    )


# ---------------------------------------------------------------------------
# 1. Multi-City District Cluster Solver (Full-DLC + Secret Societies)
# ---------------------------------------------------------------------------


def test_district_cluster_aqueduct_iz_synergy_and_hansa_commercial_hub() -> None:
    tiles = _owned_grid()
    # Place river-adjacent tiles around city (4,4) so Aqueduct is legal at distance 1
    for pos in [(5, 4), (4, 5), (3, 4)]:
        tiles[pos] = tiles[pos].model_copy(update={"is_river_adjacent": True, "is_fresh_water": True})
    # Place a quarry stone near (5,5) to sweeten IZ cluster
    tiles[(6, 5)] = tiles[(6, 5)].model_copy(update={"resource": "RESOURCE_STONE"})

    city = CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=4, y=4), population=7)
    state = GameState(
        turn=65,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(civ_type="CIVILIZATION_GERMANY", leader_type="LEADER_BARBAROSSA"),
        my_cities=(city,),
        tiles=tiles,
    )
    ger_profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    plan = plan_district_cluster(
        [city],
        [
            (1, "DISTRICT_AQUEDUCT"),
            (1, "DISTRICT_COMMERCIAL_HUB"),
            (1, "DISTRICT_HANSA"),
        ],
        state,
        ger_profile,
    )
    assert len(plan.placements) == 3
    by_type = {p.district_type: p for p in plan.placements}
    aq = by_type["DISTRICT_AQUEDUCT"]
    ch = by_type["DISTRICT_COMMERCIAL_HUB"]
    hz = by_type["DISTRICT_HANSA"]

    # Aqueduct must be adjacent to City Center (dist == 1)
    assert hex_distance(aq.coord, city.coord, map_width=10, wrap_x=False) == 1
    # Hansa MUST be adjacent to BOTH Aqueduct (+2) and Commercial Hub (+2) for massive cluster synergy!
    assert hex_distance(hz.coord, aq.coord, map_width=10, wrap_x=False) == 1
    assert hex_distance(hz.coord, ch.coord, map_width=10, wrap_x=False) == 1
    assert hz.adjacency_bonus >= 5.0
    assert plan.decision_traces and plan.decision_traces[0].subsystem == "DISTRICT_CLUSTER"


def test_district_solver_enforces_korea_gaul_vietnam_kongo_and_luxury_protection() -> None:
    tiles = _owned_grid()
    city = CityState(city_id=1, owner_id=0, name="Capital", coord=HexCoord(x=4, y=4), population=7)

    # Mark (5,4) as Hills + existing Theater adjacent to it at (6,4), and (2,4) as isolated Hills
    tiles[(5, 4)] = tiles[(5, 4)].model_copy(update={"is_hills": True})
    tiles[(6, 4)] = tiles[(6, 4)].model_copy(update={"district": "DISTRICT_THEATER"})
    tiles[(2, 4)] = tiles[(2, 4)].model_copy(update={"is_hills": True})
    # Mark (3,5) as Luxury Tea (MUST NEVER BE OVERWRITTEN!) and (3,3) as Forest (for Vietnam)
    tiles[(3, 5)] = tiles[(3, 5)].model_copy(update={"resource": "RESOURCE_TEA", "is_hills": True})
    tiles[(3, 3)] = tiles[(3, 3)].model_copy(update={"feature": "FEATURE_FOREST"})

    base_state = GameState(
        turn=45,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_cities=(city,),
        tiles=tiles,
    )

    # Korea Seowon: MUST pick isolated Hills (2,4) with +4, NOT (5,4) (+3 due to Theater) or Tea (3,5)!
    korea = resolve_civ_profile("CIVILIZATION_KOREA", "LEADER_SEONDEOK")
    ko_plan = plan_district_cluster([city], [(1, "DISTRICT_SEOWON")], base_state, korea)
    assert len(ko_plan.placements) == 1
    assert ko_plan.placements[0].coord == HexCoord(x=2, y=4)
    assert ko_plan.placements[0].adjacency_bonus == 4.0

    # Gaul: forbid specialty district at distance 1 from City Center
    gaul = resolve_civ_profile("CIVILIZATION_GAUL", "LEADER_AMBIORIX")
    gaul_plan = plan_district_cluster([city], [(1, "DISTRICT_CAMPUS")], base_state, gaul)
    assert len(gaul_plan.placements) == 1
    assert hex_distance(gaul_plan.placements[0].coord, city.coord, map_width=10, wrap_x=False) >= 2
    assert gaul_plan.placements[0].coord != HexCoord(x=3, y=5)  # Never overwrite Tea!

    # Vietnam: ONLY legal on Woods/Rainforest/Marsh -> MUST pick (3,3)!
    vietnam = resolve_civ_profile("CIVILIZATION_VIETNAM", "LEADER_LADY_TRIEU")
    vn_plan = plan_district_cluster([city], [(1, "DISTRICT_CAMPUS")], base_state, vietnam)
    assert len(vn_plan.placements) == 1
    assert vn_plan.placements[0].coord == HexCoord(x=3, y=3)

    # Kongo (Mvemba): forbid Holy Site completely
    kongo = resolve_civ_profile("CIVILIZATION_KONGO", "LEADER_MVEMBA")
    ko_hs_plan = plan_district_cluster([city], [(1, "DISTRICT_HOLY_SITE")], base_state, kongo)
    assert len(ko_hs_plan.placements) == 0


def test_owls_gilded_vault_and_ley_line_boost_district_adjacency() -> None:
    tiles = _owned_grid()
    tiles[(5, 4)] = tiles[(5, 4)].model_copy(update={"is_river_adjacent": True})
    tiles[(6, 4)] = tiles[(6, 4)].model_copy(update={"has_ley_line": True})
    city = CityState(city_id=1, owner_id=0, name="Rome", coord=HexCoord(x=4, y=4), population=4)

    generic = resolve_civ_profile("CIVILIZATION_ROME", "LEADER_TRAJAN")
    state_plain = GameState(
        turn=60,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_cities=(city,),
        tiles=tiles,
    )
    state_owls = state_plain.model_copy(
        update={
            "empire": EmpirePrivateState(
                secret_societies=SecretSocietyState(joined=SecretSocietyType.OWLS_OF_MINERVA)
            )
        }
    )

    adj_plain, comps_plain = compute_district_adjacency(
        HexCoord(x=5, y=4), "DISTRICT_COMMERCIAL_HUB", state_plain, generic, planned={}
    )
    adj_owls, comps_owls = compute_district_adjacency(
        HexCoord(x=5, y=4), "DISTRICT_COMMERCIAL_HUB", state_owls, generic, planned={}
    )
    # River (+2) + Ley Line (+2) = 4.0 plain; Owls adds Gilded Vault Culture bonus (+3.0 -> 7.0)!
    assert comps_plain["ley_line"] == 2.0
    assert adj_plain == 4.0
    assert adj_owls > adj_plain
    assert comps_owls["owls_gilded_vault_culture"] == 3.0


# ---------------------------------------------------------------------------
# 2. 40% District Discount Lock-In & 60%/50%/0% Eureka/Inspiration Stop
# ---------------------------------------------------------------------------


def test_district_discount_locks_lowest_production_eligible_city_first() -> None:
    tiles = _owned_grid(12, 10)
    # City 1 (High Prod 18/turn), City 2 (Low Prod 5/turn), City 3 (Pop 2 but already has 1 district -> AT CAP!)
    c_high = CityState(
        city_id=1,
        owner_id=0,
        name="Capital",
        coord=HexCoord(x=2, y=2),
        population=7,
        yields=YieldVector(production=18.0),
    )
    c_low = CityState(
        city_id=2,
        owner_id=0,
        name="Frontier",
        coord=HexCoord(x=8, y=2),
        population=2,
        yields=YieldVector(production=5.0),
    )
    c_capped = CityState(
        city_id=3,
        owner_id=0,
        name="CappedTown",
        coord=HexCoord(x=5, y=7),
        population=2,
        districts=("DISTRICT_COMMERCIAL_HUB",),
        yields=YieldVector(production=3.0),
    )

    # A=3 unlocked types, B=3 completed total -> B >= A!
    # Campus has C_t = 0 < 3/3 = 1 -> 1 discounted Campus slot available (40% off)!
    tracker = DistrictDiscountTracker(
        unlocked_specialty_types=3,
        completed_specialty_total=3,
        placed_or_completed_by_type={
            "DISTRICT_GOVERNMENT": 1,
            "DISTRICT_COMMERCIAL_HUB": 2,
            "DISTRICT_CAMPUS": 0,
        },
    )
    state = GameState(
        turn=55,
        map_width=12,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            techs={
                "TECH_WRITING": _prog("TECH_WRITING", 1.0, completed=True),
                "TECH_CURRENCY": _prog("TECH_CURRENCY", 1.0, completed=True),
            },
            civics={
                "CIVIC_STATE_WORKFORCE": _prog("CIVIC_STATE_WORKFORCE", 1.0, completed=True),
            },
            district_discount=tracker,
        ),
        my_cities=(c_high, c_low, c_capped),
        tiles=tiles,
    )
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    actions, traces = plan_district_discount_lock_ins(state, profile)
    assert len(actions) == 1
    act = actions[0]
    assert isinstance(act, CitySetProductionAction)
    # Must pick Frontier (city_id=2, prod=5), skipping CappedTown (no pop slot) and beating Capital (prod=18)!
    assert act.city_id == 2
    assert act.item_type == "DISTRICT_CAMPUS"
    assert traces[0].subsystem == "DISTRICT_DISCOUNT"
    assert traces[0].chosen.components["discount_pct"] == 40.0


def test_eureka_stop_rule_standard_60_china_50_babylon_0_and_civic_inspiration() -> None:
    std_profile = resolve_civ_profile("CIVILIZATION_ROME", "LEADER_TRAJAN")
    china_profile = resolve_civ_profile("CIVILIZATION_CHINA", "LEADER_QIN")
    babylon_profile = resolve_civ_profile("CIVILIZATION_BABYLON_STK", "LEADER_HAMMURABI")

    state_52 = GameState(
        turn=20,
        empire=EmpirePrivateState(
            current_tech="TECH_WRITING",
            techs={
                "TECH_ANIMAL_HUSBANDRY": _prog("TECH_ANIMAL_HUSBANDRY", 1.0, completed=True),
                "TECH_MINING": _prog("TECH_MINING", 1.0, completed=True),
                "TECH_POTTERY": _prog("TECH_POTTERY", 1.0, completed=True),
                "TECH_WRITING": _prog("TECH_WRITING", 0.52),
            },
        ),
    )
    # Standard (60% stop): 0.52 < 0.59 -> keeps researching TECH_WRITING (returns None)
    assert plan_tech_choice(state_52, std_profile) is None

    # China (50% stop): 0.52 >= 0.49 -> PAUSES TECH_WRITING and switches!
    cn_choice = plan_tech_choice(state_52, china_profile)
    assert cn_choice is not None
    assert isinstance(cn_choice.action, SetTechAction)
    assert cn_choice.action.tech_type != "TECH_WRITING"

    # Babylon (0% stop): pauses reliable eureka tech even at 0.08 progress!
    state_babylon = GameState(
        turn=12,
        empire=EmpirePrivateState(
            current_tech="TECH_WRITING",
            techs={
                "TECH_ANIMAL_HUSBANDRY": _prog("TECH_ANIMAL_HUSBANDRY", 1.0, completed=True),
                "TECH_WRITING": _prog("TECH_WRITING", 0.08),
            },
        ),
    )
    bab_choice = plan_tech_choice(state_babylon, babylon_profile)
    assert bab_choice is not None
    assert isinstance(bab_choice.action, SetTechAction)
    assert bab_choice.action.tech_type != "TECH_WRITING"

    # Standard 60% Civic Inspiration stop on CIVIC_FEUDALISM
    state_civic = GameState(
        turn=68,
        empire=EmpirePrivateState(
            current_civic="CIVIC_FEUDALISM",
            civics={
                "CIVIC_CODE_OF_LAWS": _prog("CIVIC_CODE_OF_LAWS", 1.0, completed=True),
                "CIVIC_FEUDALISM": _prog("CIVIC_FEUDALISM", 0.61),
            },
        ),
    )
    civ_choice = plan_civic_choice(state_civic, std_profile)
    assert civ_choice is not None
    assert isinstance(civ_choice.action, SetCivicAction)
    assert civ_choice.action.civic_type != "CIVIC_FEUDALISM"


# ---------------------------------------------------------------------------
# 3. Marginal ROI Production Queue & Builder/Monopoly Router
# ---------------------------------------------------------------------------


def test_production_roi_trader_voidsingers_obelisk_and_monopoly_product() -> None:
    tiles = _owned_grid()
    city = CityState(
        city_id=1,
        owner_id=0,
        name="St. Petersburg",
        coord=HexCoord(x=4, y=4),
        is_capital=True,
        population=6,
        housing=8.0,
        buildings=("BUILDING_MONUMENT",),
        product_slots_total=2,
        product_slots_filled=0,
    )
    profile = resolve_civ_profile("CIVILIZATION_RUSSIA", "LEADER_PETER_GREAT")

    # Case A: Idle trade route + Owls of Minerva -> UNIT_TRADER wins highest ROI!
    state_trade = GameState(
        turn=35,
        empire=EmpirePrivateState(
            trade_routes_cap=1,
            trade_routes_used=0,
            civics={"CIVIC_FOREIGN_TRADE": _prog("CIVIC_FOREIGN_TRADE", 1.0, completed=True)},
            secret_societies=SecretSocietyState(joined=SecretSocietyType.OWLS_OF_MINERVA),
        ),
        my_cities=(city,),
        tiles=tiles,
    )
    act_a, trace_a = plan_city_production_roi(city, state_trade, profile)
    assert act_a is not None and act_a.item_type == "UNIT_TRADER"
    assert trace_a is not None and trace_a.subsystem == "PRODUCTION_ROI"

    # Case B: Voidsingers + no Monument yet -> Old God Obelisk scores huge ROI
    city_no_mon = city.model_copy(update={"buildings": (), "population": 1})
    state_void = GameState(
        turn=30,
        empire=EmpirePrivateState(
            trade_routes_cap=0,
            secret_societies=SecretSocietyState(joined=SecretSocietyType.VOIDSINGERS),
        ),
        my_cities=(city_no_mon,),
        tiles=tiles,
    )
    act_b, _ = plan_city_production_roi(city_no_mon, state_void, profile)
    assert act_b is not None and act_b.item_type == "BUILDING_MONUMENT"

    # Case C: Corporation unlocked + open product slots -> PROJECT_CREATE_CORPORATION_PRODUCT wins!
    state_corp = GameState(
        turn=145,
        empire=EmpirePrivateState(
            trade_routes_cap=2,
            trade_routes_used=2,
            monopolies=MonopolyCorporationState(
                luxuries={
                    "RESOURCE_TEA": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_TEA",
                        owned_improved=3,
                        owned_total=3,
                        world_total_known=4,
                        has_industry=True,
                        has_corporation=True,
                    )
                }
            ),
        ),
        my_cities=(city,) * 12,
        my_units=(
            UnitState(unit_id=1, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=4, y=4), build_charges=3),
        )
        * 12,
        tiles=tiles,
    )
    act_c, _ = plan_city_production_roi(city, state_corp, profile)
    assert act_c is not None and act_c.item_type == "PROJECT_CREATE_CORPORATION_PRODUCT"


def test_builder_router_prioritizes_repair_industry_magnus_chop_and_respects_vietnam() -> None:
    tiles = _owned_grid()
    tiles[(5, 4)] = tiles[(5, 4)].model_copy(update={"improvement": "IMPROVEMENT_MINE", "is_pillaged": True})
    tiles[(4, 5)] = tiles[(4, 5)].model_copy(update={"resource": "RESOURCE_TEA", "improvement": "IMPROVEMENT_PLANTATION"})
    tiles[(3, 4)] = tiles[(3, 4)].model_copy(update={"feature": "FEATURE_FOREST"})

    city = CityState(
        city_id=1,
        owner_id=0,
        name="Aachen",
        coord=HexCoord(x=4, y=4),
        governor_type="GOVERNOR_THE_RESOURCE_MANAGER",
    )
    state = GameState(
        turn=50,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            techs={"TECH_CURRENCY": _prog("TECH_CURRENCY", 1.0, completed=True)},
            monopolies=MonopolyCorporationState(
                luxuries={
                    "RESOURCE_TEA": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_TEA",
                        owned_improved=2,
                        owned_total=2,
                        world_total_known=4,
                    )
                }
            ),
        ),
        my_cities=(city,),
        my_units=(
            UnitState(unit_id=10, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=4, y=5), build_charges=3, is_civilian=True),
            UnitState(unit_id=11, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=3, y=4), build_charges=3, is_civilian=True),
        ),
        tiles=tiles,
    )

    ger = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")
    tasks_ger = discover_builder_tasks(state, ger)
    kinds_ger = [t.task_kind for t in tasks_ger[:3]]
    assert kinds_ger == ["REPAIR", "INDUSTRY", "MAGNUS_CHOP"]

    # Vietnam MUST NOT schedule MAGNUS_CHOP on Forest!
    vn = resolve_civ_profile("CIVILIZATION_VIETNAM", "LEADER_LADY_TRIEU")
    tasks_vn = discover_builder_tasks(state, vn)
    assert all(t.task_kind != "MAGNUS_CHOP" for t in tasks_vn)

    # Standing builders emit exact build/harvest actions
    tiles_no_pillage = dict(tiles)
    tiles_no_pillage[(5, 4)] = tiles_no_pillage[(5, 4)].model_copy(update={"is_pillaged": False})
    state2 = state.model_copy(update={"tiles": tiles_no_pillage})
    b_acts, _ = plan_builder_actions(state2, ger)
    assert any(isinstance(a, UnitBuildImprovementAction) and a.improvement_type == "IMPROVEMENT_INDUSTRY" for a in b_acts)
    assert any(isinstance(a, UnitHarvestAction) and a.unit_id == 11 for a in b_acts)


# ---------------------------------------------------------------------------
# 4. Policy Card Delta Optimizer, Trade Arbitrage & Era Score Pacer
# ---------------------------------------------------------------------------


def test_policy_delta_owls_extra_slot_trade_arbitrage_and_era_pacer() -> None:
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")
    state = GameState(
        turn=40,
        empire=EmpirePrivateState(
            current_government="GOVERNMENT_CHIEFDOM",
            faith=30.0,  # Already past Pantheon -> drop God King!
            can_change_policies_free=True,
            active_policies=("POLICY_DISCIPLINE", "POLICY_GOD_KING"),
            unlocked_policies=(
                "POLICY_DISCIPLINE",
                "POLICY_AGOGE",
                "POLICY_GOD_KING",
                "POLICY_URBAN_PLANNING",
                "POLICY_SERFDOM",
                "POLICY_NATURAL_PHILOSOPHY",
            ),
            secret_societies=SecretSocietyState(joined=SecretSocietyType.OWLS_OF_MINERVA),
            luxury_counts={"RESOURCE_TEA": 2, "RESOURCE_SILK": 1},
            diplomatic_favor=25,
            era_score=20,
            era_dark_threshold=12,
            era_golden_threshold=25,
            turns_until_era_end=6,
        ),
        my_cities=(
            CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=2, y=2), districts=("DISTRICT_CAMPUS",)),
            CityState(city_id=2, owner_id=0, name="Berlin", coord=HexCoord(x=6, y=2), districts=("DISTRICT_CAMPUS",)),
        ),
        players=(
            PlayerPublicState(
                player_id=1,
                civ_type="CIVILIZATION_ROME",
                leader_type="LEADER_TRAJAN",
                is_met=True,
                gold=200.0,
                gold_per_turn=25.0,
                open_borders_from_us=False,
            ),
            PlayerPublicState(
                player_id=2,
                civ_type="CIVILIZATION_FRANCE",
                leader_type="LEADER_CATHERINE_DE_MEDICI",
                is_met=True,
                gold=200.0,
                gold_per_turn=25.0,
                open_borders_from_us=False,
                victory_progress=VictoryProgressSnapshot(monopoly_tourism_modifier_pct=85.0),
            ),
        ),
    )

    # Owls of Minerva adds +1 Economic slot to Chiefdom -> (1, 2, 0, 0)
    assert government_slot_counts(state, profile) == (1, 2, 0, 0)

    pol_act, pol_trace = optimize_policy_cards(state, profile)
    assert isinstance(pol_act, SetPoliciesAction)
    assert len(pol_act.policies) == 3  # 1 Mil + 2 Econ
    assert "POLICY_GOD_KING" not in pol_act.policies
    assert "POLICY_SERFDOM" in pol_act.policies
    assert "POLICY_NATURAL_PHILOSOPHY" in pol_act.policies
    assert pol_trace is not None and pol_trace.chosen.components["delta"] > 0.0

    # Trade Arbitrage: sells surplus TEA (count=2), keeps SILK (count=1), sells Open Borders ONLY to Rome (NOT Culture-threat France!)
    trade_acts, _ = plan_trade_arbitrage(state)
    deals = [a for a in trade_acts if isinstance(a, ProposeDealAction)]
    assert any("RESOURCE:RESOURCE_TEA:1" in d.offer_items for d in deals)
    assert all("RESOURCE:RESOURCE_SILK:1" not in d.offer_items for d in deals)
    assert any(d.target_player_id == 1 and "OPEN_BORDERS" in d.offer_items for d in deals)
    assert not any(d.target_player_id == 2 and "OPEN_BORDERS" in d.offer_items for d in deals)
    assert any(any(it.startswith("DIPLO_FAVOR:") for it in d.offer_items) for d in deals)

    # Era Score Pacer: 20 vs 25 Golden with 6 turns left -> GOLDEN_SPRINT!
    era = evaluate_era_score_pacing(state)
    assert era.mode == EraPacingMode.GOLDEN_SPRINT
    assert era.golden_gap == 5

    # Dark Age risk check
    state_dark = state.model_copy(
        update={"empire": state.empire.model_copy(update={"era_score": 9, "turns_until_era_end": 5})}
    )
    assert evaluate_era_score_pacing(state_dark).mode == EraPacingMode.DARK_AGE_AVOID

    # Golden Locked Conserve check
    state_gold = state.model_copy(
        update={"empire": state.empire.model_copy(update={"era_score": 26, "turns_until_era_end": 5})}
    )
    assert evaluate_era_score_pacing(state_gold).mode == EraPacingMode.GOLDEN_LOCKED_CONSERVE


# ---------------------------------------------------------------------------
# 5. Unified CivFishPlanner & Phase 3 Macro Economy Exit Gate KPIs
# ---------------------------------------------------------------------------


def test_civfish_planner_end_to_end_and_emergency_survival_override() -> None:
    tiles = _owned_grid()
    city = CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=4, y=4), is_capital=True, population=4)
    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    state = GameState(
        turn=25,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_GERMANY",
            leader_type="LEADER_BARBAROSSA",
            governor_titles_unspent=1,
            secret_societies=SecretSocietyState(discovered=(SecretSocietyType.OWLS_OF_MINERVA,)),
            can_change_policies_free=True,
            unlocked_policies=("POLICY_DISCIPLINE", "POLICY_URBAN_PLANNING"),
        ),
        my_cities=(city,),
        tiles=tiles,
    )

    planner = CivFishPlanner()
    acts = planner.plan_turn(state, profile)
    assert any(isinstance(a, JoinSecretSocietyAction) and a.society == SecretSocietyType.OWLS_OF_MINERVA for a in acts)
    assert any(isinstance(a, SetPoliciesAction) for a in acts)
    assert any(isinstance(a, SetTechAction) for a in acts)
    assert any(isinstance(a, CitySetProductionAction) for a in acts)
    assert len(planner.last_decision_traces) >= 3

    # Emergency Survival Override: 3 hostile warriors right next to capital -> MUST override to survival defense!
    threat_state = state.model_copy(
        update={
            "visible_enemy_units": (
                UnitState(unit_id=91, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=4), combat_strength=24),
                UnitState(unit_id=92, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=4, y=5), combat_strength=24),
                UnitState(unit_id=93, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=3, y=4), combat_strength=24),
            ),
            "players": (
                PlayerPublicState(
                    player_id=1,
                    civ_type="CIVILIZATION_AZTEC",
                    leader_type="LEADER_MONTEZUMA",
                    is_met=True,
                    at_war=True,
                    military_strength=180,
                ),
            ),
        }
    )
    surv_acts = planner.plan_turn(threat_state, profile)
    prod_acts = [a for a in surv_acts if isinstance(a, CitySetProductionAction)]
    assert prod_acts and prod_acts[0].item_type in {"UNIT_SLINGER", "UNIT_ARCHER", "UNIT_WARRIOR", "BUILDING_WALLS"}


def test_phase3_macro_snowball_exit_gate_kpis() -> None:
    """Verify Phase 3 Exit Gate KPIs across diverse random leaders vs Naive Baseline."""
    for civ, leader in (
        ("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA"),
        ("CIVILIZATION_RUSSIA", "LEADER_PETER_GREAT"),
        ("CIVILIZATION_KOREA", "LEADER_SEONDEOK"),
    ):
        opt = simulate_macro_curve(civ_type=civ, leader_type=leader, optimized=True)
        base = simulate_macro_curve(civ_type=civ, leader_type=leader, optimized=False)

        # Phase 3 Exit Gate targets: T50 >= 3-4 cities, T100 >= 7-9 cities, T130 >= 150 Science/turn
        assert opt.t50.cities >= 3
        assert opt.t100.cities >= 8
        assert opt.t130.science_per_turn >= 150.0
        assert opt.t130.industries >= 1
        assert opt.projected_science_victory_turn <= 235

        # Massive margin over naive baseline
        assert opt.t130.science_per_turn >= base.t130.science_per_turn * 4.0
        assert opt.projected_science_victory_turn <= base.projected_science_victory_turn - 70

    # Babylon Hammurabi (-50% raw science/turn, 100% Eureka leapfrog) still crushes baseline!
    bab_opt = simulate_macro_curve(
        civ_type="CIVILIZATION_BABYLON_STK", leader_type="LEADER_HAMMURABI", optimized=True
    )
    bab_base = simulate_macro_curve(
        civ_type="CIVILIZATION_BABYLON_STK", leader_type="LEADER_HAMMURABI", optimized=False
    )
    assert bab_opt.t100.cities >= 8
    assert bab_opt.projected_science_victory_turn <= bab_base.projected_science_victory_turn - 60


def test_civfish_planner_runs_multi_turn_over_real_tcp_firetuner() -> None:
    """Verify Phase 3 CivFishPlanner + Phase 1 LiveFireTunerBridge + ActionCompiler work end-to-end."""
    from vic6.bridge.live_bridge import LiveFireTunerBridge
    from vic6.bridge.tuner_client import FireTunerClient
    from vic6.engine.mvp_runner import TurnRunner
    from vic6.sim.fake_civ6_lua import (
        FakeCity,
        FakeCiv6World,
        FakeLuxuryStatus,
        FakePlayer,
        FakePlot,
        FakeUnit,
    )
    from vic6.sim.fake_tuner_server import FakeFireTunerServer, MutableFakeGameSession

    plots = {
        (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", is_hills=True, is_fresh_water=True, owner=0),
        (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", owner=0),
        (2, 3): FakePlot(2, 3, TileVisibility.VISIBLE, "TERRAIN_GRASS", owner=0),
        (8, 6): FakePlot(8, 6, TileVisibility.UNREVEALED, "TERRAIN_DESERT", resource="RESOURCE_CANARY"),
    }
    p0 = FakePlayer(
        player_id=0,
        civ_type="CIVILIZATION_GERMANY",
        leader_type="LEADER_BARBAROSSA",
        gold=200.0,
        science_yield=15.0,
        culture_yield=12.0,
        governor_points=1,
        governor_points_spent=0,
        discovered_societies=[SecretSocietyType.OWLS_OF_MINERVA.value],
        luxury_monopolies=[FakeLuxuryStatus("RESOURCE_TEA", 2, 2, 4)],
    )
    p1 = FakePlayer(
        player_id=1,
        civ_type="CIVILIZATION_ROME",
        leader_type="LEADER_TRAJAN",
        met_by_local=True,
        delegation_from_local=False,
        military_strength=90,
    )
    world = FakeCiv6World(
        turn=15,
        width=10,
        height=8,
        players={0: p0, 1: p1},
        plots=plots,
        cities=[FakeCity(1, 0, "Aachen", 2, 2, is_capital=True, population=3, current_production="")],
        units=[
            FakeUnit(10, 0, "UNIT_WARRIOR", 2, 2, hp=100, combat=20, moves_remaining=2.0),
            FakeUnit(11, 0, "UNIT_BUILDER", 3, 2, hp=100, combat=0, moves_remaining=2.0, build_charges=3),
        ],
    )
    session = MutableFakeGameSession(world=world)

    with FakeFireTunerServer(session) as srv:
        bridge = LiveFireTunerBridge(FireTunerClient(host="127.0.0.1", port=srv.port))
        bridge.connect()
        try:
            runner = TurnRunner(bridge, planner=CivFishPlanner())
            summaries = runner.run_turns(max_turns=3)
            assert len(summaries) == 3
            assert all(s.ended_turn for s in summaries)
            assert [s.turn for s in summaries] == [15, 16, 17]
            assert session.world.turn == 18
        finally:
            bridge.close()


def test_gold_spending_bfs_scouting_barb_flee_open_borders_and_early_resign() -> None:
    """Verify Gold Spending (upgrades/purchases/tiles), BFS frontier scouting, barb flee, Open Borders deal, and Early Resign."""
    import lupa

    from vic6.bridge.action_compiler import compile_action_lua, parse_action_output
    from vic6.domain.actions import (
        CityPurchaseAction,
        CityPurchaseTileAction,
        UnitMoveAction,
        UnitUpgradeAction,
    )
    from vic6.economy.production_roi import plan_gold_spending
    from vic6.tactics.early_survival import assess_early_survival, plan_non_engaged_unit_movement
    from vic6.tactics.settle_planner import plan_settler_action

    profile = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")

    # 1. Gold Spending: upgrades Slinger (on owned tile), buys Settler/Monument/Luxury tile!
    tiles = _owned_grid(width=10, height=10)
    tiles[(7, 4)] = TileState(
        coord=HexCoord(x=7, y=4),
        visibility=TileVisibility.VISIBLE,
        terrain="TERRAIN_GRASS",
        is_hills=True,
        resource="RESOURCE_DIAMONDS",
        owner_id=None,
    )
    state_gold = GameState(
        turn=45,
        game_speed="GAMESPEED_ONLINE",
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(
            treasury_gold=700.0,
            techs={"TECH_ARCHERY": _prog("TECH_ARCHERY", 1.0, completed=True)},
            civics={"CIVIC_EARLY_EMPIRE": _prog("CIVIC_EARLY_EMPIRE", 1.0, completed=True)},
        ),
        my_cities=(
            CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=4, y=4), is_capital=True, population=4),
        ),
        my_units=(
            UnitState(unit_id=10, owner_id=0, unit_type="UNIT_SLINGER", coord=HexCoord(x=4, y=4), ranged_strength=15),
        ),
        tiles=tiles,
    )
    g_acts, _, upg_ids = plan_gold_spending(state_gold, profile)
    assert 10 in upg_ids
    assert any(isinstance(a, UnitUpgradeAction) and a.unit_id == 10 for a in g_acts)
    assert any(isinstance(a, CityPurchaseAction) and a.item_type == "UNIT_SETTLER" for a in g_acts)
    assert any(isinstance(a, CityPurchaseTileAction) and a.target == HexCoord(x=7, y=4) for a in g_acts)

    # 2. BFS Global Frontier Scouting: Scout at (2,2) surrounded by revealed 2-ring still walks toward distant fog at x=8!
    scout_tiles = {
        (x, y): TileState(coord=HexCoord(x=x, y=y), visibility=TileVisibility.VISIBLE, terrain="TERRAIN_GRASS")
        for x in range(0, 8)
        for y in range(0, 6)
    }
    scout_unit = UnitState(unit_id=20, owner_id=0, unit_type="UNIT_SCOUT", coord=HexCoord(x=2, y=2), moves_remaining=3.0)
    state_scout = GameState(
        turn=15,
        map_width=14,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_units=(scout_unit,),
        tiles=scout_tiles,
    )
    mv = plan_non_engaged_unit_movement(
        scout_unit, state_scout, assess_early_survival(state_scout), reserved_coords={scout_unit.coord}
    )
    assert isinstance(mv, UnitMoveAction) and (
        mv.target.x > scout_unit.coord.x or mv.target.y > scout_unit.coord.y
    )

    # 3. Anti-Barbarian Civilian Flee: unescorted Settler & Builder within 2 tiles of Barbarian flee away!
    barb = UnitState(unit_id=99, owner_id=63, unit_type="UNIT_WARRIOR", coord=HexCoord(x=5, y=4), combat_strength=20)
    settler_endangered = UnitState(
        unit_id=30, owner_id=0, unit_type="UNIT_SETTLER", coord=HexCoord(x=4, y=4), combat_strength=0, is_civilian=True
    )
    builder_endangered = UnitState(
        unit_id=31, owner_id=0, unit_type="UNIT_BUILDER", coord=HexCoord(x=4, y=5), combat_strength=0, build_charges=3, is_civilian=True
    )
    state_barb = GameState(
        turn=30,
        map_width=10,
        map_height=10,
        wrap_x=False,
        empire=EmpirePrivateState(),
        my_cities=(CityState(city_id=1, owner_id=0, name="Aachen", coord=HexCoord(x=2, y=4), is_capital=True),),
        my_units=(settler_endangered, builder_endangered),
        visible_enemy_units=(barb,),
        tiles=tiles,
    )
    s_act, _ = plan_settler_action(settler_endangered, state_barb, profile)
    assert isinstance(s_act, UnitMoveAction)
    assert s_act.target.x <= settler_endangered.coord.x  # Fled away from barb at x=5!
    b_acts, _ = plan_builder_actions(state_barb, profile)
    assert any(isinstance(a, UnitMoveAction) and a.unit_id == 31 and a.target.x <= 4 for a in b_acts)

    # 4. Real DealManager Open Borders Lua execution
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    sent_actions: list[int] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec_deal = lambda a: sent_actions.append(int(a))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        Players = {
            [0] = { GetDiplomacy = function() return { IsAtWarWith = function() return false end, HasOpenBordersFrom = function() return false end } end },
        }
        DealDirection = { OUTGOING = 1 }
        DealItemTypes = { AGREEMENTS = 10, GOLD = 11 }
        DealAgreementTypes = { OPEN_BORDERS = 99 }
        DealProposalAction = { PROPOSED = 1, ACCEPTED = 2 }
        local fakeItem = {
            SetSubType = function() end,
            SetDuration = function() end,
            GetMaxAmount = function() return 100 end,
            SetAmount = function() end,
        }
        local fakeDeal = { AddItemOfType = function() return fakeItem end }
        DealManager = {
            ClearWorkingDeal = function() end,
            GetWorkingDeal = function() return fakeDeal end,
            SendWorkingDeal = function(act, _, _) _rec_deal(act) end,
            AreWorkingDealsEqual = function() return true end,
        }
        """
    )
    deal = ProposeDealAction(
        target_player_id=1, offer_items=("OPEN_BORDERS", "GOLD:15"), request_items=("OPEN_BORDERS",)
    )
    lua.execute("(function()\n" + compile_action_lua(deal) + "\nend)()")
    assert parse_action_output("propose_deal", "\n".join(printed)).ok
    assert sent_actions == [1]
    # Immediate repeat on same turn must hit 8-turn cooldown (no LeaderScene spam)
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(deal) + "\nend)()")
    assert "deal_cooldown" in "\n".join(printed)
    assert sent_actions == [1]

    # 5. Early Resign guardrail stops hopeless match after streak
    from vic6.bridge.live_bridge import BlockerProbeResult
    from vic6.domain.actions import Action, ActionResult
    from vic6.domain.state import GamePhase, VictoryPath
    from vic6.domain.trace import TurnEvaluation
    from vic6.engine.mvp_runner import TurnRunner
    from vic6.eval.evaluator import PositionEvaluator
    from vic6.rules.civ_profiles import CivProfile

    class _HopelessEval(PositionEvaluator):
        def evaluate(self, state: GameState, profile: CivProfile | None = None) -> TurnEvaluation:
            return TurnEvaluation(
                turn=state.turn,
                civ_type=state.empire.civ_type,
                leader_type=state.empire.leader_type,
                phase=GamePhase.EXPANSION,
                primary_victory_plan=VictoryPath.SCIENCE,
                win_probability=0.018,
                tempo_score=-25.0,
            )

    class _DummyBridge:
        def __init__(self) -> None:
            self.t = 45

        def capture_state(self) -> GameState:
            return state_gold.model_copy(update={"turn": self.t})

        def probe_blockers(self) -> BlockerProbeResult:
            return BlockerProbeResult(can_end_turn=True, turn_ready=True, blockers=())

        def execute(self, action: Action) -> ActionResult:
            if action.kind == "end_turn":
                self.t += 1
            return ActionResult(ok=True, action_kind=action.kind, message="ok")

    runner = TurnRunner(
        _DummyBridge(),  # type: ignore[arg-type]
        planner=CivFishPlanner(),
        evaluator=_HopelessEval(),
        blocker_settle_s=0.0,
        turbo=True,
    )
    resigned_seen: list[int] = []
    sums = runner.run_turns(
        max_turns=20,
        resign_below=0.05,
        resign_after_turn=45,
        resign_streak=3,
        poll_interval_s=0.001,
        on_resign=lambda s: resigned_seen.append(s.turn),
    )
    assert len(sums) == 3
    assert resigned_seen == [47]
    assert runner.last_resigned_reason is not None and "RESIGNED_HOPELESS" in runner.last_resigned_reason


