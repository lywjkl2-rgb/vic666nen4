"""Position evaluation, local ML WinProb model, telemetry logging, and autopsy regression package."""

from vic6.eval.autopsy_regression import (
    RegressionFixture,
    classify_failure_root_cause,
    export_regression_fixtures_from_records,
    export_regression_fixtures_from_trace,
    load_regression_fixture,
)
from vic6.eval.evaluator import (
    HeuristicPositionEvaluator,
    PositionEvaluator,
    detect_game_phase,
    select_primary_victory_plan,
)
from vic6.eval.local_winprob import (
    DEFAULT_MODEL_PATH,
    WINPROB_FEATURE_NAMES,
    BoostedStump,
    LocalMLPositionEvaluator,
    LocalWinProbModel,
    ModelValidationMetrics,
    TrainingSample,
    evaluate_calibration,
    featurize_for_winprob,
    samples_from_telemetry_records,
    train_local_winprob_model,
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
    "DEFAULT_MODEL_PATH",
    "WINPROB_FEATURE_NAMES",
    "BlunderEvent",
    "BoostedStump",
    "HeuristicPositionEvaluator",
    "LocalMLPositionEvaluator",
    "LocalWinProbModel",
    "ModelValidationMetrics",
    "PositionEvaluator",
    "RegressionFixture",
    "TrainingSample",
    "TurnTelemetryLogger",
    "TurnTelemetryRecord",
    "classify_failure_root_cause",
    "detect_blunder_turns",
    "detect_game_phase",
    "evaluate_calibration",
    "export_regression_fixtures_from_records",
    "export_regression_fixtures_from_trace",
    "extract_ml_features",
    "featurize_for_winprob",
    "load_regression_fixture",
    "load_telemetry_jsonl",
    "samples_from_telemetry_records",
    "select_primary_victory_plan",
    "train_local_winprob_model",
]
