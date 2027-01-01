"""Phase 3 Mathematical Economy, District Cluster, Discount, Tech/Eureka, Policy & Trade Engine."""

from vic6.economy.discount_and_tech import (
    CIVIC_UNLOCKS_SPECIALTY_DISTRICT,
    RELIABLE_EUREKA_TECHS,
    RELIABLE_INSPIRATION_CIVICS,
    TECH_UNLOCKS_SPECIALTY_DISTRICT,
    TechCivicChoice,
    city_specialty_district_slots,
    count_city_specialty_districts,
    plan_civic_choice,
    plan_district_discount_lock_ins,
    plan_tech_choice,
)
from vic6.economy.district_solver import (
    DistrictClusterPlan,
    PlannedDistrict,
    compute_district_adjacency,
    is_legal_district_tile,
    plan_district_cluster,
)
from vic6.economy.policies_and_trade import (
    EraPacingMode,
    EraPacingStatus,
    evaluate_era_score_pacing,
    government_slot_counts,
    optimize_policy_cards,
    plan_trade_arbitrage,
    score_policy_card,
)
from vic6.economy.production_roi import (
    BuilderTask,
    discover_builder_tasks,
    plan_builder_actions,
    plan_city_production_roi,
)

__all__ = [
    "CIVIC_UNLOCKS_SPECIALTY_DISTRICT",
    "RELIABLE_EUREKA_TECHS",
    "RELIABLE_INSPIRATION_CIVICS",
    "TECH_UNLOCKS_SPECIALTY_DISTRICT",
    "BuilderTask",
    "DistrictClusterPlan",
    "EraPacingMode",
    "EraPacingStatus",
    "PlannedDistrict",
    "TechCivicChoice",
    "city_specialty_district_slots",
    "compute_district_adjacency",
    "count_city_specialty_districts",
    "discover_builder_tasks",
    "evaluate_era_score_pacing",
    "government_slot_counts",
    "is_legal_district_tile",
    "optimize_policy_cards",
    "plan_builder_actions",
    "plan_city_production_roi",
    "plan_civic_choice",
    "plan_district_cluster",
    "plan_district_discount_lock_ins",
    "plan_tech_choice",
    "plan_trade_arbitrage",
    "score_policy_card",
]
