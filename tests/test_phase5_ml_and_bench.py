"""Comprehensive Phase 5 tests: 40+ Random Civ/Leader Deity Benchmark Exit Gate,
100% Local WinProb GBDT Training/Save/Load/Calibration/Speed, LocalMLPositionEvaluator,
and Automated Autopsy -> Regression Fixture Exporter.
"""

from __future__ import annotations

from pathlib import Path

from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import CityState, EmpirePrivateState, GameState
from vic6.engine.civfish_planner import evaluate_with_live_advisor
from vic6.eval.autopsy_regression import (
    classify_failure_root_cause,
    export_regression_fixtures_from_records,
    load_regression_fixture,
)
from vic6.eval.local_winprob import (
    DEFAULT_MODEL_PATH,
    LocalMLPositionEvaluator,
    LocalWinProbModel,
    TrainingSample,
    samples_from_telemetry_records,
    train_local_winprob_model,
)
from vic6.eval.telemetry import TurnTelemetryRecord
from vic6.sim.deity_benchmark import (
    RANDOM_FULL_DLC_POOL,
    benchmark_deity_suite,
    run_deity_campaign,
)


def test_deity_60_seed_random_civ_exit_gate() -> None:
    """Verify >=80% Deity win rate on 60 unseen random Full-DLC Civ/Leader seeds."""
    assert len(RANDOM_FULL_DLC_POOL) >= 30
    rep = benchmark_deity_suite(num_seeds=60, base_seed=7000)

    assert rep.num_seeds == 60
    assert rep.unique_leaders_tested >= 20
    # Core project goal: 80-85%+ verified Deity win rate on 100% random Civ + Leader!
    assert rep.civfish_win_rate >= 0.80
    assert rep.civfish_avg_win_turn <= 235.0
    assert rep.win_rate_gain >= 0.65


def test_local_winprob_model_train_save_load_calibration_and_latency(tmp_path: Path) -> None:
    """Train LocalWinProbModel with strict seed split, check held-out Brier/Acc/ECE/<5ms, roundtrip JSON."""
    samples: list[TrainingSample] = []
    for i in range(80):
        seed_id = 20000 + i
        for opt in (True, False):
            camp = run_deity_campaign(seed=seed_id, optimized=opt)
            for s in camp.samples:
                samples.append(
                    TrainingSample(
                        seed=seed_id * 2 + (1 if opt else 0),
                        features=s.features,
                        label=1.0 if s.won else 0.0,
                    )
                )

    model = train_local_winprob_model(samples)
    assert model.metrics is not None
    assert model.metrics.val_accuracy >= 0.85
    assert model.metrics.val_brier_score <= 0.14
    assert model.metrics.val_ece <= 0.12
    assert model.metrics.avg_inference_ms < 5.0  # <5ms laptop CPU target!

    # JSON round-trip persistence
    model_file = tmp_path / "winprob_test.json"
    model.save_json(model_file)
    reloaded = LocalWinProbModel.load_json(model_file)
    assert reloaded.model_version == model.model_version

    # Monotonic sanity check: strong booming empire MUST score higher than crisis empire!
    strong_feats = {
        "turn": 100.0,
        "my_cities": 10.0,
        "science_pt": 180.0,
        "culture_pt": 140.0,
        "my_military": 500.0,
        "max_hostile_military": 300.0,
        "trade_routes_used": 4.0,
        "trade_routes_cap": 4.0,
        "secret_society_joined": 1.0,
        "secret_society_level": 3.0,
        "industries": 2.0,
        "corporations": 1.0,
        "alerts_critical": 0.0,
        "alerts_high": 0.0,
        "tempo_score": 2.2,
    }
    crisis_feats = {
        "turn": 45.0,
        "my_cities": 2.0,
        "science_pt": 6.0,
        "culture_pt": 4.0,
        "my_military": 45.0,
        "max_hostile_military": 260.0,
        "visible_enemies": 5.0,
        "secret_society_joined": 0.0,
        "alerts_critical": 2.0,
        "alerts_high": 3.0,
        "tempo_score": -2.6,
    }
    p_strong = reloaded.predict_proba_from_raw(strong_feats)
    p_crisis = reloaded.predict_proba_from_raw(crisis_feats)
    assert p_strong > p_crisis + 0.35


def test_checked_in_winprob_artifact_and_ml_evaluator_integration() -> None:
    """Verify models/civfish_winprob_v1.json loads cleanly into LocalMLPositionEvaluator & live advisor."""
    assert DEFAULT_MODEL_PATH.exists()
    ev_engine = LocalMLPositionEvaluator()
    assert ev_engine.model is not None

    state = GameState(
        turn=100,
        empire=EmpirePrivateState(
            civ_type="CIVILIZATION_KOREA",
            leader_type="LEADER_SEONDEOK",
            science_per_turn=145.0,
            culture_per_turn=95.0,
        ),
        my_cities=tuple(
            CityState(city_id=i, owner_id=0, name=f"C{i}", coord=HexCoord(x=i * 3 % 20, y=i // 4))
            for i in range(1, 10)
        ),
    )
    ev = evaluate_with_live_advisor(state, evaluator=ev_engine)
    assert "civfish_local_gbdt_v1" in ev.model_source
    assert 0.50 <= ev.win_probability <= 0.99


def test_autopsy_regression_exporter_and_live_telemetry_ingestion(tmp_path: Path) -> None:
    """Verify blunder turns export clean JSON regression fixtures and convert to ML TrainingSamples."""
    records = [
        TurnTelemetryRecord(
            run_id="run_test_01",
            timestamp_utc="2027-01-01T00:00:00Z",
            turn=30,
            civ_type="CIVILIZATION_ROME",
            leader_type="LEADER_TRAJAN",
            secret_societies_on=True,
            monopolies_on=True,
            features={"turn": 30.0, "my_cities": 3.0, "tempo_score": 0.4},
            win_probability=0.72,
            tempo_score=0.4,
            estimated_victory_turn=220,
            primary_victory_plan="SCIENCE",
            phase="SURVIVAL",
        ),
        TurnTelemetryRecord(
            run_id="run_test_01",
            timestamp_utc="2027-01-01T00:01:00Z",
            turn=31,
            civ_type="CIVILIZATION_ROME",
            leader_type="LEADER_TRAJAN",
            secret_societies_on=True,
            monopolies_on=True,
            features={"turn": 31.0, "my_cities": 3.0, "tempo_score": -1.4},
            win_probability=0.46,
            tempo_score=-1.4,
            estimated_victory_turn=255,
            primary_victory_plan="SCIENCE",
            phase="SURVIVAL",
            critical_alerts=("UNDEFENDED_CIVILIAN",),
        ),
    ]

    written = export_regression_fixtures_from_records(records, tmp_path, drop_threshold=0.10)
    assert len(written) == 1
    fx = load_regression_fixture(written[0])
    assert fx.blunder_turn == 31
    assert fx.root_cause_category == "UNDEFENDED_CIVILIAN"
    assert fx.owning_subsystem == "tactics.settle_planner"
    assert fx.win_prob_delta == -0.26

    # Root cause classifier coverage for Rival Monopoly Culture upset
    cat, subsys, _ = classify_failure_root_cause(
        turn=195, critical_alerts=(), features={}, explicit_loss_cause="RIVAL_CULTURE_MONOPOLY"
    )
    assert cat == "RIVAL_CULTURE_MONOPOLY_UPSET"
    assert subsys == "endgame.counterplay_and_spies"

    # Live telemetry -> ML TrainingSample conversion
    ml_samples = samples_from_telemetry_records(records, won=False, seed=42)
    assert len(ml_samples) == 2
    assert all(s.label == 0.0 and s.seed == 42 for s in ml_samples)
