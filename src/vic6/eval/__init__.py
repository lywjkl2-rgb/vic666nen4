"""Position evaluation, telemetry logging, and blunder autopsy package."""

from vic6.eval.evaluator import (
    HeuristicPositionEvaluator,
    PositionEvaluator,
    detect_game_phase,
    select_primary_victory_plan,
)
from vic6.eval.telemetry import (
    BlunderEvent,
    TurnTelemetryLogger,
    TurnTelemetryRecord,
    detect_blunder_turns,
    extract_ml_features,
    load_telemetry_jsonl,
)

__all__ = [
    "BlunderEvent",
    "HeuristicPositionEvaluator",
    "PositionEvaluator",
    "TurnTelemetryLogger",
    "TurnTelemetryRecord",
    "detect_blunder_turns",
    "detect_game_phase",
    "extract_ml_features",
    "load_telemetry_jsonl",
    "select_primary_victory_plan",
]
