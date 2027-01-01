"""Phase 2 Tactical Combat, Settle Optimization, and Early Survival package."""

from vic6.tactics.beam_solver import BeamCombatSolver, TacticalPlanResult
from vic6.tactics.combat_math import (
    CombatExchangePreview,
    count_adjacent_allies,
    has_ranged_line_of_sight,
    hex_in_enemy_zoc,
    ignores_zoc,
    is_across_river,
    is_city_besieged_by_units,
    is_ranged_unit,
    is_rough_terrain,
    preview_combat,
    projects_zoc,
    reachable_hexes,
    tile_defense_bonus,
    tile_movement_cost,
    unit_attack_range,
)
from vic6.tactics.early_survival import (
    SurvivalAssessment,
    SurvivalStance,
    assess_early_survival,
    plan_early_diplomacy,
    plan_non_engaged_unit_movement,
    plan_survival_production_and_purchases,
)
from vic6.tactics.settle_planner import (
    SettleSiteEvaluation,
    evaluate_settle_site,
    is_legal_settle_tile,
    plan_settler_action,
)

__all__ = [
    "BeamCombatSolver",
    "CombatExchangePreview",
    "SettleSiteEvaluation",
    "SurvivalAssessment",
    "SurvivalStance",
    "TacticalPlanResult",
    "assess_early_survival",
    "count_adjacent_allies",
    "evaluate_settle_site",
    "has_ranged_line_of_sight",
    "hex_in_enemy_zoc",
    "ignores_zoc",
    "is_across_river",
    "is_city_besieged_by_units",
    "is_legal_settle_tile",
    "is_ranged_unit",
    "is_rough_terrain",
    "plan_early_diplomacy",
    "plan_non_engaged_unit_movement",
    "plan_settler_action",
    "plan_survival_production_and_purchases",
    "preview_combat",
    "projects_zoc",
    "reachable_hexes",
    "tile_defense_bonus",
    "tile_movement_cost",
    "unit_attack_range",
]
