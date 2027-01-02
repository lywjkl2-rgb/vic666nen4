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


def test_zero_copy_paste_runs_autopsy_export_and_train_from_runs(tmp_path: Path) -> None:
    """Verify `runs`, `autopsy`, `export-regression`, and `train-winprob --from-runs` work with zero path copy-paste."""
    import json

    from click.testing import CliRunner

    from vic6.cli import main as cli_main

    runs_dir = tmp_path / "runs"

    def _write_run(run_name: str, won: bool, wps: list[float]) -> None:
        rdir = runs_dir / run_name
        rdir.mkdir(parents=True)
        lines: list[str] = []
        for idx, wp in enumerate(wps, start=1):
            rec = TurnTelemetryRecord(
                run_id=run_name,
                timestamp_utc="2027-01-02T00:00:00+00:00",
                turn=idx,
                civ_type="CIVILIZATION_ROME",
                leader_type="LEADER_TRAJAN",
                secret_societies_on=True,
                monopolies_on=True,
                features={"turn": float(idx), "my_cities": 2.0, "science_pt": 15.0},
                win_probability=wp,
                tempo_score=0.5,
                estimated_victory_turn=230,
                primary_victory_plan="SCIENCE",
                phase="EXPANSION",
                critical_alerts=("EARLY_RUSH_THREAT",) if wp < 0.4 else (),
            )
            lines.append(rec.model_dump_json())
        (rdir / "turn_trace.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (rdir / "match_outcome.json").write_text(
            json.dumps(
                {
                    "run_id": run_name,
                    "won": won,
                    "victory_type": "VICTORY" if won else "DEFEAT",
                    "final_turn": len(wps),
                    "civ_type": "CIVILIZATION_ROME",
                    "leader_type": "LEADER_TRAJAN",
                }
            ),
            encoding="utf-8",
        )

    _write_run("run_20270102_010000_g1", won=False, wps=[0.60, 0.58, 0.32])  # blunder T3 (-26%p)
    _write_run("run_20270102_020000_g2", won=True, wps=[0.62, 0.68, 0.75])  # latest (#1), no blunder

    runner = CliRunner()

    # 1. `vic6 runs` lists latest (#1 = g2) and previous (#2 = g1)
    r_list = runner.invoke(cli_main, ["runs", "--runs-dir", str(runs_dir)])
    assert r_list.exit_code == 0, r_list.output
    assert "run_20270102_020000_g2" in r_list.output
    assert "run_20270102_010000_g1" in r_list.output

    # 2. `vic6 autopsy` (no args -> auto-picks latest g2) and `vic6 autopsy 2` (picks g1 with blunder!)
    r_auto1 = runner.invoke(cli_main, ["autopsy", "--runs-dir", str(runs_dir)])
    assert r_auto1.exit_code == 0 and "run_20270102_020000_g2" in r_auto1.output
    r_auto2 = runner.invoke(cli_main, ["autopsy", "2", "--runs-dir", str(runs_dir)])
    assert r_auto2.exit_code == 0 and "Turn 3" in r_auto2.output

    # 3. `vic6 export-regression --all` exports blunder from g1 without any path copy-paste!
    fix_out = tmp_path / "fixtures"
    r_exp = runner.invoke(
        cli_main,
        ["export-regression", "--all", "--runs-dir", str(runs_dir), "--out", str(fix_out)],
    )
    assert r_exp.exit_code == 0, r_exp.output
    assert list(fix_out.glob("*.json"))

    # 4. `vic6 train-winprob --from-runs` auto-ingests 1 won + 1 lost game without copy-pasting paths!
    model_out = tmp_path / "winprob.json"
    r_train = runner.invoke(
        cli_main,
        [
            "train-winprob",
            "--campaigns",
            "8",
            "--from-runs",
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(model_out),
        ],
    )
    assert r_train.exit_code == 0, r_train.output
    assert "승리 1판 · 패배 1판 반영" in r_train.output
    assert model_out.is_file()


def test_online_speed_normalization_and_offmap_spy_guard() -> None:
    """Verify GAMESPEED_ONLINE scales turn 2x in eval/ML and off-map spies (-9999,-9999) never crash parsing."""
    from vic6.bridge.parser import parse_snapshot_wire
    from vic6.domain.state import GamePhase
    from vic6.eval.evaluator import HeuristicPositionEvaluator, detect_game_phase
    from vic6.eval.telemetry import extract_ml_features

    wire = (
        "__VIC6_BEGIN__\n"
        "META|60|40|30|1|0|0|CIVILIZATION_ROME|LEADER_TRAJAN|1|1|GAMESPEED_ONLINE\n"
        "EMPIRE|100|10|20|5|40|30|0|1|2|0|0|TECH_WRITING|CIVIC_EARLY_EMPIRE|0\n"
        "TILE|5|5|VISIBLE|TERRAIN_GRASS||0|0|0|1|1||||0\n"
        "CITY|1|0|Rome|5|5|1|4|BUILDING_MONUMENT|10|60|2|2|100|20||\n"
        "UNIT|10|0|UNIT_WARRIOR|5|5|120|20|0|-0.5|2|0|0\n"
        "UNIT|11|0|UNIT_SPY|-9999|-9999|100|0|0|0|2|0|1\n"
        "__VIC6_END__\n"
    )
    state = parse_snapshot_wire(wire)
    assert state.game_speed == "GAMESPEED_ONLINE"
    assert state.turn == 60
    assert state.standard_turn == 120
    # Off-map Spy (-9999, -9999) safely skipped; Warrior hp clamped to 100 and moves clamped to 0.0!
    assert len(state.my_units) == 1
    assert state.my_units[0].hp == 100
    assert state.my_units[0].moves_remaining == 0.0
    # Online T60 == Standard T120 -> SNOWBALL phase (not EXPANSION) and ML turn feature == 120.0!
    assert detect_game_phase(state) == GamePhase.SNOWBALL
    ev = HeuristicPositionEvaluator().evaluate(state)
    feats = extract_ml_features(state, ev)
    assert feats["turn"] == 120.0
    assert ev.estimated_victory_turn is not None and ev.estimated_victory_turn < 200


def test_win32_loadscreen_begin_game_button_geometry_and_safe_noop() -> None:
    """Verify Civ 6 LoadScreen Begin Game button ratios match 1080p hitbox and safely no-op on Linux."""
    from vic6.bridge.win32_loadscreen import compute_begin_game_points, try_click_civ6_begin_game

    pts = compute_begin_game_points(1920, 1080)
    assert len(pts) == 3
    cx, cy = pts[0]
    # Exact center measured on user's Civ 6 screen: ~38.4% x, ~84.3% y (inside 284x82px ribbon)
    assert 720 <= cx <= 760
    assert 895 <= cy <= 925
    assert compute_begin_game_points(0, 0) == []

    # Safe cross-platform no-op on Linux CI/VM
    sent, detail = try_click_civ6_begin_game(attempt=0)
    assert sent is False and detail == "non_windows"


