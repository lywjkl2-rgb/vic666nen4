"""Phase 2 TacticalSurvivalPlanner integrating BeamCombatSolver, SettlePlanner, and Survival FSM."""

from __future__ import annotations

from vic6.domain.actions import Action, JoinSecretSocietyAction
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import GameState
from vic6.domain.trace import DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import rank_secret_societies
from vic6.tactics.beam_solver import BeamCombatSolver
from vic6.tactics.early_survival import (
    assess_early_survival,
    plan_early_diplomacy,
    plan_non_engaged_unit_movement,
    plan_survival_production_and_purchases,
)
from vic6.tactics.settle_planner import plan_settler_action


class TacticalSurvivalPlanner:
    """Phase 2 TurnPlanner combining Beam Combat + Capital Settle + Early Survival FSM."""

    def __init__(self, combat_solver: BeamCombatSolver | None = None) -> None:
        self.combat_solver = combat_solver if combat_solver is not None else BeamCombatSolver()
        self.last_decision_traces: tuple[DecisionTrace, ...] = ()

    def plan_turn(self, state: GameState, profile: CivProfile) -> list[Action]:
        actions: list[Action] = []
        traces: list[DecisionTrace] = []

        # 1. Early Survival Diplomacy (Turn-1 Delegation)
        actions.extend(plan_early_diplomacy(state))

        # 2. Optimal Secret Society Join (when discovered + unspent governor title)
        ss = state.empire.secret_societies
        if (
            state.modes.secret_societies
            and ss.enabled
            and ss.joined is None
            and ss.discovered
            and state.empire.governor_titles_unspent > 0
        ):
            ranked = rank_secret_societies(state, profile)
            if ranked[0].society in ss.discovered:
                actions.append(JoinSecretSocietyAction(society=ranked[0].society))

        # 3. Assess Survival Stance & schedule defensive production / emergency purchases
        assessment = assess_early_survival(state)
        prod_actions, prod_traces = plan_survival_production_and_purchases(state, profile, assessment)
        actions.extend(prod_actions)
        traces.extend(prod_traces)

        # 4. Run 1UPT Joint-Order Beam-Search Combat Solver for engaged units & city strikes
        tac_plan = self.combat_solver.solve_turn(state)
        actions.extend(tac_plan.actions)
        traces.extend(tac_plan.decision_traces)

        # 5. Route unengaged Settlers via Settle Optimizer & Scouts/Warriors via Survival Explorer
        reserved: set[HexCoord] = {u.coord for u in state.my_units} | {
            e.coord for e in state.visible_enemy_units
        }
        for unit in state.my_units:
            if unit.moves_remaining <= 0 or unit.unit_id in tac_plan.handled_unit_ids:
                continue
            if unit.unit_type == "UNIT_SETTLER":
                act, settle_trace = plan_settler_action(unit, state, profile)
                if act is not None:
                    actions.append(act)
                if settle_trace is not None:
                    traces.append(settle_trace)
                continue
            if not unit.is_civilian:
                actions.append(
                    plan_non_engaged_unit_movement(
                        unit, state, assessment, reserved_coords=reserved
                    )
                )

        self.last_decision_traces = tuple(traces)
        return actions
