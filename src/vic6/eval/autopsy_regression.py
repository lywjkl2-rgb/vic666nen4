"""Automated Post-Game Autopsy -> Regression Fixture Generator.

Turns every defeat or Win-Probability blunder turn (from real Windows 11 Civ 6
`turn_trace.jsonl` logs OR offline `bench-deity` campaigns) into a structured
regression fixture (`fixtures/regressions/*.json`) + pytest test skeleton so
the engine never repeats the same strategic failure twice.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from vic6.eval.telemetry import TurnTelemetryRecord, detect_blunder_turns, load_telemetry_jsonl


class RegressionFixture(BaseModel):
    """Structured failure/blunder case saved for permanent automated regression testing."""

    model_config = ConfigDict(frozen=True)

    fixture_id: str
    source_run_id: str
    civ_type: str
    leader_type: str
    blunder_turn: int
    prev_win_prob: float
    curr_win_prob: float
    win_prob_delta: float
    root_cause_category: str
    owning_subsystem: str
    critical_alerts: tuple[str, ...] = ()
    features_snapshot: dict[str, float] = Field(default_factory=dict)
    recommended_fix: str


def classify_failure_root_cause(
    *,
    turn: int,
    critical_alerts: tuple[str, ...],
    features: dict[str, float],
    explicit_loss_cause: str | None = None,
) -> tuple[str, str, str]:
    """Return `(category, owning_subsystem, recommended_fix)` for a blunder or defeat."""
    if explicit_loss_cause == "EARLY_RUSH" or "EARLY_RUSH_ALERT" in critical_alerts:
        return (
            "EARLY_RUSH_DEFENSE",
            "tactics.early_survival",
            "초반 군사력 열세 임계치 상향 및 투석병/전사 선제 구매 턴 앞당기기",
        )
    if "UNDEFENDED_CIVILIAN" in critical_alerts:
        return (
            "UNDEFENDED_CIVILIAN",
            "tactics.settle_planner",
            "민간인 이동 전 2타일 적 위협 반경 필터링 및 호위 유닛 동행 강제",
        )
    if explicit_loss_cause == "CRAMPED_STALL" or (turn >= 65 and features.get("my_cities", 10.0) <= 4.0):
        return (
            "CRAMPED_EXPANSION_STALL",
            "endgame.timing_war",
            "T60 이전 협소 입지 감지 시 공성추+검병/기사 타이밍 전쟁 전환 조건 완화",
        )
    if explicit_loss_cause == "RIVAL_SCIENCE" or "RIVAL_SCIENCE_THREAT" in critical_alerts:
        return (
            "RIVAL_SCIENCE_UPSET",
            "endgame.counterplay_and_spies",
            "선두 과학 AI 우주공항 조기 스파이(로켓 공학 방해) 파견 및 3우주공항 레이저 가속",
        )
    if explicit_loss_cause == "RIVAL_CULTURE_MONOPOLY" or "RIVAL_CULTURE_THREAT" in critical_alerts:
        return (
            "RIVAL_CULTURE_MONOPOLY_UPSET",
            "endgame.counterplay_and_spies",
            "독점 문화 AI 국경 개방 차단 임계치 강화 및 걸작 탈취 스파이/국내 관광객 방어",
        )
    if explicit_loss_cause == "RIVAL_RELIGION" or "RIVAL_RELIGION_THREAT" in critical_alerts:
        return (
            "RIVAL_RELIGION_UPSET",
            "endgame.counterplay_and_spies",
            "종교 패배 조기 경보 시 사도/이단심문관 즉시 신앙 구매 또는 이단 처단 전쟁",
        )
    return (
        "GENERAL_TEMPO_DROP",
        "economy.production_roi",
        "해당 턴 생산·구획·정책 델타 로그 점검 후 ROI 가중치 보정",
    )


def export_regression_fixtures_from_trace(
    trace_path: Path,
    output_dir: Path,
    *,
    drop_threshold: float = 0.10,
) -> list[Path]:
    """Analyze a recorded `turn_trace.jsonl` and write JSON regression fixtures for all blunders."""
    records = load_telemetry_jsonl(trace_path)
    return export_regression_fixtures_from_records(
        records, output_dir, drop_threshold=drop_threshold
    )


def export_regression_fixtures_from_records(
    records: list[TurnTelemetryRecord],
    output_dir: Path,
    *,
    drop_threshold: float = 0.10,
) -> list[Path]:
    """Extract blunder turns from telemetry records and save them as JSON fixtures."""
    if not records:
        return []
    blunders = detect_blunder_turns(records, drop_threshold=drop_threshold)
    if not blunders:
        return []

    by_turn = {r.turn: r for r in records}
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    for b in blunders:
        rec = by_turn.get(b.turn)
        if rec is None:
            continue
        cat, subsys, fix = classify_failure_root_cause(
            turn=rec.turn,
            critical_alerts=rec.critical_alerts,
            features=rec.features,
        )
        fid = f"{rec.run_id}_t{rec.turn:03d}_{cat.lower()}"
        fixture = RegressionFixture(
            fixture_id=fid,
            source_run_id=rec.run_id,
            civ_type=rec.civ_type,
            leader_type=rec.leader_type,
            blunder_turn=rec.turn,
            prev_win_prob=b.prev_win_prob,
            curr_win_prob=b.curr_win_prob,
            win_prob_delta=b.win_prob_delta,
            root_cause_category=cat,
            owning_subsystem=subsys,
            critical_alerts=rec.critical_alerts,
            features_snapshot=dict(rec.features),
            recommended_fix=fix,
        )
        out_file = output_dir / f"{fid}.json"
        out_file.write_text(fixture.model_dump_json(indent=2), encoding="utf-8")
        written.append(out_file)

    return written


def load_regression_fixture(path: Path) -> RegressionFixture:
    return RegressionFixture.model_validate(json.loads(path.read_text(encoding="utf-8")))
