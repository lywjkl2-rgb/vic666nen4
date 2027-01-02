"""Phase 1 Playable End-to-End MVP Engine & Turn Runner.

Clean modular loop designed so Phase 2 (1UPT Tactical Beam-Search Solver) and
Phase 3 (CP-SAT District & Economic Optimizer) plug into `TurnPlanner` seamlessly
without changing the bridge, blocker resolution, telemetry, or evaluation pipeline.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from vic6.bridge.blocker_resolver import plan_blocker_resolutions
from vic6.bridge.live_bridge import BlockerProbeResult
from vic6.bridge.ports import TurnBridge
from vic6.domain.actions import (
    Action,
    ActionResult,
    CitySetProductionAction,
    EndTurnAction,
    JoinSecretSocietyAction,
    SendDelegationAction,
    UnitAttackAction,
    UnitFortifyAction,
    UnitFoundCityAction,
    UnitHealAction,
    UnitMoveAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import GameState, UnitState
from vic6.domain.trace import TurnEvaluation
from vic6.eval.evaluator import HeuristicPositionEvaluator, PositionEvaluator
from vic6.eval.telemetry import TurnTelemetryLogger
from vic6.rules.civ_profiles import CivProfile, resolve_civ_profile
from vic6.rules.formulas import rank_secret_societies


class BlockerCapableBridge(TurnBridge, Protocol):
    """TurnBridge supporting live `probe_blockers()` before EndTurn."""

    def probe_blockers(self) -> BlockerProbeResult: ...


class TurnPlanner(Protocol):
    """Modular decision planner producing ordered legal Actions for one turn."""

    def plan_turn(self, state: GameState, profile: CivProfile) -> list[Action]: ...


@dataclass(frozen=True, slots=True)
class TurnStepSummary:
    """Outcome summary of one complete turn step."""

    turn: int
    evaluation: TurnEvaluation
    action_results: tuple[ActionResult, ...]
    blockers_resolved: tuple[str, ...]
    ended_turn: bool
    duration_ms: float


class BaselineMvpPlanner:
    """Safe, strictly UI-legal Phase 1 baseline planner (proves zero-hang full completion)."""

    def plan_turn(self, state: GameState, profile: CivProfile) -> list[Action]:
        actions: list[Action] = []

        # 1. Early Survival Rule: send Turn-1 Delegation to met non-hostile neighbors.
        remaining_gold = state.empire.treasury_gold
        if state.standard_turn <= 80:
            for rival in state.met_major_rivals:
                if (
                    not rival.at_war
                    and not rival.is_friend
                    and not rival.delegation_sent
                    and remaining_gold >= 25.0
                ):
                    actions.append(SendDelegationAction(target_player_id=rival.player_id))
                    remaining_gold -= 25.0

        # 2. Secret Societies: immediately appoint #1 ranked discovered society if title ready.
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

        # 3. Unit orders: settle capital, protect civilians, engage weak adjacent foes, explore.
        for unit in state.my_units:
            if unit.moves_remaining <= 0:
                continue
            act = self._plan_unit_action(unit, state, profile)
            if act is not None:
                actions.append(act)

        return actions

    def _plan_unit_action(
        self,
        unit: UnitState,
        state: GameState,
        profile: CivProfile,
    ) -> Action | None:
        # Turn 1 Settler on land -> found capital immediately (Kupe sails to land instead)
        if unit.unit_type == "UNIT_SETTLER" and len(state.my_cities) == 0:
            tile = state.tile_at(unit.coord)
            if tile is not None and not tile.is_water and not profile.settle_modifiers.starts_in_ocean:
                return UnitFoundCityAction(unit_id=unit.unit_id)

        # Unescorted civilian near visible hostile -> step away to safest revealed land tile
        if unit.is_civilian:
            nearby_enemies = [
                e
                for e in state.visible_enemy_units
                if not e.is_civilian
                and hex_distance(unit.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 3
            ]
            if nearby_enemies:
                retreat = self._furthest_safe_neighbor(unit.coord, nearby_enemies, state)
                if retreat is not None:
                    return UnitMoveAction(unit_id=unit.unit_id, target=retreat)
            return None

        # Wounded combat unit -> heal
        if unit.hp <= 55:
            return UnitHealAction(unit_id=unit.unit_id)

        # Adjacent weaker enemy -> attack!
        for enemy in state.visible_enemy_units:
            dist = hex_distance(
                unit.coord, enemy.coord, map_width=state.map_width, wrap_x=state.wrap_x
            )
            if dist == 1 and unit.combat_strength >= enemy.combat_strength:
                return UnitAttackAction(unit_id=unit.unit_id, target=enemy.coord)

        # Explore toward nearest tile adjacent to fog frontier, else fortify
        explore_target = self._best_explore_neighbor(unit.coord, state)
        if explore_target is not None:
            return UnitMoveAction(unit_id=unit.unit_id, target=explore_target)

        return UnitFortifyAction(unit_id=unit.unit_id)

    def _furthest_safe_neighbor(
        self,
        origin: HexCoord,
        enemies: list[UnitState],
        state: GameState,
    ) -> HexCoord | None:
        best: HexCoord | None = None
        best_dist = -1
        for nb in origin.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            t = state.tile_at(nb)
            if t is None or t.is_water or t.is_mountain:
                continue
            min_e_dist = min(
                hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for e in enemies
            )
            if min_e_dist > best_dist:
                best_dist = min_e_dist
                best = nb
        return best

    def _best_explore_neighbor(self, origin: HexCoord, state: GameState) -> HexCoord | None:
        best: HexCoord | None = None
        best_score = -1
        occupied = {u.coord for u in state.my_units} | {u.coord for u in state.visible_enemy_units}
        for nb in origin.neighbors(
            map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
        ):
            if nb in occupied:
                continue
            t = state.tile_at(nb)
            if t is None or t.is_water or t.is_mountain:
                continue
            # Prefer stepping next to unrevealed tiles (frontier exploration)
            unrevealed_adj = sum(
                1
                for n2 in nb.neighbors(
                    map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
                )
                if state.tile_at(n2) is None
            )
            if unrevealed_adj > best_score:
                best_score = unrevealed_adj
                best = nb
        return best if best_score > 0 else None


class TurnRunner:
    """Executes one or many Civ 6 turns with evaluation, blocker resolution, and telemetry."""

    def __init__(
        self,
        bridge: BlockerCapableBridge,
        *,
        planner: TurnPlanner | None = None,
        evaluator: PositionEvaluator | None = None,
        telemetry: TurnTelemetryLogger | None = None,
        max_blocker_passes: int = 10,
        blocker_settle_s: float | None = None,
        dry_run: bool = False,
        turbo: bool = False,
    ) -> None:
        self.bridge = bridge
        self.planner: TurnPlanner = planner if planner is not None else BaselineMvpPlanner()
        self.evaluator: PositionEvaluator = (
            evaluator if evaluator is not None else HeuristicPositionEvaluator()
        )
        self.telemetry = telemetry
        self.max_blocker_passes = max_blocker_passes
        self.turbo = turbo
        self.blocker_settle_s = (
            blocker_settle_s if blocker_settle_s is not None else (0.03 if turbo else 0.2)
        )
        self.dry_run = dry_run
        self.last_game_over: object | None = None

    def _execute_actions(self, actions: list[Action]) -> list[ActionResult]:
        if not actions:
            return []
        if self.turbo and len(actions) > 1:
            batch_fn = getattr(self.bridge, "execute_batch", None)
            if callable(batch_fn):
                return list(batch_fn(actions))
        return [self.bridge.execute(a) for a in actions]

    def _check_game_over(self) -> object | None:
        fn = getattr(self.bridge, "check_game_over", None)
        if not callable(fn):
            return None
        try:
            status: object = fn()
        except Exception:
            return None
        if getattr(status, "is_over", False):
            self.last_game_over = status
            return status
        return None

    def _clear_async_holds(
        self,
        probe: BlockerProbeResult,
        state: GameState,
        profile: CivProfile,
    ) -> list[ActionResult]:
        """Clear locking cinematic popups, open AI diplomacy sessions, and World Congress mid-turn."""
        hold_blockers = tuple(
            b
            for b in probe.blockers
            if (
                b.source == "STATE_BLOCKER"
                and b.blocker_type.upper() in ("CINEMATIC_POPUP", "DIPLOMACY_SESSION")
            )
            or "WORLD_CONGRESS" in b.blocker_type.upper()
            or "GIVE_INFLUENCE_TOKEN" in b.blocker_type.upper()
            or b.blocker_type.upper().startswith("BLOCKING_")
        )
        if not hold_blockers:
            return []
        hold_probe = BlockerProbeResult(
            can_end_turn=False, blockers=hold_blockers, turn_ready=probe.turn_ready
        )
        return self._execute_actions(plan_blocker_resolutions(hold_probe, state, profile))

    def step_turn(self) -> TurnStepSummary:
        """Run one complete turn cycle: WaitReady -> Capture -> Evaluate -> Plan/Act -> Clear Blockers -> EndTurn."""
        t0 = time.perf_counter()
        results: list[ActionResult] = []
        blockers_resolved: list[str] = []
        ended_turn = False
        init_probe: BlockerProbeResult | None = None

        if not self.dry_run:
            ready_deadline = time.monotonic() + 5.0
            while time.monotonic() < ready_deadline:
                init_probe = self.bridge.probe_blockers()
                if init_probe.turn_ready:
                    break
                time.sleep(0.03 if self.turbo else 0.15)

        state = self.bridge.capture_state()
        profile = resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
        evaluation = self.evaluator.evaluate(state, profile)

        if not self.dry_run:
            # Reuse init_probe (saves a full FireTuner round-trip every turn!) to clear async holds.
            pre_probe = init_probe if init_probe is not None else self.bridge.probe_blockers()
            pre_holds = self._clear_async_holds(pre_probe, state, profile)
            if pre_holds:
                results.extend(pre_holds)
                blockers_resolved.extend(r.action_kind for r in pre_holds if r.ok)
                if self.blocker_settle_s > 0:
                    time.sleep(self.blocker_settle_s)
                state = self.bridge.capture_state()

            planned = self.planner.plan_turn(state, profile)
            if planned:
                results.extend(self._execute_actions(planned))
                has_city_found = any(isinstance(a, UnitFoundCityAction) for a in planned)
                if self.blocker_settle_s > 0:
                    time.sleep(min(0.10, self.blocker_settle_s))
                # In turbo mode, skip the expensive full-map re-read unless a city was just founded.
                cur_state = (
                    self.bridge.capture_state() if (not self.turbo or has_city_found) else state
                )
            else:
                cur_state = state

            # Clear any remaining end-turn blockers before sending ACTION_ENDTURN.
            from vic6.domain.actions import DismissPopupAction

            soft_unit_blockers = frozenset(
                {
                    "UNIT_NEEDS_ORDERS",
                    "ENDTURN_BLOCKING_UNITS",
                    "ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS",
                    "NOTIFICATION_COMMAND_UNITS",
                }
            )
            prev_sig: tuple[tuple[str, int], ...] = ()
            repeat_count = 0
            unit_sweep_done = False
            for pass_idx in range(self.max_blocker_passes):
                if pass_idx > 0:
                    if self.blocker_settle_s > 0:
                        time.sleep(self.blocker_settle_s)
                    if not self.turbo or pass_idx >= 2:
                        cur_state = self.bridge.capture_state()
                probe = self.bridge.probe_blockers()
                if not probe.turn_ready:
                    mid_holds = self._clear_async_holds(probe, cur_state, profile)
                    if mid_holds:
                        results.extend(mid_holds)
                        blockers_resolved.extend(r.action_kind for r in mid_holds if r.ok)
                    if self.blocker_settle_s > 0:
                        time.sleep(self.blocker_settle_s)
                    continue
                hard_blockers = [
                    b
                    for b in probe.blockers
                    if b.is_end_turn_blocking and b.blocker_type != "UNIT_NEEDS_ORDERS"
                ]
                mandatory_blockers = [
                    b
                    for b in hard_blockers
                    if b.blocker_type.upper() not in soft_unit_blockers
                ]
                only_soft_units = bool(hard_blockers) and not mandatory_blockers

                # If ONLY soft unit-order reminders remain after we already swept ready units,
                # Civ 6 legally accepts ACTION_ENDTURN (just like Shift+Enter for fractional moves!).
                if (probe.can_end_turn and not hard_blockers) or (
                    only_soft_units and unit_sweep_done
                ):
                    end_res = self.bridge.execute(EndTurnAction())
                    results.append(end_res)
                    ended_turn = end_res.ok
                    if ended_turn:
                        break
                    # EndTurnAction reported BLOCKED (e.g. UI.CanEndTurn()==false from stacked civilians
                    # or a unit that refused SKIP): immediately unstack & re-sweep instead of looping!
                    if only_soft_units:
                        unstack = self.bridge.execute(DismissPopupAction(popup_name="UNSTACK_UNITS"))
                        results.append(unstack)
                        if unstack.ok:
                            blockers_resolved.append("unstack_units")
                        resweep = self.bridge.execute(DismissPopupAction(popup_name="SKIP_ALL_UNITS"))
                        results.append(resweep)
                        if resweep.ok:
                            blockers_resolved.append("skip_all_units")
                    continue

                if only_soft_units and not unit_sweep_done:
                    unit_sweep_done = True
                    sweep = self.bridge.execute(DismissPopupAction(popup_name="SKIP_ALL_UNITS"))
                    results.append(sweep)
                    if sweep.ok:
                        blockers_resolved.append("skip_all_units")
                    continue

                cur_sig = tuple(sorted((b.blocker_type, b.entity_id) for b in hard_blockers))
                if cur_sig and cur_sig == prev_sig:
                    repeat_count += 1
                    if repeat_count >= 4:
                        break
                else:
                    prev_sig = cur_sig
                    repeat_count = 0

                resolutions = plan_blocker_resolutions(probe, cur_state, profile)
                if not resolutions:
                    break
                # If PRODUCTION is still stuck after Pass 1, rotate guaranteed-trainable items
                # (Builder -> Scout -> Warrior) instead of retrying the exact same rejected build!
                if repeat_count >= 1:
                    escalation_units = ("UNIT_BUILDER", "UNIT_SCOUT", "UNIT_WARRIOR")
                    esc_item = escalation_units[min(repeat_count - 1, len(escalation_units) - 1)]
                    resolutions = [
                        (
                            CitySetProductionAction(
                                city_id=a.city_id,
                                item_kind="UNIT",
                                item_type=esc_item,
                            )
                            if isinstance(a, CitySetProductionAction)
                            else a
                        )
                        for a in resolutions
                    ]
                res_outs = self._execute_actions(resolutions)
                results.extend(res_outs)
                for res_act, r in zip(resolutions, res_outs, strict=True):
                    if r.ok:
                        blockers_resolved.append(res_act.kind)

        duration_ms = (time.perf_counter() - t0) * 1000.0
        if self.telemetry is not None:
            self.telemetry.record_turn(
                state=state,
                evaluation=evaluation,
                action_results=results,
                blockers_resolved=blockers_resolved,
                turn_duration_ms=duration_ms,
            )
            self.telemetry.maybe_record_keyframe(state=state, evaluation=evaluation)

        return TurnStepSummary(
            turn=state.turn,
            evaluation=evaluation,
            action_results=tuple(results),
            blockers_resolved=tuple(blockers_resolved),
            ended_turn=ended_turn,
            duration_ms=round(duration_ms, 2),
        )

    def run_turns(
        self,
        *,
        max_turns: int = 10,
        turn_advance_timeout_s: float = 90.0,
        poll_interval_s: float | None = None,
        resign_below: float = 0.0,
        resign_after_turn: int = 45,
        resign_streak: int = 6,
        on_turn: Callable[[TurnStepSummary], None] | None = None,
        on_stall: Callable[[int, BlockerProbeResult], None] | None = None,
        on_game_over: Callable[[object], None] | None = None,
        on_resign: Callable[[TurnStepSummary], None] | None = None,
    ) -> list[TurnStepSummary]:
        """Run up to `max_turns` consecutive turns, auto-clearing AI diplomacy, popups, and World Congress."""
        eff_poll_s = poll_interval_s if poll_interval_s is not None else (0.05 if self.turbo else 0.25)
        summaries: list[TurnStepSummary] = []
        self.last_game_over = None
        self.last_resigned_reason: str | None = None
        low_winprob_streak = 0
        for idx in range(max_turns):
            go = self._check_game_over()
            if go is not None:
                if on_game_over is not None:
                    on_game_over(go)
                break

            summary = self.step_turn()
            summaries.append(summary)
            if on_turn is not None:
                on_turn(summary)
            if (
                resign_below > 0.0
                and summary.turn >= resign_after_turn
                and summary.evaluation.win_probability <= resign_below
            ):
                low_winprob_streak += 1
                if low_winprob_streak >= max(1, resign_streak):
                    self.last_resigned_reason = (
                        f"RESIGNED_HOPELESS(T{summary.turn}, "
                        f"P={summary.evaluation.win_probability * 100.0:.1f}% x{low_winprob_streak}T)"
                    )
                    if on_resign is not None:
                        on_resign(summary)
                    break
            else:
                low_winprob_streak = 0
            if self.dry_run or not summary.ended_turn or idx + 1 >= max_turns:
                break

            # Wait for Civ 6 to advance the turn counter after AI players finish moving.
            prev_turn = summary.turn
            deadline = time.monotonic() + turn_advance_timeout_s
            last_probe_check = time.monotonic()
            same_turn_ready_since: float | None = None
            not_ready_since: float | None = None
            recovery_attempts = 0
            leader_clean_attempts = 0
            advanced = False
            game_ended = False

            turn_fn = getattr(self.bridge, "get_current_turn", None)
            clean_leader_fn = getattr(self.bridge, "clear_stuck_leader_scene", None)
            while time.monotonic() < deadline:
                time.sleep(eff_poll_s)
                cur_turn = int(turn_fn()) if callable(turn_fn) else self.bridge.capture_state().turn
                if cur_turn > prev_turn:
                    # Wait briefly for the new turn's start-of-turn events (Era/Tech/Dedication) to settle.
                    settle_deadline = time.monotonic() + 3.0
                    while time.monotonic() < settle_deadline:
                        np = self.bridge.probe_blockers()
                        if np.turn_ready:
                            break
                        time.sleep(0.03 if self.turbo else 0.15)
                    if self.blocker_settle_s > 0:
                        time.sleep(min(0.10, self.blocker_settle_s))
                    advanced = True
                    break

                now = time.monotonic()
                if now - last_probe_check >= (0.8 if self.turbo else 1.5):
                    last_probe_check = now
                    go = self._check_game_over()
                    if go is not None:
                        if on_game_over is not None:
                            on_game_over(go)
                        game_ended = True
                        break
                    wait_probe = self.bridge.probe_blockers()
                    has_holds = any(
                        (
                            b.source == "STATE_BLOCKER"
                            and b.blocker_type.upper() in ("CINEMATIC_POPUP", "DIPLOMACY_SESSION")
                        )
                        or "WORLD_CONGRESS" in b.blocker_type.upper()
                        or "GIVE_INFLUENCE_TOKEN" in b.blocker_type.upper()
                        or b.blocker_type.upper().startswith("BLOCKING_")
                        for b in wait_probe.blockers
                    )
                    if has_holds:
                        next_state = self.bridge.capture_state()
                        profile = resolve_civ_profile(
                            next_state.empire.civ_type, next_state.empire.leader_type
                        )
                        # 1. Clear mid-AI-turn locking popups, diplomacy sessions, or World Congress!
                        if self._clear_async_holds(wait_probe, next_state, profile):
                            same_turn_ready_since = None
                            not_ready_since = None
                            continue
                    # 2. If engine returned control to prev_turn (e.g. popup closed or unit stopped short),
                    #    resolve newly surfaced blockers and re-issue EndTurnAction cleanly.
                    if wait_probe.turn_ready:
                        not_ready_since = None
                        if same_turn_ready_since is None:
                            same_turn_ready_since = now
                        elif (
                            now - same_turn_ready_since >= (1.2 if self.turbo else 2.0)
                            and recovery_attempts < 3
                        ):
                            from vic6.domain.actions import DismissPopupAction

                            recovery_attempts += 1
                            same_turn_ready_since = None
                            next_state = self.bridge.capture_state()
                            profile = resolve_civ_profile(
                                next_state.empire.civ_type, next_state.empire.leader_type
                            )
                            soft_units = frozenset(
                                {
                                    "UNIT_NEEDS_ORDERS",
                                    "ENDTURN_BLOCKING_UNITS",
                                    "ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS",
                                    "NOTIFICATION_COMMAND_UNITS",
                                }
                            )
                            self._execute_actions(
                                plan_blocker_resolutions(wait_probe, next_state, profile)
                            )
                            if self.blocker_settle_s > 0:
                                time.sleep(self.blocker_settle_s)
                            recheck = self.bridge.probe_blockers()
                            hard_rem = [
                                b
                                for b in recheck.blockers
                                if b.is_end_turn_blocking and b.blocker_type != "UNIT_NEEDS_ORDERS"
                            ]
                            mandatory_rem = [
                                b for b in hard_rem if b.blocker_type.upper() not in soft_units
                            ]
                            if hard_rem and not mandatory_rem:
                                self.bridge.execute(
                                    DismissPopupAction(popup_name="SKIP_ALL_UNITS")
                                )
                            if recheck.turn_ready and not mandatory_rem:
                                self.bridge.execute(EndTurnAction())
                    else:
                        same_turn_ready_since = None
                        if not_ready_since is None:
                            not_ready_since = now
                        elif (
                            callable(clean_leader_fn)
                            and leader_clean_attempts < 2
                            and (now - not_ready_since) >= 6.0
                        ):
                            # Unstick hidden 3D LeaderScene / disabled UIManager popup queue.
                            leader_clean_attempts += 1
                            not_ready_since = now
                            clean_leader_fn()

            if game_ended:
                break
            if not advanced:
                if on_stall is not None:
                    on_stall(prev_turn, self.bridge.probe_blockers())
                break

        return summaries
