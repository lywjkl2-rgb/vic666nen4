"""Tests for Windows 11 AppOptions.txt setup helper and Stockfish blunder detection."""

from __future__ import annotations

from pathlib import Path

from vic6.bridge.win11_setup import (
    candidate_appoptions_paths,
    enable_tuner_in_file,
    inspect_tuner_config,
    read_enable_tuner_value,
)
from vic6.eval.telemetry import TurnTelemetryRecord, detect_blunder_turns


def test_win11_appoptions_discovery_and_safe_backup_toggle(tmp_path: Path) -> None:
    local_app = tmp_path / "AppData" / "Local"
    civ_dir = local_app / "Firaxis Games" / "Sid Meier's Civilization VI"
    civ_dir.mkdir(parents=True)
    app_opts = civ_dir / "AppOptions.txt"
    app_opts.write_text(";Enable FireTuner.\nEnableTuner 0\nFullScreen 0\n", encoding="utf-8")

    env = {"LOCALAPPDATA": str(local_app), "USERPROFILE": str(tmp_path)}
    paths = candidate_appoptions_paths(env=env)
    assert paths[0] == app_opts

    status_before = inspect_tuner_config(env=env, check_port=False)
    assert status_before.exists
    assert status_before.enable_tuner == 0
    assert not status_before.is_enabled

    backup = enable_tuner_in_file(app_opts, backup=True)
    assert backup is not None and backup.is_file()
    assert "EnableTuner 0" in backup.read_text(encoding="utf-8")

    status_after = inspect_tuner_config(env=env, check_port=False)
    assert status_after.is_enabled
    assert status_after.enable_tuner == 1


def test_win11_commented_and_missing_enable_tuner(tmp_path: Path) -> None:
    f1 = tmp_path / "commented.txt"
    f1.write_text(";EnableTuner 0\n", encoding="utf-8")
    assert read_enable_tuner_value(f1.read_text(encoding="utf-8")) == 0
    enable_tuner_in_file(f1, backup=False)
    assert read_enable_tuner_value(f1.read_text(encoding="utf-8")) == 1

    f2 = tmp_path / "missing.txt"
    f2.write_text("FullScreen 0\n", encoding="utf-8")
    assert read_enable_tuner_value(f2.read_text(encoding="utf-8")) is None
    enable_tuner_in_file(f2, backup=False)
    assert read_enable_tuner_value(f2.read_text(encoding="utf-8")) == 1


def test_stockfish_blunder_detector_identifies_win_prob_drop() -> None:
    def mk(turn: int, wp: float, alerts: tuple[str, ...] = ()) -> TurnTelemetryRecord:
        return TurnTelemetryRecord(
            run_id="r1",
            timestamp_utc="2027-01-01T00:00:00+00:00",
            turn=turn,
            civ_type="CIVILIZATION_ROME",
            leader_type="LEADER_TRAJAN",
            secret_societies_on=True,
            monopolies_on=True,
            features={"turn": float(turn)},
            win_probability=wp,
            tempo_score=0.0,
            estimated_victory_turn=230,
            primary_victory_plan="SCIENCE",
            phase="EXPANSION",
            critical_alerts=alerts,
        )

    records = [
        mk(50, 0.78),
        mk(51, 0.76),
        mk(52, 0.54, alerts=("CIVILIAN_AT_RISK", "EARLY_RUSH_THREAT")),  # -22%p blunder!
        mk(53, 0.58),
    ]
    blunders = detect_blunder_turns(records, drop_threshold=0.10)
    assert len(blunders) == 1
    assert blunders[0].turn == 52
    assert blunders[0].win_prob_delta == -0.22
    assert "CIVILIAN_AT_RISK" in blunders[0].critical_alerts
