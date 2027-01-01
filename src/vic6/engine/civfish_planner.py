"""Unified Phase 2 + Phase 3 CivFishPlanner (Tactics + Survival + Mathematical Economy).

Combines all engine layers into a single deterministic, explainable per-turn pipeline:
  1. Early Survival Diplomacy (Turn-1 Delegations)
  2. Optimal Secret Society Selection (Owls / Voidsingers / Sanguine)
  3. Exact Policy Card Delta Optimization (free policy swap turns)
  4. 60%/50%/0% Eureka & Inspiration Stop Tech/Civic Scheduler
  5. 3-State Early Survival Threat Assessment (overrides economy during EMERGENCY_SURVIVAL)
  6. 40%/25% District Discount Lock-In (lowest-production cities first!)
  7. Marginal ROI Dynamic City Production Queue (Monopolies, Kilwa, Obelisk, Settlers)
  8. Automated AI Trade Arbitrage (surplus luxuries, safe Open Borders, early favor)
  9. 1UPT Joint-Order Beam-Search Tactical Combat Solver
 10. Builder Monopoly Industry / Magnus Chop / Improvement Router
 11. Turn 1-2 & Expansion Settle Optimizer + Frontier/Goody-Hut Explorer
"""

from __future__ import annotations

from vic6.domain.actions import Action, JoinSecretSocietyAction
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import GameState
from vic6.domain.trace import DecisionTrace
from vic6.economy.discount_and_tech import (
    plan_civic_choice,
    plan_district_discount_lock_ins,
    plan_tech_choice,
)
from vic6.economy.policies_and_trade import (
    evaluate_era_score_pacing,
    optimize_policy_cards,
    plan_trade_arbitrage,
)
from vic6.economy.production_roi import plan_builder_actions, plan_city_production_roi
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import rank_secret_societies
from vic6.tactics.beam_solver import BeamCombatSolver
from vic6.tactics.early_survival import (
    SurvivalStance,
    assess_early_survival,
    plan_early_diplomacy,
    plan_non_engaged_unit_movement,
    plan_survival_production_and_purchases,
)
from vic6.tactics.settle_planner import plan_settler_action


class CivFishPlanner:
    """Unified Phase 2+3 TurnPlanner powering `vic6 play` and `vic6 advise`."""

    def __init__(self, combat_solver: BeamCombatSolver | None = None) -> None:
        self.combat_solver = combat_solver if combat_solver is not None else BeamCombatSolver()
        self.last_decision_traces: tuple[DecisionTrace, ...] = ()

    def plan_turn(self, state: GameState, profile: CivProfile) -> list[Action]:
        actions: list[Action] = []
        traces: list[DecisionTrace] = []

        # 1. Early Survival Diplomacy
        actions.extend(plan_early_diplomacy(state))

        # 2. Optimal Secret Society Join (irreversible high-leverage decision)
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

        # 3. Exact Policy Card Delta Optimization (when free swap is active)
        pol_act, pol_trace = optimize_policy_cards(state, profile)
        if pol_act is not None:
            actions.append(pol_act)
        if pol_trace is not None:
            traces.append(pol_trace)

        # 4. Assess Early Survival Threat + Era Score Pacing
        assessment = assess_early_survival(state)
        _era_status = evaluate_era_score_pacing(state)
        under_threat = assessment.stance != SurvivalStance.PEACEFUL_TEMPO

        # 5. Dynamic 60%/50%/0% Eureka & Inspiration Stop Tech/Civic Scheduler
        tech_choice = plan_tech_choice(state, profile, under_military_threat=under_threat)
        if tech_choice is not None:
            actions.append(tech_choice.action)
            traces.append(tech_choice.trace)

        civic_choice = plan_civic_choice(state, profile)
        if civic_choice is not None:
            actions.append(civic_choice.action)
            traces.append(civic_choice.trace)

        # 6. City Production & Emergency Purchases
        assigned_city_ids: set[int] = set()
        if assessment.stance == SurvivalStance.EMERGENCY_SURVIVAL:
            surv_acts, surv_traces = plan_survival_production_and_purchases(
                state, profile, assessment
            )
            actions.extend(surv_acts)
            traces.extend(surv_traces)
            for a in surv_acts:
                cid = getattr(a, "city_id", None)
                if isinstance(cid, int):
                    assigned_city_ids.add(cid)
        else:
            # First lock in any active 40%/25% Discounted Districts in lowest-prod eligible cities!
            disc_acts, disc_traces = plan_district_discount_lock_ins(state, profile)
            actions.extend(disc_acts)
            traces.extend(disc_traces)
            for a in disc_acts:
                cid = getattr(a, "city_id", None)
                if isinstance(cid, int):
                    assigned_city_ids.add(cid)

            # Then assign all remaining idle cities using Marginal ROI Production Queue!
            settlers_in_flight = sum(
                1 for u in state.my_units if u.unit_type == "UNIT_SETTLER"
            ) + sum(1 for c in state.my_cities if c.current_production == "UNIT_SETTLER")
            traders_in_flight = sum(
                1 for c in state.my_cities if c.current_production == "UNIT_TRADER"
            )
            for city in state.my_cities:
                if city.city_id in assigned_city_ids or city.current_production:
                    continue
                roi_act, roi_trace = plan_city_production_roi(
                    city,
                    state,
                    profile,
                    settlers_in_flight=settlers_in_flight,
                    traders_in_flight=traders_in_flight,
                )
                if roi_act is not None:
                    actions.append(roi_act)
                    assigned_city_ids.add(city.city_id)
                    if roi_act.item_type == "UNIT_SETTLER":
                        settlers_in_flight += 1
                    elif roi_act.item_type == "UNIT_TRADER":
                        traders_in_flight += 1
                if roi_trace is not None:
                    traces.append(roi_trace)

        # 7. Automated Trade Arbitrage (surplus luxuries, safe Open Borders, early favor)
        trade_acts, trade_traces = plan_trade_arbitrage(state)
        actions.extend(trade_acts)
        traces.extend(trade_traces)

        # 8. 1UPT Joint-Order Beam-Search Tactical Combat Solver
        tac_plan = self.combat_solver.solve_turn(state)
        actions.extend(tac_plan.actions)
        traces.extend(tac_plan.decision_traces)

        # 9. Builder Monopoly Industry / Magnus Chop / Improvement Router
        b_acts, b_traces = plan_builder_actions(
            state, profile, already_handled_units=tac_plan.handled_unit_ids
        )
        actions.extend(b_acts)
        traces.extend(b_traces)
        handled_ids = set(tac_plan.handled_unit_ids)
        for a in b_acts:
            uid = getattr(a, "unit_id", None)
            if isinstance(uid, int):
                handled_ids.add(uid)

        # 10. Settler Optimizer & Non-Engaged Frontier / Goody-Hut Explorer
        reserved: set[HexCoord] = {u.coord for u in state.my_units} | {
            e.coord for e in state.visible_enemy_units
        }
        for unit in state.my_units:
            if unit.moves_remaining <= 0 or unit.unit_id in handled_ids:
                continue
            if unit.unit_type == "UNIT_SETTLER":
                s_act, s_trace = plan_settler_action(unit, state, profile)
                if s_act is not None:
                    actions.append(s_act)
                if s_trace is not None:
                    traces.append(s_trace)
                continue
            if not unit.is_civilian:
                actions.append(
                    plan_non_engaged_unit_movement(
                        unit, state, assessment, reserved_coords=reserved
                    )
                )

        self.last_decision_traces = tuple(traces)
        return actions
