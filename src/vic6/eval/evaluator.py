"""Stockfish / KataGo-style local position evaluator (Phase 0 baseline + Phase 5 ML hook).

Produces a transparent `TurnEvaluation` with:
- Win Probability P(Win) in [0, 1]
- Standardized Tempo Score relative to Deity Pro-Pace benchmarks
- Factor-by-factor breakdown so humans can learn exactly *why* they are ahead or behind
- Principal Variation (PV) `DecisionTrace` entries for key strategic choices
"""

from __future__ import annotations

import math
from typing import Protocol

from vic6.domain.actions import JoinSecretSocietyAction
from vic6.domain.state import GamePhase, GameState, VictoryPath
from vic6.domain.trace import CandidateEval, DecisionTrace, TurnEvaluation
from vic6.guardrails.invariants import run_hard_guardrails
from vic6.rules.civ_profiles import CivProfile, resolve_civ_profile
from vic6.rules.formulas import (
    deity_par_targets,
    estimate_rival_threats,
    rank_secret_societies,
)


class PositionEvaluator(Protocol):
    """Pluggable evaluation interface (Phase 0 Heuristic -> Phase 5 Local LightGBM/ONNX)."""

    def evaluate(self, state: GameState, profile: CivProfile | None = None) -> TurnEvaluation: ...


def detect_game_phase(state: GameState) -> GamePhase:
    t = state.standard_turn
    if t <= 50:
        return GamePhase.SURVIVAL
    if t <= 105:
        return GamePhase.EXPANSION
    if t <= 170:
        return GamePhase.SNOWBALL
    return GamePhase.FINISHER


def select_primary_victory_plan(state: GameState, profile: CivProfile) -> VictoryPath:
    """Dynamically pick the highest-reliability Deity victory path."""
    # Strong Monopoly Tourism leverage (>= +100%) makes Culture Victory a rapid finisher!
    if (
        state.modes.monopolies_and_corporations
        and state.empire.monopolies.total_monopoly_tourism_pct >= 100.0
        and profile.victory_priors.get(VictoryPath.CULTURE, 0.0) >= 0.15
    ):
        return VictoryPath.CULTURE

    # Cramped spawn detection (T65+ Standard eq. with <= 4 cities -> pivot to Timing Domination!)
    if state.standard_turn >= 65 and len(state.my_cities) <= 4:
        return VictoryPath.DOMINATION

    # Otherwise follow highest CivProfile prior (Science is default 0.50 backbone).
    return max(profile.victory_priors.items(), key=lambda kv: kv[1])[0]


class HeuristicPositionEvaluator:
    """100% local, deterministic Phase 0 Stockfish-style evaluator."""

    model_name: str = "civfish_heuristic_v0"

    def evaluate(
        self,
        state: GameState,
        profile: CivProfile | None = None,
    ) -> TurnEvaluation:
        prof = profile or resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
        phase = detect_game_phase(state)
        victory_plan = select_primary_victory_plan(state, prof)
        alerts = run_hard_guardrails(state, prof)
        par = deity_par_targets(state.standard_turn)

        # 1. Cities vs Deity Par
        city_delta = (len(state.my_cities) - par.par_cities) / max(1.0, par.par_cities)
        cities_score = max(-2.5, min(2.5, city_delta * 2.2))

        # 2. Science & Culture vs Deity Par (Babylon adjusts expected raw SPT by 0.5x!)
        eff_par_sci = par.par_science * prof.science_rate_multiplier
        sci_ratio = state.empire.science_per_turn / max(1.0, eff_par_sci)
        sci_score = max(-2.0, min(2.0, math.log(max(0.15, sci_ratio)) * 1.1))

        cul_ratio = state.empire.culture_per_turn / max(1.0, par.par_culture)
        cul_score = max(-1.5, min(1.5, math.log(max(0.15, cul_ratio)) * 0.85))

        # 3. Military Safety Margin
        my_mil = max(1, state.my_military_strength)
        max_hostile_mil = max(
            (r.military_strength for r in state.met_major_rivals if not r.is_friend and not r.is_ally),
            default=0,
        )
        if max_hostile_mil > 0 and state.standard_turn <= 80:
            mil_ratio = my_mil / max(1, max_hostile_mil)
            mil_score = max(-2.5, min(1.0, (mil_ratio - 0.55) * 2.0))
        else:
            mil_ratio = my_mil / max(1, par.min_safe_military)
            mil_score = max(-1.5, min(0.8, (mil_ratio - 0.75) * 1.0))

        # 4. Secret Societies & Monopolies Leverage Bonus
        ss_score = 0.0
        if state.modes.secret_societies and state.empire.secret_societies.joined is not None:
            ss_score = 0.35 + 0.15 * state.empire.secret_societies.promotion_level

        mc_score = 0.0
        if state.modes.monopolies_and_corporations:
            industries = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.has_industry)
            corps = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.has_corporation)
            monopolies = sum(1 for lx in state.empire.monopolies.luxuries.values() if lx.is_monopoly)
            mc_score = min(1.5, 0.25 * industries + 0.45 * corps + 0.35 * monopolies)

        # 5. Rival Victory Threat Penalty
        threats = estimate_rival_threats(state)
        threat_penalty = 0.0
        if threats and threats[0].estimated_turns_to_win <= 35.0:
            urgency = (35.0 - threats[0].estimated_turns_to_win) / 35.0
            threat_penalty = -3.0 * urgency

        factors = {
            "cities_vs_par": round(cities_score, 3),
            "science_vs_par": round(sci_score, 3),
            "culture_vs_par": round(cul_score, 3),
            "military_safety": round(mil_score, 3),
            "secret_society": round(ss_score, 3),
            "monopolies_corps": round(mc_score, 3),
            "rival_threat": round(threat_penalty, 3),
        }

        tempo_score = sum(factors.values())
        # Calibrate baseline: tempo_score == 0.0 (Deity pro par) -> ~75% win prob;
        # tempo_score == +0.7 -> ~85%; tempo_score == -1.5 -> ~40%.
        win_prob = 1.0 / (1.0 + math.exp(-(1.10 + 0.95 * tempo_score)))
        win_prob = max(0.01, min(0.99, round(win_prob, 4)))

        # Estimate victory turn from tempo_score around a Standard T225 baseline, scaled to current game speed.
        std_est = min(350.0, max(float(state.standard_turn + 15), 225.0 - tempo_score * 16.0))
        est_turn = max(state.turn + 8, round(std_est / state.speed_turn_scale))

        # Build example Stockfish PV DecisionTraces (e.g., Secret Society selection when ready).
        decisions: list[DecisionTrace] = []
        ss = state.empire.secret_societies
        if state.modes.secret_societies and ss.enabled and ss.joined is None and ss.discovered:
            ranked = rank_secret_societies(state, prof)
            cands = [
                CandidateEval(
                    action=JoinSecretSocietyAction(society=r.society),
                    score=round(r.score, 2),
                    components=r.components,
                    rationale=r.rationale,
                )
                for r in ranked
            ]
            decisions.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="SECRET_SOCIETY",
                    subject="비밀 결사 가입 선택 (불가역 결정)",
                    chosen=cands[0],
                    alternatives=tuple(cands[1:]),
                )
            )

        return TurnEvaluation(
            turn=state.turn,
            civ_type=prof.civ_type,
            leader_type=prof.leader_type,
            phase=phase,
            primary_victory_plan=victory_plan,
            win_probability=win_prob,
            estimated_victory_turn=est_turn,
            tempo_score=round(tempo_score, 3),
            factor_breakdown=factors,
            alerts=tuple(alerts),
            decisions=tuple(decisions),
            model_source=self.model_name,
        )
