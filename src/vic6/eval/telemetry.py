"""Structured JSONL Turn Telemetry Logger & Stockfish Blunder Detector.

Every turn played or analyzed writes a self-contained `TurnTelemetryRecord` containing:
- Compact numeric feature vector (directly usable for Phase 5 Local LightGBM/ONNX WinProb training)
- Full `TurnEvaluation` (win_probability, tempo_score, alerts, PV decisions)
- Executed actions, resolved blockers, and turn latency in milliseconds
"""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from vic6.domain.actions import ActionResult
from vic6.domain.state import GameState, TileState
from vic6.domain.trace import AlertSeverity, TurnEvaluation

DEFAULT_KEYFRAME_TURNS: frozenset[int] = frozenset({1, 15, 30, 45, 60, 90, 120, 150})


def serialize_game_state(state: GameState) -> dict[str, object]:
    """Serialize a full `GameState` to JSON-safe dict (handling `(x, y)` tuple keys cleanly)."""
    data = state.model_dump(mode="json", exclude={"tiles"})
    data["tiles_list"] = [t.model_dump(mode="json") for t in state.tiles.values()]
    return data


def deserialize_game_state(payload: dict[str, object]) -> GameState:
    """Reconstruct a full `GameState` from `serialize_game_state()` output."""
    body = dict(payload)
    raw_tiles = body.pop("tiles_list", None)
    tiles: dict[tuple[int, int], TileState] = {}
    if isinstance(raw_tiles, list):
        for item in raw_tiles:
            tile = TileState.model_validate(item)
            tiles[(tile.coord.x, tile.coord.y)] = tile
    elif isinstance(body.get("tiles"), dict):
        raw_map = body.pop("tiles")
        if isinstance(raw_map, dict):
            for item in raw_map.values():
                tile = TileState.model_validate(item)
                tiles[(tile.coord.x, tile.coord.y)] = tile
    body["tiles"] = tiles
    return GameState.model_validate(body)


class KeyframeRecord(BaseModel):
    """Full live `GameState` snapshot saved at key turns/blunders for offline replay benchmarking."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    timestamp_utc: str
    turn: int
    reason: str  # "CHECKPOINT" | "BLUNDER" | "MANUAL"
    win_probability: float
    civ_type: str
    leader_type: str
    state_payload: dict[str, object]

    def to_game_state(self) -> GameState:
        return deserialize_game_state(self.state_payload)


class TurnTelemetryRecord(BaseModel):
    """One turn's complete structured trace record persisted to `turn_trace.jsonl`."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    timestamp_utc: str
    turn: int
    civ_type: str
    leader_type: str
    secret_societies_on: bool
    monopolies_on: bool
    features: dict[str, float]
    win_probability: float
    tempo_score: float
    estimated_victory_turn: int | None
    primary_victory_plan: str
    phase: str
    critical_alerts: tuple[str, ...] = ()
    high_alerts: tuple[str, ...] = ()
    actions_ok: int = 0
    actions_failed: int = 0
    blockers_resolved: tuple[str, ...] = ()
    turn_duration_ms: float = 0.0


class BlunderEvent(BaseModel):
    """Detected win-probability drop turn (Stockfish / KataGo post-game autopsy)."""

    model_config = ConfigDict(frozen=True)

    turn: int
    prev_win_prob: float
    curr_win_prob: float
    win_prob_delta: float
    critical_alerts: tuple[str, ...] = Field(default_factory=tuple)
    summary: str


def extract_ml_features(state: GameState, evaluation: TurnEvaluation) -> dict[str, float]:
    """Extract fixed-schema numeric features for local WinProb Value Net & autopsy."""
    max_hostile_mil = max(
        (r.military_strength for r in state.met_major_rivals if not r.is_friend and not r.is_ally),
        default=0,
    )
    industries = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.has_industry)
    corps = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.has_corporation)
    monopolies = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.is_monopoly)
    crit_cnt = sum(1 for a in evaluation.alerts if a.severity == AlertSeverity.CRITICAL)
    high_cnt = sum(1 for a in evaluation.alerts if a.severity == AlertSeverity.HIGH)

    return {
        "turn": float(state.standard_turn),
        "my_cities": float(len(state.my_cities)),
        "my_units": float(len(state.my_units)),
        "visible_enemies": float(len(state.visible_enemy_units)),
        "science_pt": float(state.empire.science_per_turn),
        "culture_pt": float(state.empire.culture_per_turn),
        "faith_pt": float(state.empire.faith_per_turn),
        "gold": float(state.empire.treasury_gold),
        "gpt": float(state.empire.gold_per_turn),
        "my_military": float(state.my_military_strength),
        "max_hostile_military": float(max_hostile_mil),
        "trade_routes_used": float(state.empire.trade_routes_used),
        "trade_routes_cap": float(state.empire.trade_routes_cap),
        "secret_society_joined": 1.0 if state.empire.secret_societies.joined is not None else 0.0,
        "secret_society_level": float(state.empire.secret_societies.promotion_level),
        "industries": float(industries),
        "corporations": float(corps),
        "monopolies": float(monopolies),
        "monopoly_tourism_pct": float(state.empire.monopolies.total_monopoly_tourism_pct),
        "alerts_critical": float(crit_cnt),
        "alerts_high": float(high_cnt),
        "tempo_score": float(evaluation.tempo_score),
    }


class TurnTelemetryLogger:
    """Append-only JSONL turn trace + full GameState keyframe writer."""

    def __init__(
        self,
        log_path: Path,
        run_id: str,
        *,
        keyframe_turns: frozenset[int] = DEFAULT_KEYFRAME_TURNS,
        blunder_keyframe_drop: float = 0.08,
    ) -> None:
        self.log_path = log_path
        self.run_id = run_id
        self.keyframes_path = log_path.parent / "keyframes.jsonl"
        self.keyframe_turns = keyframe_turns
        self.blunder_keyframe_drop = blunder_keyframe_drop
        self._prev_win_prob: float | None = None
        self._recorded_keyframe_turns: set[int] = set()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record_turn(
        self,
        *,
        state: GameState,
        evaluation: TurnEvaluation,
        action_results: list[ActionResult],
        blockers_resolved: list[str],
        turn_duration_ms: float,
    ) -> TurnTelemetryRecord:
        rec = TurnTelemetryRecord(
            run_id=self.run_id,
            timestamp_utc=datetime.now(UTC).isoformat(),
            turn=state.turn,
            civ_type=state.empire.civ_type,
            leader_type=state.empire.leader_type,
            secret_societies_on=state.modes.secret_societies,
            monopolies_on=state.modes.monopolies_and_corporations,
            features=extract_ml_features(state, evaluation),
            win_probability=evaluation.win_probability,
            tempo_score=evaluation.tempo_score,
            estimated_victory_turn=evaluation.estimated_victory_turn,
            primary_victory_plan=evaluation.primary_victory_plan.value,
            phase=evaluation.phase.value,
            critical_alerts=tuple(
                a.code for a in evaluation.alerts if a.severity == AlertSeverity.CRITICAL
            ),
            high_alerts=tuple(
                a.code for a in evaluation.alerts if a.severity == AlertSeverity.HIGH
            ),
            actions_ok=sum(1 for r in action_results if r.ok),
            actions_failed=sum(1 for r in action_results if not r.ok),
            blockers_resolved=tuple(blockers_resolved),
            turn_duration_ms=round(turn_duration_ms, 2),
        )
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(rec.model_dump_json() + "\n")
        return rec

    def maybe_record_keyframe(
        self,
        *,
        state: GameState,
        evaluation: TurnEvaluation,
        force_reason: str | None = None,
    ) -> KeyframeRecord | None:
        """Persist a full `GameState` keyframe at checkpoint turns or blunder drops."""
        reason: str | None = force_reason
        if reason is None and state.turn not in self._recorded_keyframe_turns:
            if state.turn in self.keyframe_turns:
                reason = "CHECKPOINT"
            elif (
                self._prev_win_prob is not None
                and (evaluation.win_probability - self._prev_win_prob) <= -self.blunder_keyframe_drop
            ):
                reason = "BLUNDER"
        self._prev_win_prob = evaluation.win_probability
        if reason is None:
            return None

        self._recorded_keyframe_turns.add(state.turn)
        kf = KeyframeRecord(
            run_id=self.run_id,
            timestamp_utc=datetime.now(UTC).isoformat(),
            turn=state.turn,
            reason=reason,
            win_probability=evaluation.win_probability,
            civ_type=state.empire.civ_type,
            leader_type=state.empire.leader_type,
            state_payload=serialize_game_state(state),
        )
        with self.keyframes_path.open("a", encoding="utf-8") as fh:
            fh.write(kf.model_dump_json() + "\n")
        return kf

    def record_outcome(
        self,
        *,
        won: bool | None,
        victory_type: str,
        final_turn: int,
        civ_type: str,
        leader_type: str,
        ended_reason: str = "GAME_OVER",
    ) -> Path:
        """Persist final live match outcome (`match_outcome.json`) alongside `turn_trace.jsonl`."""
        outcome_path = self.log_path.parent / "match_outcome.json"
        payload = {
            "run_id": self.run_id,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "won": won,
            "victory_type": victory_type,
            "final_turn": final_turn,
            "civ_type": civ_type,
            "leader_type": leader_type,
            "ended_reason": ended_reason,
        }
        outcome_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return outcome_path


def load_telemetry_jsonl(path: Path) -> list[TurnTelemetryRecord]:
    """Read all `TurnTelemetryRecord` entries from a JSONL file."""
    records: list[TurnTelemetryRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        records.append(TurnTelemetryRecord.model_validate(json.loads(s)))
    return records


def load_keyframes_jsonl(path: Path) -> list[KeyframeRecord]:
    """Read all `KeyframeRecord` entries from a `keyframes.jsonl` file."""
    records: list[KeyframeRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        records.append(KeyframeRecord.model_validate(json.loads(s)))
    return records


def detect_blunder_turns(
    records: list[TurnTelemetryRecord],
    *,
    drop_threshold: float = 0.10,
) -> list[BlunderEvent]:
    """Identify turns where estimated Win Probability dropped by >= `drop_threshold`."""
    blunders: list[BlunderEvent] = []
    for prev, curr in itertools.pairwise(records):
        delta = curr.win_probability - prev.win_probability
        if delta <= -drop_threshold:
            blunders.append(
                BlunderEvent(
                    turn=curr.turn,
                    prev_win_prob=prev.win_probability,
                    curr_win_prob=curr.win_probability,
                    win_prob_delta=round(delta, 4),
                    critical_alerts=curr.critical_alerts,
                    summary=(
                        f"Turn {curr.turn}: 승률 {prev.win_probability * 100:.1f}% -> "
                        f"{curr.win_probability * 100:.1f}% ({delta * 100:+.1f}%p 급락)"
                    ),
                )
            )
    blunders.sort(key=lambda b: b.win_prob_delta)
    return blunders
