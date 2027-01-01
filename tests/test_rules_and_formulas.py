"""Tests for Full-DLC Civ 6 formulas, luxury tables, and compositional CivProfile engine."""

from __future__ import annotations

import math

from vic6.domain.state import (
    DistrictDiscountTracker,
    EmpirePrivateState,
    GameState,
    LuxuryMonopolyStatus,
    MonopolyCorporationState,
    SecretSocietyType,
)
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.rules.formulas import (
    amenity_yield_multiplier,
    district_scaled_cost,
    effective_defender_cs,
    evaluate_district_discount,
    expected_combat_damage,
    hp_damage_cs_penalty,
    rank_secret_societies,
)
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES


def test_exact_combat_damage_formula() -> None:
    even = expected_combat_damage(20, 20)
    assert math.isclose(even.expected_damage, 30.0, rel_tol=1e-6)
    assert math.isclose(even.min_damage, 24.0, rel_tol=1e-6)
    assert math.isclose(even.max_damage, 36.0, rel_tol=1e-6)
    assert not even.expected_kill

    # +36 CS advantage guarantees a 100-HP one-shot kill (min_damage > 100).
    oneshot = expected_combat_damage(56, 20, defender_hp=100)
    assert oneshot.guaranteed_kill
    assert oneshot.expected_kill

    # Wounded penalty & terrain/deity stacking
    assert hp_damage_cs_penalty(100) == 0
    assert hp_damage_cs_penalty(71) == -2
    assert hp_damage_cs_penalty(1) == -9
    def_cs = effective_defender_cs(
        20,
        current_hp=80,
        is_hills=True,
        has_woods_or_rainforest=True,
        across_river=True,
        fortified_turns=2,
        adjacent_friendly_support=1,
        is_deity_ai=True,
    )
    # 20 - 2 + 3 + 3 + 5 + 6 + 2 + 4 = 41
    assert def_cs == 41.0


def test_exact_district_discount_formula() -> None:
    # Case 1: B < A -> no discount
    t1 = DistrictDiscountTracker(
        unlocked_specialty_types=3,
        completed_specialty_total=2,
        placed_or_completed_by_type={"DISTRICT_CAMPUS": 0},
    )
    r1 = evaluate_district_discount(t1, "DISTRICT_CAMPUS")
    assert not r1.is_discounted
    assert r1.remaining_discounted_slots == 0

    # Case 2: A=2, B=3 (ratio=1.5), C_campus=0 -> 40% discount for 2 placements (0 and 1)!
    t2 = DistrictDiscountTracker(
        unlocked_specialty_types=2,
        completed_specialty_total=3,
        placed_or_completed_by_type={"DISTRICT_HOLY_SITE": 3, "DISTRICT_CAMPUS": 0},
    )
    r2 = evaluate_district_discount(t2, "DISTRICT_CAMPUS")
    assert r2.is_discounted
    assert r2.discount_rate == 0.40
    assert r2.remaining_discounted_slots == 2

    # Case 3: Government Plaza gets 25% discount (not 40%)
    r_gov = evaluate_district_discount(t2, "DISTRICT_GOVERNMENT")
    assert r_gov.is_discounted
    assert r_gov.discount_rate == 0.25

    # Case 4: Unique district (e.g., Hansa / Lavra) is excluded from 40% discount
    r_uniq = evaluate_district_discount(t2, "DISTRICT_HANSA")
    assert not r_uniq.is_discounted

    # Case 5: Cost scaling (54 base at 50% tree = 54 * 5.5 = 297; with 40% discount = 178.2)
    assert math.isclose(district_scaled_cost(54.0, 0.5, discount_rate=0.0), 297.0)
    assert math.isclose(district_scaled_cost(54.0, 0.5, discount_rate=0.40), 178.2)


def test_amenity_thresholds_post_2020_gs() -> None:
    assert amenity_yield_multiplier(6) == 0.20
    assert amenity_yield_multiplier(5) == 0.20
    assert amenity_yield_multiplier(4) == 0.10
    assert amenity_yield_multiplier(3) == 0.10
    assert amenity_yield_multiplier(2) == 0.00
    assert amenity_yield_multiplier(-1) == 0.00
    assert amenity_yield_multiplier(-2) == -0.10
    assert amenity_yield_multiplier(-4) == -0.20
    assert amenity_yield_multiplier(-6) == -0.30
    assert amenity_yield_multiplier(-8) == -0.40


def test_full_dlc_compositional_civ_profiles() -> None:
    babylon = resolve_civ_profile("CIVILIZATION_BABYLON_STK", "LEADER_HAMMURABI")
    assert babylon.eureka_boost_fraction == 1.0
    assert babylon.eureka_stop_threshold == 0.0
    assert babylon.science_rate_multiplier == 0.5

    china_yongle = resolve_civ_profile("CIVILIZATION_CHINA", "LEADER_YONGLE")
    assert china_yongle.eureka_stop_threshold == 0.5
    assert china_yongle.has_lijia_projects

    vietnam = resolve_civ_profile("CIVILIZATION_VIETNAM", "LEADER_LADY_TRIEU")
    assert vietnam.district_rules.require_feature_woods_rainforest_marsh

    gaul = resolve_civ_profile("CIVILIZATION_GAUL", "LEADER_AMBIORIX")
    assert gaul.district_rules.forbid_adjacent_to_city_center

    maya = resolve_civ_profile("CIVILIZATION_MAYA", "LEADER_LADY_SIX_SKY")
    assert maya.settle_modifiers.capital_six_tile_bonus
    assert maya.settle_modifiers.no_fresh_water_housing

    kupe = resolve_civ_profile("CIVILIZATION_MAORI", "LEADER_KUPE")
    assert kupe.settle_modifiers.starts_in_ocean
    assert kupe.settle_modifiers.forbid_bonus_harvest

    # Alternate leaders of Kongo: Mvemba forbids Holy Site; Nzinga Mbande allows it!
    mvemba = resolve_civ_profile("CIVILIZATION_KONGO", "LEADER_MVEMBA")
    nzinga = resolve_civ_profile("CIVILIZATION_KONGO", "LEADER_NZINGA_MBANDE")
    assert mvemba.district_rules.forbid_holy_site
    assert not nzinga.district_rules.forbid_holy_site

    # Any unknown / random leader resolves cleanly to the universal baseline.
    generic = resolve_civ_profile("CIVILIZATION_UNKNOWN", "LEADER_RANDOM_NEW")
    assert generic.eureka_stop_threshold == 0.60


def test_monopolies_luxury_table_and_secret_society_ranking() -> None:
    # All 28 standard map luxury resources mapped.
    assert len(LUXURY_INDUSTRY_BONUSES) == 28
    assert LUXURY_INDUSTRY_BONUSES["RESOURCE_MERCURY"].category == "SCIENCE"
    assert LUXURY_INDUSTRY_BONUSES["RESOURCE_TEA"].corporation_pct == 30
    assert LUXURY_INDUSTRY_BONUSES["RESOURCE_GYPSUM"].category == "BUILDING_PROD"
    assert LUXURY_INDUSTRY_BONUSES["RESOURCE_FURS"].category == "CIVILIAN_PROD"

    # Russia with Amber luxuries should pick Voidsingers #1!
    russia_state = GameState(
        turn=20,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_RUSSIA",
            leader_type="LEADER_PETER_GREAT",
            monopolies=MonopolyCorporationState(
                enabled=True,
                luxuries={
                    "RESOURCE_AMBER": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_AMBER",
                        owned_improved=2,
                        owned_total=2,
                        world_total_known=4,
                    )
                },
            ),
        ),
    )
    russia_prof = resolve_civ_profile("CIVILIZATION_RUSSIA", "LEADER_PETER_GREAT")
    russia_recs = rank_secret_societies(russia_state, russia_prof)
    assert russia_recs[0].society == SecretSocietyType.VOIDSINGERS

    # Germany with Tea luxuries should pick Owls of Minerva #1!
    germany_state = GameState(
        turn=20,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_GERMANY",
            leader_type="LEADER_BARBAROSSA",
            monopolies=MonopolyCorporationState(
                enabled=True,
                luxuries={
                    "RESOURCE_TEA": LuxuryMonopolyStatus(
                        resource_type="RESOURCE_TEA",
                        owned_improved=2,
                        owned_total=2,
                        world_total_known=4,
                    )
                },
            ),
        ),
    )
    germany_prof = resolve_civ_profile("CIVILIZATION_GERMANY", "LEADER_BARBAROSSA")
    germany_recs = rank_secret_societies(germany_state, germany_prof)
    assert germany_recs[0].society == SecretSocietyType.OWLS_OF_MINERVA
    # Hermetic Order is penalized for zero-Ley-Line RNG risk on Deity.
    assert germany_recs[-1].society == SecretSocietyType.HERMETIC_ORDER
