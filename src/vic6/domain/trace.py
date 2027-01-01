"""Stockfish / KataGo-style explainability and evaluation trace models.

Every decision made by vic6 produces a structured DecisionTrace with:
- The chosen action and top-K alternative lines (Principal Variations / PV).
- Numeric score breakdowns so humans can learn *why* a move is superior.
- Turn-level Win Probability P(Win) and Expected Victory Turn for replay graphs
  and blunder detection.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from vic6.domain.actions import Action
from vic6.domain.state import GamePhase, VictoryPath


class AlertSeverity(StrEnum):
    """Severity tier for Hard Invariant Guardrail alerts."""

    CRITICAL = "CRITICAL"  # Immediate survival or rival-victory emergency
    HIGH = "HIGH"          # Major tempo loss (40% discount, 60% eureka, idle trade route)
    MEDIUM = "MEDIUM"      # Efficiency / optimization opportunity


class GuardrailAlert(BaseModel):
    """Deterministic hard-invariant warning generated before EndTurn."""

    model_config = ConfigDict(frozen=True)

    code: str
    severity: AlertSeverity
    title: str
    detail: str
    recommended_fix: str
    turn: int
    entity_id: int | None = None
    metrics: dict[str, float] = Field(default_factory=dict)


class CandidateEval(BaseModel):
    """One evaluated candidate action (equivalent to a Stockfish PV line)."""

    model_config = ConfigDict(frozen=True)

    action: Action
    score: float
    components: dict[str, float] = Field(default_factory=dict)
    rationale: str


class DecisionTrace(BaseModel):
    """Explainable decision record comparing the chosen action against top alternatives."""

    model_config = ConfigDict(frozen=True)

    turn: int
    subsystem: str  # e.g., "TACTICS", "DISTRICT", "PRODUCTION", "SECRET_SOCIETY", "MONOPOLY"
    subject: str    # e.g., "City: Rome", "Unit #42 (Archer)"
    chosen: CandidateEval
    alternatives: tuple[CandidateEval, ...] = ()

    @property
    def margin_over_second(self) -> float:
        if not self.alternatives:
            return 0.0
        return self.chosen.score - self.alternatives[0].score


class TurnEvaluation(BaseModel):
    """Stockfish / KataGo-style turn evaluation bar and full coaching digest."""

    model_config = ConfigDict(frozen=True)

    turn: int
    civ_type: str
    leader_type: str
    phase: GamePhase
    primary_victory_plan: VictoryPath
    win_probability: float = Field(ge=0.0, le=1.0)
    estimated_victory_turn: int | None = None
    tempo_score: float  # Standardized score: 0.0 = Deity par, +1.0 = ahead, -1.0 = behind
    factor_breakdown: dict[str, float] = Field(default_factory=dict)
    alerts: tuple[GuardrailAlert, ...] = ()
    decisions: tuple[DecisionTrace, ...] = ()
    model_source: str = "heuristic_v0"

    def format_korean_summary(self) -> str:
        """Render a concise Stockfish-like Korean analysis report for human learning."""
        pct = self.win_probability * 100.0
        eta = f"T{self.estimated_victory_turn}" if self.estimated_victory_turn else "미정"
        lines = [
            f"=== [CivFish 평가 | Turn {self.turn}] {self.leader_type} ({self.civ_type}) ===",
            (
                f"승률 추정: {pct:5.1f}% | 템포 점수: {self.tempo_score:+.2f} "
                f"| 국면: {self.phase.value} | 주력 승리: {self.primary_victory_plan.value} "
                f"(예상 {eta})"
            ),
            f"평가 엔진: {self.model_source}",
        ]
        if self.factor_breakdown:
            parts = [f"{k}={v:+.2f}" for k, v in self.factor_breakdown.items()]
            lines.append("세부 지표: " + ", ".join(parts))
        if self.alerts:
            lines.append(f"\n[하드 가드레일 경보 ({len(self.alerts)}건)]")
            for a in self.alerts[:5]:
                lines.append(f"  - [{a.severity.value}] {a.title}: {a.detail} -> {a.recommended_fix}")
        if self.decisions:
            lines.append(f"\n[핵심 추천 수 / PV ({len(self.decisions)}건)]")
            for d in self.decisions[:6]:
                lines.append(
                    f"  * ({d.subsystem}) {d.subject}: {d.chosen.rationale} "
                    f"[점수 {d.chosen.score:+.2f}, 차선 격차 {d.margin_over_second:+.2f}]"
                )
                if d.alternatives:
                    alt = d.alternatives[0]
                    lines.append(f"      └ 차선: {alt.rationale} [점수 {alt.score:+.2f}]")
        return "\n".join(lines)
