"""Tests for hard-invariant guardrails and Stockfish-style TurnEvaluation."""

from __future__ import annotations

from vic6.domain.hex_grid import HexCoord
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
)
from vic6.eval.evaluator import HeuristicPositionEvaluator
from vic6.guardrails.invariants import run_hard_guardrails
from vic6.rules.civ_profiles import resolve_civ_profile


def test_guardrails_detect_monopoly_tourism_threat_and_core_invariants() -> None:
    state = GameState(
        turn=50,
        empire=EmpirePrivateState(
            player_id=0,
            civ_type="CIVILIZATION_BABYLON_STK",
            leader_type="LEADER_HAMMURABI",
            treasury_gold=340.0,
            science_per_turn=14.0,
            culture_per_turn=20.0,
            trade_routes_used=0,
            trade_routes_cap=2,
            governor_titles_unspent=1,
            can_change_policies_free=True,
            current_tech="TECH_BRONZE_WORKING",
            techs={
                "TECH_CURRENCY": TechCivicItemProgress(
                    item_type="TECH_CURRENCY", cost=120, progress=120, completed=True
                ),
                "TECH_ECONOMICS": TechCivicItemProgress(
                    item_type="TECH_ECONOMICS", cost=600, progress=600, completed=True
                ),
                "TECH_BRONZE_WORKING": TechCivicItemProgress(
                    item_type="TECH_BRONZE_WORKING", cost=80, progress=10, boosted=False
                ),
            },
            district_discount=DistrictDiscountTracker(
                unlocked_specialty_types=2,
                completed_specialty_total=3,
                placed_or_completed_by_type={"DISTRICT_CAMPUS": 0},
            ),
            secret_societies=SecretSocietyState(
                enabled=True,
                discovered=(SecretSocietyType.OWLS_OF_MINERVA,),
                joined=None,
            ),
            monopolies=MonopolyCorporationState(
                enabled=True,
                great_merchants_available=1,
                luxuries={
                    "RESOURCE_TEA": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_TEA",
                        owned_improved=2,
                        owned_total=2,
                        world_total_known=4,
                        has_industry=False,
                    ),
                    "RESOURCE_MERCURY": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_MERCURY",
                        owned_improved=3,
                        owned_total=3,
                        world_total_known=4,
                        has_industry=True,
                        has_corporation=False,
                    ),
                },
            ),
        ),
        my_cities=(
            CityState(
                city_id=1,
                owner_id=0,
                name="Babylon",
                coord=HexCoord(x=2, y=2),
                is_capital=True,
                amenities=3,
                amenities_needed=1,  # net +2 -> 1 away from +10% Happy!
                loyalty=40.0,
                loyalty_per_turn=-8.0,  # 5 turns to flip!
            ),
        ),
        my_units=(
            UnitState(
                unit_id=10,
                owner_id=0,
                unit_type="UNIT_SETTLER",
                coord=HexCoord(x=3, y=2),
                combat_strength=0,
                is_civilian=True,
            ),
        ),
        visible_enemy_units=(
            UnitState(
                unit_id=90,
                owner_id=1,
                unit_type="UNIT_WARRIOR",
                coord=HexCoord(x=4, y=2),
                combat_strength=20,
            ),
        ),
        players=(
            PlayerPublicState(
                player_id=0,
                civ_type="CIVILIZATION_BABYLON_STK",
                leader_type="LEADER_HAMMURABI",
                is_met=True,
                military_strength=60,
            ),
            PlayerPublicState(
                player_id=1,
                civ_type="CIVILIZATION_FRANCE",
                leader_type="LEADER_CATHERINE_DE_MEDICI",
                is_met=True,
                military_strength=180,
                delegation_sent=False,
                victory_progress=VictoryProgressSnapshot(
                    culture_visiting_tourists=95,
                    culture_needed_tourists=100,
                    tourism_per_turn=250.0,
                    monopoly_tourism_modifier_pct=200.0,
                ),
            ),
        ),
        tiles={
            (2, 2): TileState(coord=HexCoord(x=2, y=2), visibility=TileVisibility.VISIBLE),
            (3, 2): TileState(coord=HexCoord(x=3, y=2), visibility=TileVisibility.VISIBLE),
            (4, 2): TileState(coord=HexCoord(x=4, y=2), visibility=TileVisibility.VISIBLE),
        },
    )

    profile = resolve_civ_profile("CIVILIZATION_BABYLON_STK", "LEADER_HAMMURABI")
    alerts = run_hard_guardrails(state, profile)
    codes = {a.code for a in alerts}

    assert "RIVAL_VICTORY_IMMINENT" in codes
    assert "CIVILIAN_AT_RISK" in codes
    assert "EARLY_RUSH_THREAT" in codes
    assert "MISSING_DELEGATION" in codes
    assert "EUREKA_OVERINVEST_RISK" in codes  # Babylon triggers even at 12.5% because threshold=0%!
    assert "DISTRICT_DISCOUNT_AVAILABLE" in codes
    assert "SECRET_SOCIETY_OPTIMAL_READY" in codes
    assert "MONOPOLY_INDUSTRY_READY" in codes
    assert "MONOPOLY_CORPORATION_READY" in codes
    assert "IDLE_TRADE_ROUTE_SLOT" in codes
    assert "IDLE_TREASURY_HOARDING" in codes
    assert "LOYALTY_FLIP_RISK" in codes
    assert "AMENITY_THRESHOLD_NEAR" in codes
    assert "FREE_POLICY_SWAP_AVAILABLE" in codes


def test_stockfish_evaluator_ranks_strong_position_above_weak_position() -> None:
    evaluator = HeuristicPositionEvaluator()

    strong_cities = tuple(
        CityState(city_id=i, owner_id=0, name=f"City{i}", coord=HexCoord(x=i, y=2))
        for i in range(1, 10)  # 9 cities at T100 (> par 8)
    )
    strong = GameState(
        turn=100,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_GERMANY",
            leader_type="LEADER_BARBAROSSA",
            science_per_turn=140.0,
            culture_per_turn=95.0,
            secret_societies=SecretSocietyState(
                enabled=True,
                joined=SecretSocietyType.OWLS_OF_MINERVA,
                promotion_level=2,
            ),
            monopolies=MonopolyCorporationState(
                enabled=True,
                luxuries={
                    "RESOURCE_TEA": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_TEA",
                        owned_improved=3,
                        owned_total=3,
                        world_total_known=4,
                        has_industry=True,
                        has_corporation=True,
                    )
                },
            ),
        ),
        my_cities=strong_cities,
        players=(
            PlayerPublicState(
                player_id=0,
                civ_type="CIVILIZATION_GERMANY",
                leader_type="LEADER_BARBAROSSA",
                is_met=True,
                military_strength=350,
            ),
        ),
    )

    weak = GameState(
        turn=100,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_GERMANY",
            leader_type="LEADER_BARBAROSSA",
            science_per_turn=30.0,
            culture_per_turn=20.0,
        ),
        my_cities=strong_cities[:3],  # Only 3 cities at T100!
        players=(
            PlayerPublicState(
                player_id=0,
                civ_type="CIVILIZATION_GERMANY",
                leader_type="LEADER_BARBAROSSA",
                is_met=True,
                military_strength=80,
            ),
        ),
    )

    ev_strong = evaluator.evaluate(strong)
    ev_weak = evaluator.evaluate(weak)

    assert ev_strong.win_probability > 0.80
    assert ev_strong.win_probability > ev_weak.win_probability + 0.30
    assert ev_strong.estimated_victory_turn is not None
    assert ev_weak.estimated_victory_turn is not None
    assert ev_strong.estimated_victory_turn < ev_weak.estimated_victory_turn
    summary = ev_strong.format_korean_summary()
    assert "CivFish 평가" in summary
    assert "승률 추정" in summary
