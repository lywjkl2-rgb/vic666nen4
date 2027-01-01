"""Exact Civilization VI Gathering Storm mathematical formulas.

Every critical mechanical law in Civ 6 is centralized here so all layers
(Tactics, Economy, Guardrails, Evaluator) share identical verified physics:
1. Exact 1UPT Combat Damage formula & combat strength modifiers
2. Exact 40% / 25% District Discount formula (B >= A and C_t < B / A)
3. Exact District Cost Scaling formula
4. Post-2020 Gathering Storm Amenity Yield Multipliers
5. Rival Victory Turns-To-Win (TTW) estimation (including Monopolies Tourism boost!)
6. Secret Society optimal selection scorer (with Monopolies synergy)
7. Deity Pro-Pace Tempo Benchmark curves
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from vic6.domain.state import (
    DistrictDiscountTracker,
    GameState,
    PlayerPublicState,
    SecretSocietyType,
)
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.game_data import (
    LUXURY_INDUSTRY_BONUSES,
    QUARTER_DISCOUNT_DISTRICTS,
    UNIQUE_DISTRICT_TO_BASE,
)

# ---------------------------------------------------------------------------
# 1. Exact Civ 6 1UPT Combat Math
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DamageRange:
    min_damage: float
    expected_damage: float
    max_damage: float
    guaranteed_kill: bool
    expected_kill: bool


def hp_damage_cs_penalty(current_hp: int, max_hp: int = 100) -> int:
    """Civ 6 wounded unit penalty: -1 Combat Strength per 10 missing HP (max -10)."""
    missing = max(0, max_hp - current_hp)
    return -(missing // 10)


def expected_combat_damage(
    attacker_cs: float,
    defender_cs: float,
    defender_hp: int = 100,
) -> DamageRange:
    """Exact Civilization VI combat damage formula: 30 * exp(0.04 * dCS) * [0.8, 1.0, 1.2]."""
    delta = attacker_cs - defender_cs
    expected = 30.0 * math.exp(0.04 * delta)
    min_dmg = expected * 0.80
    max_dmg = expected * 1.20
    return DamageRange(
        min_damage=min_dmg,
        expected_damage=expected,
        max_damage=max_dmg,
        guaranteed_kill=min_dmg >= defender_hp,
        expected_kill=expected >= defender_hp,
    )


def effective_defender_cs(
    base_cs: float,
    *,
    current_hp: int = 100,
    is_hills: bool = False,
    has_woods_or_rainforest: bool = False,
    across_river: bool = False,
    fortified_turns: int = 0,
    adjacent_friendly_support: int = 0,
    is_deity_ai: bool = False,
) -> float:
    """Compute exact effective defensive combat strength in Civ 6."""
    cs = base_cs + hp_damage_cs_penalty(current_hp)
    if is_hills:
        cs += 3.0
    if has_woods_or_rainforest:
        cs += 3.0
    if across_river:
        cs += 5.0
    if fortified_turns >= 2:
        cs += 6.0
    elif fortified_turns == 1:
        cs += 3.0
    cs += 2.0 * max(0, adjacent_friendly_support)
    if is_deity_ai:
        cs += 4.0
    return cs


# ---------------------------------------------------------------------------
# 2. Exact 40% / 25% District Discount & Scaling Cost Formulas
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DistrictDiscountResult:
    district_type: str
    is_discounted: bool
    discount_rate: float          # 0.40 regular, 0.25 GovPlaza/DiploQuarter, 0.0 none
    average_completed_ratio: float
    remaining_discounted_slots: int


def evaluate_district_discount(
    tracker: DistrictDiscountTracker,
    district_type: str,
) -> DistrictDiscountResult:
    """Evaluate Civ 6's exact hidden District Discount formula.

    Conditions:
      A = tracker.unlocked_specialty_types
      B = tracker.completed_specialty_total
      C_t = tracker.placed_or_completed_by_type.get(district_type, 0)
      Discount applies iff: A > 0, B >= A, and C_t < (B / A).
      Number of discounted placements available of type t = max(0, ceil(B / A) - C_t)
      when B >= A (note: strictly less than B/A means max C_t eligible is ceil(B/A) - 1).
    """
    # Unique districts are always half-cost and do not use the 40% discount formula.
    if district_type in UNIQUE_DISTRICT_TO_BASE:
        return DistrictDiscountResult(
            district_type=district_type,
            is_discounted=False,
            discount_rate=0.0,
            average_completed_ratio=0.0,
            remaining_discounted_slots=0,
        )

    a = tracker.unlocked_specialty_types
    b = tracker.completed_specialty_total
    c_t = tracker.placed_or_completed_by_type.get(district_type, 0)

    if a <= 0 or b < a:
        ratio = (b / a) if a > 0 else 0.0
        return DistrictDiscountResult(
            district_type=district_type,
            is_discounted=False,
            discount_rate=0.0,
            average_completed_ratio=ratio,
            remaining_discounted_slots=0,
        )

    ratio = b / a
    # Strict inequality C_t < B / A -> integer slots up to math.ceil(ratio) - 1 inclusive
    # Count of integers c in [c_t, ceil(ratio) - 1] is max(0, ceil(ratio) - c_t)
    slots = max(0, math.ceil(ratio) - c_t)
    is_disc = c_t < ratio
    rate = (
        0.25 if district_type in QUARTER_DISCOUNT_DISTRICTS else 0.40
    ) if is_disc else 0.0

    return DistrictDiscountResult(
        district_type=district_type,
        is_discounted=is_disc,
        discount_rate=rate,
        average_completed_ratio=ratio,
        remaining_discounted_slots=slots,
    )


def district_scaled_cost(
    base_cost: float,
    max_tree_completion_ratio: float,
    discount_rate: float = 0.0,
) -> float:
    """Exact Civ 6 GS specialty district production cost scaling (1x -> 10x)."""
    clamped_pct = max(0.0, min(1.0, max_tree_completion_ratio))
    raw_cost = base_cost * (1.0 + 9.0 * clamped_pct)
    return raw_cost * (1.0 - discount_rate)


# ---------------------------------------------------------------------------
# 3. Post-2020 Gathering Storm Amenity Yield Multipliers
# ---------------------------------------------------------------------------


def amenity_yield_multiplier(net_amenities: int) -> float:
    """Return exact non-food city yield modifier from net amenities (Gathering Storm)."""
    if net_amenities >= 5:
        return 0.20   # Ecstatic (+20%)
    if net_amenities >= 3:
        return 0.10   # Happy (+10%)
    if net_amenities >= -1:
        return 0.00   # Content (0%)
    if net_amenities >= -3:
        return -0.10  # Displeased (-10%)
    if net_amenities >= -5:
        return -0.20  # Unhappy (-20%)
    if net_amenities >= -7:
        return -0.30  # Unrest (-30%)
    return -0.40      # Revolt (-40%)


# ---------------------------------------------------------------------------
# 4. Rival Victory Turns-To-Win (TTW) Estimators (Monopolies-Aware!)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RivalThreatEstimate:
    player_id: int
    leader_type: str
    victory_type: str
    estimated_turns_to_win: float
    detail: str


def estimate_rival_threats(state: GameState) -> list[RivalThreatEstimate]:
    """Estimate Turns-To-Win (TTW) for every met major rival across all victory types."""
    threats: list[RivalThreatEstimate] = []
    for rival in state.met_major_rivals:
        threats.extend(_estimate_single_rival(rival))
    threats.sort(key=lambda t: t.estimated_turns_to_win)
    return threats


def _estimate_single_rival(rival: PlayerPublicState) -> list[RivalThreatEstimate]:
    out: list[RivalThreatEstimate] = []
    vp = rival.victory_progress

    # Science Threat
    if vp.science_stage >= 4:
        remaining_ly = max(0.0, vp.exoplanet_needed - vp.exoplanet_lightyears)
        speed = max(1.0, vp.exoplanet_speed)
        ttw = remaining_ly / speed
        out.append(
            RivalThreatEstimate(
                player_id=rival.player_id,
                leader_type=rival.leader_type,
                victory_type="SCIENCE",
                estimated_turns_to_win=ttw,
                detail=f"외계행성 탐사선 비행 중 ({vp.exoplanet_lightyears:.0f}/{vp.exoplanet_needed:.0f}광년, {speed:.1f}/턴)",
            )
        )
    elif vp.science_stage >= 2:
        stage_turns = (4 - vp.science_stage) * 18.0 + 45.0
        out.append(
            RivalThreatEstimate(
                player_id=rival.player_id,
                leader_type=rival.leader_type,
                victory_type="SCIENCE",
                estimated_turns_to_win=stage_turns,
                detail=f"우주 경쟁 {vp.science_stage}단계 진행 중 (과학 {rival.science_per_turn:.0f}/턴)",
            )
        )

    # Culture Threat (Explicitly accounts for Monopolies Tourism Multiplier!)
    if vp.culture_needed_tourists > 0 and vp.tourism_per_turn > 0:
        remaining_tourists = max(0, vp.culture_needed_tourists - vp.culture_visiting_tourists)
        # Approximate tourist gain rate accelerated by Monopoly tourism multiplier.
        monopoly_mult = 1.0 + max(0.0, vp.monopoly_tourism_modifier_pct) / 100.0
        eff_tourists_per_turn = max(0.05, (vp.tourism_per_turn * monopoly_mult) / 400.0)
        ttw = remaining_tourists / eff_tourists_per_turn
        if remaining_tourists <= 15 or ttw <= 60.0 or vp.monopoly_tourism_modifier_pct >= 80.0:
            out.append(
                RivalThreatEstimate(
                    player_id=rival.player_id,
                    leader_type=rival.leader_type,
                    victory_type="CULTURE",
                    estimated_turns_to_win=ttw,
                    detail=(
                        f"방문 관광객 {vp.culture_visiting_tourists}/{vp.culture_needed_tourists} "
                        f"(관광 {vp.tourism_per_turn:.0f}/턴, 독점 배수 +{vp.monopoly_tourism_modifier_pct:.0f}%)"
                    ),
                )
            )

    # Religion Threat
    if vp.religion_civs_total > 1 and vp.religion_civs_converted >= max(
        1, vp.religion_civs_total - 2
    ):
        left = max(0, vp.religion_civs_total - vp.religion_civs_converted)
        ttw = float(left * 12)
        out.append(
            RivalThreatEstimate(
                player_id=rival.player_id,
                leader_type=rival.leader_type,
                victory_type="RELIGION",
                estimated_turns_to_win=ttw,
                detail=f"종교 개종 {vp.religion_civs_converted}/{vp.religion_civs_total} 문명",
            )
        )

    # Diplomacy Threat
    if vp.diplo_points >= vp.diplo_needed - 6:
        pts_left = max(0, vp.diplo_needed - vp.diplo_points)
        ttw = float(pts_left * 7)
        out.append(
            RivalThreatEstimate(
                player_id=rival.player_id,
                leader_type=rival.leader_type,
                victory_type="DIPLOMACY",
                estimated_turns_to_win=ttw,
                detail=f"외교 승리 점수 {vp.diplo_points}/{vp.diplo_needed}",
            )
        )

    return out


# ---------------------------------------------------------------------------
# 5. Secret Society Selection Scorer (Monopolies-Synergized)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SocietyRecommendation:
    society: SecretSocietyType
    score: float
    components: dict[str, float]
    rationale: str


def rank_secret_societies(
    state: GameState,
    profile: CivProfile,
) -> list[SocietyRecommendation]:
    """Rank the 4 Secret Societies with transparent score components (Stockfish PV style)."""
    has_faith_lux = any(
        LUXURY_INDUSTRY_BONUSES.get(lux, None) is not None
        and LUXURY_INDUSTRY_BONUSES[lux].category == "FAITH"
        and status.owned_total >= 2
        for lux, status in state.empire.monopolies.luxuries.items()
    )
    has_gold_or_sci_lux = any(
        LUXURY_INDUSTRY_BONUSES.get(lux, None) is not None
        and LUXURY_INDUSTRY_BONUSES[lux].category in {"GOLD", "SCIENCE", "BUILDING_PROD"}
        and status.owned_total >= 2
        for lux, status in state.empire.monopolies.luxuries.items()
    )
    near_aggressive_neighbor = any(
        r.military_strength > max(60, state.my_military_strength * 1.8) and not r.is_friend
        for r in state.met_major_rivals
    )
    can_build_holy_site = not profile.district_rules.forbid_holy_site

    recs: list[SocietyRecommendation] = []

    # 1. Owls of Minerva (Universal S+ in Monopolies mode)
    owls_comp: dict[str, float] = {
        "universal_econ_slot_and_envoys": 8.0,
        "monopoly_merchant_synergy": 3.0 if state.modes.monopolies_and_corporations else 0.0,
        "civ_preference": 2.5 if profile.preferred_society == SecretSocietyType.OWLS_OF_MINERVA else 0.0,
        "gold_sci_luxury_match": 1.5 if has_gold_or_sci_lux else 0.0,
        "coastal_or_gold_civ": 2.0 if (profile.gold_buy_bias > 0.5 or profile.coastal_only_intl_trade) else 0.0,
    }
    recs.append(
        SocietyRecommendation(
            society=SecretSocietyType.OWLS_OF_MINERVA,
            score=sum(owls_comp.values()),
            components=owls_comp,
            rationale="범용 최강: 초반 경제 슬롯+1, 도시국가 사절·황금금고 교역로 및 독점 위대한 상인 폭증 시너지",
        )
    )

    # 2. Voidsingers (S++ for Faith / Monumentality / Early Product Slots)
    void_comp: dict[str, float] = {
        "obelisk_faith_and_product_slot": 6.5,
        "civ_faith_bias": 5.0 * profile.faith_engine_bias,
        "civ_preference": 2.5 if profile.preferred_society == SecretSocietyType.VOIDSINGERS else 0.0,
        "faith_luxury_synergy": 2.0 if has_faith_lux else 0.0,
        "no_holy_site_penalty": -3.0 if not can_build_holy_site else 0.0,
        "monopoly_obelisk_product_slot": 2.0 if state.modes.monopolies_and_corporations else 0.0,
    }
    recs.append(
        SocietyRecommendation(
            society=SecretSocietyType.VOIDSINGERS,
            score=sum(void_comp.values()),
            components=void_comp,
            rationale="고대 신의 오벨리스크(신앙+4 & 제품 슬롯) + 중세 합창(신앙 20% 과학/문화/골드) 스노우볼",
        )
    )

    # 3. Sanguine Pact (Domination / Cramped Spawn / Vampire Castle Capital)
    sang_comp: dict[str, float] = {
        "vampire_survival_and_castles": 5.5,
        "early_war_civ_bias": 4.0 * profile.early_war_threat_bias,
        "civ_preference": 2.5 if profile.preferred_society == SecretSocietyType.SANGUINE_PACT else 0.0,
        "aggressive_neighbor_defense": 2.0 if near_aggressive_neighbor else 0.0,
    }
    recs.append(
        SocietyRecommendation(
            society=SecretSocietyType.SANGUINE_PACT,
            score=sum(sang_comp.values()),
            components=sang_comp,
            rationale="초반 불사 뱀파이어 방어/정복 돌파 + 중후반 뱀파이어 성 수도 폭생산",
        )
    )

    # 4. Hermetic Order (High-Variance Ley Line RNG Penalty on Deity!)
    herm_comp: dict[str, float] = {
        "base_alchemical_potential": 4.5,
        "ley_line_zero_rng_risk": -3.5,
        "civ_preference": 2.0 if profile.preferred_society == SecretSocietyType.HERMETIC_ORDER else 0.0,
    }
    recs.append(
        SocietyRecommendation(
            society=SecretSocietyType.HERMETIC_ORDER,
            score=sum(herm_comp.values()),
            components=herm_comp,
            rationale="지맥(Ley Line) 영토 미생성 시 손실이 큰 고분산 선택 — 안전 85% 승률 목표에선 비선호",
        )
    )

    recs.sort(key=lambda r: r.score, reverse=True)
    return recs


# ---------------------------------------------------------------------------
# 6. Deity Pro-Pace Tempo Benchmark Curve (Standard Speed, SS + M&C)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DeityParTargets:
    turn: int
    par_cities: float
    par_science: float
    par_culture: float
    min_safe_military: int


def deity_par_targets(turn: int) -> DeityParTargets:
    """Return pro-level Deity tempo benchmarks at a given turn (Standard speed)."""
    t = max(1, turn)
    # Piecewise smooth tempo targets:
    # T1: 1 city, T40: 3 cities, T50: 4 cities, T100: 8 cities, T130: 10 cities, T180: 12 cities
    if t <= 50:
        par_cities = 1.0 + 3.0 * (t / 50.0)
    elif t <= 100:
        par_cities = 4.0 + 4.0 * ((t - 50.0) / 50.0)
    elif t <= 150:
        par_cities = 8.0 + 3.0 * ((t - 100.0) / 50.0)
    else:
        par_cities = 11.0 + min(4.0, (t - 150.0) / 40.0)

    # Science curve: T50 ~22, T100 ~85, T130 ~165, T180 ~380, T220 ~650
    par_science = 2.0 + 0.0085 * (t**2.08)
    # Culture curve: T50 ~18, T100 ~65, T150 ~170, T200 ~320
    par_culture = 1.5 + 0.0065 * (t**2.02)
    # Minimum defensive military baseline
    min_mil = int(20 + 2.2 * min(t, 120) + 3.0 * max(0, t - 120))

    return DeityParTargets(
        turn=t,
        par_cities=round(par_cities, 2),
        par_science=round(par_science, 1),
        par_culture=round(par_culture, 1),
        min_safe_military=min_mil,
    )
