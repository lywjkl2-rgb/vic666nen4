"""Position evaluation and benchmarking package."""

from vic6.eval.evaluator import (
    HeuristicPositionEvaluator,
    PositionEvaluator,
    detect_game_phase,
    select_primary_victory_plan,
)

__all__ = [
    "HeuristicPositionEvaluator",
    "PositionEvaluator",
    "detect_game_phase",
    "select_primary_victory_plan",
]
