"""Unified Phase 2 + Phase 3 + Phase 4 CivFishPlanner & Read-Only Stockfish Live Advisor.

Combines all engine layers into a single deterministic, explainable per-turn pipeline:
  1. Early Survival Diplomacy (Turn-1 Delegations)
  2. Optimal Secret Society Selection (Owls / Voidsingers / Sanguine)
  3. Exact Policy Card Delta Optimization (free policy swap turns)
  4. Early Survival Threat Assessment + Macro Victory Strategy FSM + Rival Counterplay & Spies
  5. Dynamic 60%/50%/0% Eureka & Inspiration Stop Tech/Civic Scheduler
  6. Loyalty Stabilization (Victor +8, Garrison, Monument) for newly captured cities
  7. Endgame Victory Finisher (Multi-Spaceport, Pingala, Royal Society Builder Rush, Lasers,
     Monopolies Culture Turbo, Opportunistic Diplomacy Statue of Liberty)
  8. Adaptive Timing-War Pivot (Siege unit production, War declaration, Pillage-Before-Capture,
     City Siege encirclement)
  9. 40%/25% District Discount Lock-In + Marginal ROI City Production Queue
 10. Automated AI Trade Arbitrage (respecting Culture-threat Open Borders blocks)
 11. 1UPT Joint-Order Beam-Search Tactical Combat Solver
 12. Builder Monopoly Industry / Magnus Chop / Improvement Router
 13. Settler Optimizer & Frontier/Goody-Hut Explorer
"""

from __future__ import annotations

from vic6.domain.actions import Action, JoinSecretSocietyAction, ProposeDealAction, UnitMoveAction
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import GameState, VictoryPath
from vic6.domain.trace import DecisionTrace, TurnEvaluation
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
from vic6.endgame.counterplay_and_spies import plan_rival_counterplay_and_spies
from vic6.endgame.timing_war import (
    assess_timing_war_pivot,
    plan_loyalty_stabilization,
    plan_siege_and_pillage_actions,
)
from vic6.endgame.victory_finisher import (
    EndgameFinisherResult,
    plan_culture_finisher,
    plan_diplomacy_finisher,
    plan_science_finisher,
    select_victory_strategy,
)
from vic6.eval.evaluator import PositionEvaluator
from vic6.eval.local_winprob import LocalMLPositionEvaluator
from vic6.rules.civ_profiles import CivProfile, resolve_civ_profile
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
    """Unified Phase 2+3+4 TurnPlanner powering `vic6 play` and read-only `vic6 advise`."""

    def __init__(self, combat_solver: BeamCombatSolver | None = None) -> None:
        self.combat_solver = combat_solver if combat_solver is not None else BeamCombatSolver()
        self.last_decision_traces: tuple[DecisionTrace, ...] = ()

    def plan_turn(self, state: GameState, profile: CivProfile) -> list[Action]:
        actions: list[Action] = []
        traces: list[DecisionTrace] = []
        assigned_city_ids: set[int] = set()
        handled_unit_ids: set[int] = set()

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

        # 4. Assess Early Survival, Era Pacing, Macro Victory Strategy & Rival Counterplay
        assessment = assess_early_survival(state)
        _era_status = evaluate_era_score_pacing(state)
        victory_plan = select_victory_strategy(state, profile)
        under_threat = assessment.stance != SurvivalStance.PEACEFUL_TEMPO

        # 5. Dynamic 60%/50%/0% Eureka & Inspiration Stop Tech/Civic Scheduler (only once >=1 city exists!)
        if state.my_cities:
            tech_choice = plan_tech_choice(state, profile, under_military_threat=under_threat)
            if tech_choice is not None:
                actions.append(tech_choice.action)
                traces.append(tech_choice.trace)

            civic_choice = plan_civic_choice(state, profile)
            if civic_choice is not None:
                actions.append(civic_choice.action)
                traces.append(civic_choice.trace)

        # 6. Rival Victory Counter-Interdiction & Espionage Spy Manager
        counterplay = plan_rival_counterplay_and_spies(
            state,
            profile,
            already_handled_units=frozenset(handled_unit_ids),
            assigned_city_ids=frozenset(assigned_city_ids),
        )
        actions.extend(counterplay.actions)
        traces.extend(counterplay.traces)
        assigned_city_ids.update(counterplay.handled_city_ids)
        handled_unit_ids.update(counterplay.handled_unit_ids)

        # 7. Post-Capture / Low-Loyalty City Stabilization (Victor +8, Garrison, Monument)
        loy_acts, loy_traces, loy_cities, loy_units = plan_loyalty_stabilization(
            state, already_handled_units=frozenset(handled_unit_ids)
        )
        actions.extend(loy_acts)
        traces.extend(loy_traces)
        assigned_city_ids.update(loy_cities)
        handled_unit_ids.update(loy_units)

        # 8. City Production & Endgame Finishers (Emergency Survival overrides; Defensive Alert enforces Walls/Archers floor!)
        if assessment.stance in (SurvivalStance.EMERGENCY_SURVIVAL, SurvivalStance.DEFENSIVE_ALERT):
            surv_acts, surv_traces = plan_survival_production_and_purchases(
                state, profile, assessment
            )
            actions.extend(surv_acts)
            traces.extend(surv_traces)
            for a in surv_acts:
                cid = getattr(a, "city_id", None)
                if isinstance(cid, int):
                    assigned_city_ids.add(cid)
        if assessment.stance != SurvivalStance.EMERGENCY_SURVIVAL:
            # 8A. Endgame Victory Finisher (Science Spaceports/Lasers/Royal Society, Culture Turbo, Diplo)
            finisher: EndgameFinisherResult | None = None
            if victory_plan.primary_path == VictoryPath.DIPLOMACY:
                finisher = plan_diplomacy_finisher(state)
            elif victory_plan.primary_path == VictoryPath.CULTURE:
                finisher = plan_culture_finisher(state)
            else:
                finisher = plan_science_finisher(
                    state, profile, already_handled_units=frozenset(handled_unit_ids)
                )

            if finisher is not None:
                actions.extend(finisher.actions)
                traces.extend(finisher.traces)
                assigned_city_ids.update(finisher.handled_city_ids)
                handled_unit_ids.update(finisher.handled_unit_ids)

            # 8B. Adaptive Timing-War Pivot (Siege units, War declaration, Pillage, Encirclement)
            war_assess = assess_timing_war_pivot(state, profile)
            war_acts, war_traces, war_units, war_cities = plan_siege_and_pillage_actions(
                state,
                war_assess,
                already_handled_units=frozenset(handled_unit_ids),
                assigned_city_ids=frozenset(assigned_city_ids),
            )
            actions.extend(war_acts)
            traces.extend(war_traces)
            handled_unit_ids.update(war_units)
            assigned_city_ids.update(war_cities)

            # 8C. 40%/25% Discounted District Lock-In in remaining lowest-prod eligible cities
            disc_acts, disc_traces = plan_district_discount_lock_ins(state, profile)
            for a, tr in zip(disc_acts, disc_traces, strict=False):
                cid = getattr(a, "city_id", None)
                if isinstance(cid, int) and cid in assigned_city_ids:
                    continue
                actions.append(a)
                traces.append(tr)
                if isinstance(cid, int):
                    assigned_city_ids.add(cid)

            # 8D. Marginal ROI Production Queue for all remaining idle cities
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

        # 8E. Active Gold Spending Engine (Unit Upgrades, Emergency Buy, Settler/Builder/Trader/Buildings/Key Tiles)
        from vic6.economy.production_roi import plan_gold_spending

        gold_acts, gold_traces, upgraded_units = plan_gold_spending(
            state,
            profile,
            already_handled_units=frozenset(handled_unit_ids),
            settlers_in_flight=sum(1 for u in state.my_units if u.unit_type == "UNIT_SETTLER")
            + sum(1 for c in state.my_cities if c.current_production == "UNIT_SETTLER"),
            traders_in_flight=sum(
                1 for c in state.my_cities if c.current_production == "UNIT_TRADER"
            ),
            under_threat=under_threat,
        )
        actions.extend(gold_acts)
        traces.extend(gold_traces)
        handled_unit_ids.update(upgraded_units)

        # 9. Automated Trade Arbitrage (filter out Open Borders to Culture threats flagged by counterplay)
        trade_acts, trade_traces = plan_trade_arbitrage(state)
        for ta in trade_acts:
            if (
                isinstance(ta, ProposeDealAction)
                and "OPEN_BORDERS" in ta.offer_items
                and ta.target_player_id in counterplay.block_open_borders_player_ids
            ):
                continue
            actions.append(ta)
        traces.extend(trade_traces)

        # 10. 1UPT Joint-Order Beam-Search Tactical Combat Solver
        tac_plan = self.combat_solver.solve_turn(state)
        actions.extend(tac_plan.actions)
        traces.extend(tac_plan.decision_traces)
        handled_unit_ids.update(tac_plan.handled_unit_ids)

        # 11. Builder Monopoly Industry / Magnus Chop / Improvement Router (skip Royal Society rush builders!)
        b_acts, b_traces = plan_builder_actions(
            state, profile, already_handled_units=frozenset(handled_unit_ids)
        )
        actions.extend(b_acts)
        traces.extend(b_traces)
        for a in b_acts:
            uid = getattr(a, "unit_id", None)
            if isinstance(uid, int):
                handled_unit_ids.add(uid)

        # 12. Settler Optimizer & Non-Engaged Frontier / Goody-Hut Explorer
        reserved: set[HexCoord] = {u.coord for u in state.my_units} | {
            e.coord for e in state.visible_enemy_units
        }
        reserved_civ_steps: set[HexCoord] = {
            a.target for a in b_acts if isinstance(a, UnitMoveAction)
        }
        reserved_settle_sites: set[HexCoord] = set()
        for unit in state.my_units:
            if unit.moves_remaining <= 0 or unit.unit_id in handled_unit_ids:
                continue
            if unit.unit_type == "UNIT_SPY":
                continue
            if unit.unit_type == "UNIT_SETTLER":
                s_act, s_trace = plan_settler_action(
                    unit,
                    state,
                    profile,
                    reserved_targets=reserved_settle_sites,
                    reserved_step_coords=reserved_civ_steps,
                )
                if s_act is not None:
                    actions.append(s_act)
                    if isinstance(s_act, UnitMoveAction):
                        reserved_civ_steps.add(s_act.target)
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


def evaluate_with_live_advisor(
    state: GameState,
    profile: CivProfile | None = None,
    *,
    evaluator: PositionEvaluator | None = None,
    planner: CivFishPlanner | None = None,
) -> TurnEvaluation:
    """Stockfish/KataGo read-only coaching evaluation combining calibrated WinProb + top PV lines."""
    prof = profile or resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
    ev = (evaluator or LocalMLPositionEvaluator()).evaluate(state, prof)
    pl = planner or CivFishPlanner()
    pl.plan_turn(state, prof)

    # Merge evaluator decisions (e.g., Secret Society) + planner top PV traces (deduped by subsystem+subject)
    seen: set[tuple[str, str]] = {(d.subsystem, d.subject) for d in ev.decisions}
    merged: list[DecisionTrace] = list(ev.decisions)
    for tr in pl.last_decision_traces:
        key = (tr.subsystem, tr.subject)
        if key not in seen:
            merged.append(tr)
            seen.add(key)

    return ev.model_copy(
        update={
            "decisions": tuple(merged),
            "model_source": f"{ev.model_source}+civfish_pv_v5",
        }
    )
