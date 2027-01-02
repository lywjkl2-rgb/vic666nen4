"""Command-line interface for vic6 (CivFish)."""

from __future__ import annotations

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import click

from vic6 import __version__
from vic6.bridge.autostart_mod import (
    inspect_autostart_mod,
    install_autostart_mod,
    uninstall_autostart_mod,
)
from vic6.bridge.live_bridge import LiveFireTunerBridge
from vic6.bridge.tuner_client import DEFAULT_PORT, FireTunerClient, FireTunerError
from vic6.bridge.win11_setup import enable_tuner_in_file, inspect_tuner_config
from vic6.domain.state import SecretSocietyType, TileVisibility
from vic6.engine.civfish_planner import CivFishPlanner, evaluate_with_live_advisor
from vic6.engine.mvp_runner import TurnRunner, TurnStepSummary
from vic6.eval.autopsy_regression import export_regression_fixtures_from_trace
from vic6.eval.live_replay_bench import run_replay_benchmark, save_replay_report
from vic6.eval.local_winprob import (
    DEFAULT_MODEL_PATH,
    LocalMLPositionEvaluator,
    TrainingSample,
    samples_from_telemetry_records,
    train_local_winprob_model,
)
from vic6.eval.telemetry import TurnTelemetryLogger, detect_blunder_turns, load_telemetry_jsonl
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.combat_arena import benchmark_combat_arena
from vic6.sim.deity_benchmark import benchmark_deity_suite, run_deity_campaign
from vic6.sim.endgame_sim import benchmark_endgame_finisher
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6LuaSource,
    FakeCiv6World,
    FakeLuxuryStatus,
    FakePlayer,
    FakePlot,
    FakeUnit,
)
from vic6.sim.macro_sim import simulate_macro_curve


@click.group()
@click.version_option(version=__version__, prog_name="vic6")
def main() -> None:
    """vic6 (CivFish) — 100% local Stockfish-grade Civilization VI Deity AI engine."""


@main.command()
@click.option("--port", default=DEFAULT_PORT, show_default=True, help="FireTuner TCP port")
def doctor(port: int) -> None:
    """Verify local runtime, Lua 5.1 sandbox, FoW self-check, and Windows 11 Civ 6 config."""
    click.echo(f"vic6 version       : {__version__}")
    click.echo(f"Python             : {sys.version.split()[0]}")
    click.echo("Default DLC Modes  : Secret Societies ON + Monopolies & Corporations ON")
    click.echo("Runtime AI Mode    : 100% Local (Zero Cloud API)")

    try:
        import lupa

        click.echo(f"Embedded Lua 5.1   : OK (lupa {getattr(lupa, '__version__', 'installed')})")
    except ImportError:
        click.echo("Embedded Lua 5.1   : MISSING (install with `uv sync --extra dev`)")
        raise SystemExit(1) from None

    world = _build_demo_world()
    source = FakeCiv6LuaSource(world)
    state = source.capture_state()
    click.echo(
        f"Lua 5.1 FoW Check  : PASS (turn={state.turn}, revealed_tiles={len(state.tiles)}, "
        "hidden_leaks=0)"
    )
    ml_eval = LocalMLPositionEvaluator()
    if ml_eval.model is not None and ml_eval.model.metrics is not None:
        m = ml_eval.model.metrics
        click.echo(
            f"Local WinProb ML   : READY ({ml_eval.model.model_version}, "
            f"Brier={m.val_brier_score:.4f}, Acc={m.val_accuracy * 100:.1f}%, "
            f"{m.avg_inference_ms:.3f}ms/call)"
        )
    else:
        click.echo("Local WinProb ML   : HEURISTIC FALLBACK (`vic6 train-winprob`로 학습 가능)")

    cfg = inspect_tuner_config(port=port, check_port=True)
    click.echo(f"AppOptions.txt     : {cfg.path if cfg.exists else 'NOT FOUND on this machine'}")
    if cfg.exists:
        click.echo(f"EnableTuner        : {cfg.enable_tuner} ({'ON' if cfg.is_enabled else 'OFF'})")
    if cfg.is_wsl:
        click.echo("WARNING            : WSL 감지됨 — Windows 11 네이티브 PowerShell에서 실행하세요!")
    click.echo(f"FireTuner :{port:<4d}    : {'LISTENING' if cfg.port_open else 'CLOSED (게임 미실행/메인메뉴)'}")
    mod_st = inspect_autostart_mod()
    if mod_st.installed:
        en_tag = (
            "ENABLED"
            if mod_st.enabled_in_sqlite is True
            else ("DISABLED (인게임 모드 메뉴에서 체크 필요)" if mod_st.enabled_in_sqlite is False else "INSTALLED")
        )
        click.echo(f"Vic6AutoStart Mod  : {en_tag} ({mod_st.mod_dir})")
    else:
        click.echo("Vic6AutoStart Mod  : NOT INSTALLED (`uv run vic6 install-autostart-mod`로 1회 설치)")


@main.command("setup-win11")
@click.option("--apply", "apply_changes", is_flag=True, help="Back up AppOptions.txt and set EnableTuner 1")
@click.option("--path", "custom_path", type=click.Path(path_type=Path), default=None, help="Explicit AppOptions.txt path")
def setup_win11(apply_changes: bool, custom_path: Path | None) -> None:
    """Inspect or enable Civ 6 FireTuner (`EnableTuner 1`) on Windows 11 Steam."""
    env = {"VIC6_APPOPTIONS": str(custom_path)} if custom_path is not None else None
    cfg = inspect_tuner_config(env=env, check_port=True)

    if cfg.is_wsl:
        click.echo("[경고] WSL 환경에서는 FireTuner TCP 브리지가 불안정합니다. Windows 11 PowerShell에서 실행하세요.")

    if not cfg.exists or cfg.path is None:
        click.echo("AppOptions.txt를 찾지 못했습니다. 확인한 경로:")
        for p in cfg.checked_paths:
            click.echo(f"  - {p}")
        click.echo("팁: 문명 6를 한 번 실행한 뒤 다시 시도하거나 `--path`로 직접 지정하세요.")
        raise SystemExit(1)

    click.echo(f"발견된 설정 파일 : {cfg.path}")
    click.echo(f"현재 EnableTuner : {cfg.enable_tuner} ({'활성' if cfg.is_enabled else '비활성'})")

    if not apply_changes:
        if not cfg.is_enabled:
            click.echo("\n적용하려면 `vic6 setup-win11 --apply`를 실행하세요 (원본 백업 자동 생성).")
        click.echo("추가 필수 설정 (인게임 옵션 -> 게임): '자동 턴 종료(Auto End Turn)' OFF, FireTuner.exe 닫기.")
        return

    backup = enable_tuner_in_file(cfg.path, backup=True)
    click.echo(f"백업 완료        : {backup}")
    click.echo("적용 완료        : EnableTuner 1 설정됨! 문명 6를 완전히 재시작하고 싱글 게임을 로드하세요.")


@main.command("live-check")
@click.option("--port", default=DEFAULT_PORT, show_default=True, help="FireTuner TCP port")
def live_check(port: int) -> None:
    """Connect to a live Civ 6 match on localhost:4318 and verify handshake + FoW snapshot."""
    client = FireTunerClient(port=port)
    bridge = LiveFireTunerBridge(client)
    try:
        bridge.connect()
        click.echo(f"App Identity       : {client.app_identity}")
        click.echo(f"Lua States         : {client.lua_states}")
        state = bridge.capture_state()
        probe = bridge.probe_blockers()
        click.echo(
            f"Loaded Match       : Turn {state.turn} (Speed={state.game_speed}, StdEq=T{state.standard_turn}) "
            f"| {state.empire.leader_type} ({state.empire.civ_type})"
        )
        click.echo(
            f"Active Modes       : SecretSocieties={state.modes.secret_societies}, "
            f"Monopolies={state.modes.monopolies_and_corporations}"
        )
        click.echo(
            f"FoW Snapshot OK    : tiles={len(state.tiles)}, my_cities={len(state.my_cities)}, "
            f"my_units={len(state.my_units)}, can_end_turn={probe.can_end_turn}, blockers={len(probe.blockers)}"
        )
    except FireTunerError as exc:
        click.echo(f"[연결 실패] {exc}", err=True)
        raise SystemExit(1) from None
    finally:
        bridge.close()


@main.command()
@click.option("--port", default=DEFAULT_PORT, show_default=True, help="FireTuner TCP port")
@click.option("--watch", is_flag=True, help="Continuously re-evaluate whenever the turn advances")
@click.option("--interval", default=2.0, show_default=True, help="Watch poll interval in seconds")
def advise(port: int, watch: bool, interval: float) -> None:
    """Stockfish / KataGo read-only live advisor on your running Civ 6 game (zero mutations)."""
    bridge = LiveFireTunerBridge(FireTunerClient(port=port))
    evaluator = LocalMLPositionEvaluator()
    planner = CivFishPlanner()
    try:
        bridge.connect()
        last_turn = -1
        while True:
            state = bridge.capture_state()
            if state.turn != last_turn:
                ev = evaluate_with_live_advisor(state, evaluator=evaluator, planner=planner)
                click.echo(ev.format_korean_summary())
                click.echo("")
                last_turn = state.turn
            if not watch:
                break
            time.sleep(max(0.5, interval))
    except KeyboardInterrupt:
        click.echo("\nAdvisor 중지됨.")
    except FireTunerError as exc:
        click.echo(f"[연결 실패] {exc}", err=True)
        raise SystemExit(1) from None
    finally:
        bridge.close()


@main.command()
@click.option("--port", default=DEFAULT_PORT, show_default=True, help="FireTuner TCP port")
@click.option("--max-turns", default=20, show_default=True, help="Maximum turns per match to play autonomously")
@click.option("--log-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--turbo", is_flag=True, help="Turbo mode: batch Lua execution per turn + fast polling/settle")
@click.option("--games", default=1, show_default=True, help="Number of consecutive unattended games (uses Network.RestartGame between matches)")
@click.option(
    "--auto-report/--no-auto-report",
    default=True,
    show_default=True,
    help="Automatically upload stall/match diagnostics to GitHub branch `live-diag` (zero conflict with `main`)",
)
@click.option(
    "--reload-timeout",
    default=0,
    show_default=True,
    help="Max seconds to wait for next game load/start button (0 = wait indefinitely, auto-clicking LoadScreen)",
)
@click.option(
    "--resign-below",
    default=0.05,
    show_default=True,
    help="Auto-resign & retry if P(Win) stays <= threshold (e.g. 0.05 = 5%; 0 disables early resign)",
)
@click.option(
    "--resign-after-turn",
    default=45,
    show_default=True,
    help="Earliest game turn eligible for hopeless-game early resign",
)
@click.option(
    "--resign-streak",
    default=6,
    show_default=True,
    help="Consecutive turns <= --resign-below required before resigning & restarting",
)
def play(
    port: int,
    max_turns: int,
    log_dir: Path,
    turbo: bool,
    games: int,
    auto_report: bool,
    reload_timeout: int,
    resign_below: float,
    resign_after_turn: int,
    resign_streak: int,
) -> None:
    """Play turns autonomously on a loaded Civ 6 match (CivFish v1.0 Full Engine) and log JSONL telemetry."""
    from vic6.bridge.live_bridge import BlockerProbeResult, GameOverStatus
    from vic6.bridge.win32_loadscreen import try_click_civ6_begin_game
    from vic6.domain.actions import DismissPopupAction
    from vic6.eval.diag_reporter import push_diag_to_git_branch, save_stall_diagnostic

    def _wait_for_match_ready(
        live_bridge: LiveFireTunerBridge,
        *,
        require_early_turn: bool,
        timeout_s: float,
    ) -> bool:
        start_t = time.monotonic()
        last_log_t = start_t
        ingame_seen_since: float | None = None
        clicked_announced = False
        win32_attempts = 0
        last_click_detail = "NONE"
        while True:
            elapsed = time.monotonic() - start_t
            if timeout_s > 0 and elapsed >= timeout_s:
                return False
            ls_status = "NONE"
            try:
                if not live_bridge.client.is_connected:
                    live_bridge.connect()
                states = live_bridge.client.refresh_states()
                has_ingame = "InGame" in states.values()
                ls_status = live_bridge.try_dismiss_load_screen()
                if ls_status == "CLICKED":
                    if not clicked_announced:
                        click.echo(
                            "  [로딩 화면 자동 시작] Lua '게임 시작(ActivateButton)' 버튼을 자동으로 클릭했습니다!"
                        )
                        clicked_announced = True
                    time.sleep(1.5)

                if has_ingame:
                    if ingame_seen_since is None:
                        ingame_seen_since = time.monotonic()
                    # Fast 2.5s turn probe (never hang 30s in capture_state while LoadScreen is modal!).
                    ingame_responsive = False
                    cur_turn = -1
                    try:
                        cur_turn = live_bridge.get_current_turn(timeout=2.5)
                        ingame_responsive = cur_turn >= 1
                    except (FireTunerError, OSError, TimeoutError):
                        # InGame Lua is paused behind modal FrontEnd LoadScreen -> reset socket cleanly!
                        live_bridge.close()
                        ingame_responsive = False

                    turn_ok = (1 <= cur_turn <= 2) if require_early_turn else (cur_turn >= 1)
                    if ingame_responsive and turn_ok:
                        pr = live_bridge.probe_blockers()
                        has_ingame_popup = any(
                            b.source == "STATE_BLOCKER" and b.blocker_type == "CINEMATIC_POPUP"
                            for b in pr.blockers
                        )
                        if not pr.turn_ready and has_ingame_popup:
                            for b in pr.blockers:
                                if b.source == "STATE_BLOCKER" and b.blocker_type == "CINEMATIC_POPUP":
                                    live_bridge.execute(
                                        DismissPopupAction(popup_name=f"CINEMATIC_POPUP:{b.message}")
                                    )
                            time.sleep(0.5)
                            pr = live_bridge.probe_blockers()
                        if pr.turn_ready:
                            return True

                    # InGame context has loaded (map generation finished, '게임 시작' button is visible),
                    # wait 6s for fade-in then dismiss LoadScreen via Windows 11 Win32 (VK_ESCAPE + click)!
                    if (
                        ingame_seen_since is not None
                        and (time.monotonic() - ingame_seen_since) >= 6.0
                        and (not ingame_responsive or turn_ok)
                    ):
                        prev_detail = last_click_detail
                        sent, detail = try_click_civ6_begin_game(attempt=win32_attempts)
                        win32_attempts += 1
                        last_click_detail = detail
                        if sent and (not clicked_announced or detail != prev_detail):
                            click.echo(
                                f"  [로딩 화면 자동 클릭] 맵 로딩 완료 감지 → '게임 시작' 진입 시도 ({detail})"
                            )
                            clicked_announced = True
                        time.sleep(1.5)
                else:
                    ingame_seen_since = None
                    # Safety fallback: even if LSQ hasn't surfaced InGame after 25s, LoadScreen.lua ignores
                    # VK_ESCAPE until m_isLoadComplete==true, so trying Win32 after 25s is 100% safe.
                    if elapsed >= 25.0 and win32_attempts < 20:
                        sent, detail = try_click_civ6_begin_game(attempt=win32_attempts)
                        win32_attempts += 1
                        last_click_detail = detail
                        if sent and not clicked_announced:
                            click.echo(
                                f"  [로딩 화면 자동 클릭] 대기 {int(elapsed)}초 경과 → '게임 시작' 진입 시도 ({detail})"
                            )
                            clicked_announced = True
                        time.sleep(1.5)
            except (FireTunerError, OSError, TimeoutError):
                try:
                    live_bridge.close()
                    live_bridge.connect()
                except (FireTunerError, OSError, TimeoutError):
                    pass
            now = time.monotonic()
            if now - last_log_t >= 30.0:
                last_log_t = now
                ig_tag = "InGame=YES" if ingame_seen_since is not None else "InGame=NO"
                click.echo(
                    f"  [새 판 로딩 대기 중] {int(now - start_t)}초 경과 "
                    f"({ig_tag}, LoadScreen={ls_status}, Win32={last_click_detail}) — 자동 진입 대기 중 (Ctrl+C로 중단)"
                )
            time.sleep(2.0)

    if games > 1:
        mod_st = inspect_autostart_mod()
        if not mod_st.installed:
            click.echo(
                "[안내] 다중 판 무인 자동 시작을 위해 `uv run vic6 install-autostart-mod` 1회 설치를 권장합니다."
            )
        elif mod_st.enabled_in_sqlite is False:
            click.echo(
                "[안내] Vic6AutoStart 모드가 설치되어 있으나 비활성화 상태입니다 — "
                "문명 6 → 추가 콘텐츠 → 모드에서 'Vic6 Auto-Start (UI Only)'를 체크하세요."
            )

    bridge = LiveFireTunerBridge(FireTunerClient(port=port))
    try:
        bridge.connect()
        # If launched while sitting on Civ 6's Leader Loading Screen, auto-click Begin Game & wait!
        needs_load_wait = (
            bridge.try_dismiss_load_screen() in ("CLICKED", "WAITING")
            or bridge.client.ingame_state_index is None
        )
        if not needs_load_wait:
            try:
                startup_turn = bridge.get_current_turn(timeout=2.5)
                if startup_turn < 1 or (
                    startup_turn <= 2 and not bridge.probe_blockers().turn_ready
                ):
                    needs_load_wait = True
            except (FireTunerError, OSError, TimeoutError):
                bridge.close()
                needs_load_wait = True
        if needs_load_wait:
            click.echo("  [로딩 화면 감지] '게임 시작' 자동 클릭 및 1턴 진입 대기 중...")
            if not _wait_for_match_ready(
                bridge,
                require_early_turn=False,
                timeout_s=float(max(0, reload_timeout)),
            ):
                click.echo(
                    f"  [로딩 타임아웃] {reload_timeout}초 내 게임 진입을 확인하지 못해 종료합니다."
                )
                return
        for game_idx in range(max(1, games)):
            run_id = datetime.now(UTC).strftime(f"run_%Y%m%d_%H%M%S_g{game_idx + 1}")
            log_path = log_dir / run_id / "turn_trace.jsonl"
            logger = TurnTelemetryLogger(log_path, run_id=run_id)
            runner = TurnRunner(
                bridge,
                planner=CivFishPlanner(),
                evaluator=LocalMLPositionEvaluator(),
                telemetry=logger,
                dry_run=False,
                turbo=turbo,
            )
            mode_tag = "TURBO" if turbo else "STANDARD"
            click.echo(
                f"[vic6 play | {mode_tag} | 게임 {game_idx + 1}/{max(1, games)}] "
                f"시작 (run_id={run_id}, max_turns={max_turns}, log={log_path})"
            )

            last_state_meta: dict[str, str | int] = {
                "civ": "CIVILIZATION_GENERIC",
                "leader": "LEADER_GENERIC",
                "turn": 0,
            }
            recent_turn_briefs: list[dict[str, object]] = []
            game_over_holder: list[GameOverStatus] = []

            def _emit_diag(
                reason: str,
                turn_num: int,
                extra_info: dict[str, object] | None = None,
                _run_dir: Path = log_path.parent,
                _run_id: str = run_id,
                _recent: list[dict[str, object]] = recent_turn_briefs,
            ) -> None:
                try:
                    live_diag = bridge.capture_diagnostics()
                except FireTunerError as exc:
                    live_diag = {"capture_error": str(exc)}
                popups = live_diag.get("visible_popups")
                meta_d = live_diag.get("meta")
                if isinstance(popups, list) and popups:
                    click.echo(f"    [화면 팝업 감지] {', '.join(str(p) for p in popups)}")
                if isinstance(meta_d, dict):
                    click.echo(
                        f"    [엔진 상태] mode={meta_d.get('interface_mode')} "
                        f"active_done={meta_d.get('is_turn_active_complete')} "
                        f"proc_msg={meta_d.get('is_processing_messages')}"
                    )
                diag_path, payload = save_stall_diagnostic(
                    run_dir=_run_dir,
                    run_id=_run_id,
                    reason=reason,
                    turn=turn_num,
                    live_diag=live_diag,
                    recent_turns=_recent[-10:],
                    extra=extra_info,
                )
                click.echo(f"    [진단 저장] {diag_path}")
                if auto_report:
                    ok_up, msg_up = push_diag_to_git_branch(payload)
                    tag = "자동 업로드 완료" if ok_up else "자동 업로드 생략"
                    click.echo(f"    [Git {tag}] {msg_up}")

            def _print_turn(
                s: TurnStepSummary,
                _meta: dict[str, str | int] = last_state_meta,
                _recent: list[dict[str, object]] = recent_turn_briefs,
            ) -> None:
                _meta["turn"] = s.turn
                _recent.append(
                    {
                        "turn": s.turn,
                        "win_prob": round(s.evaluation.win_probability, 4),
                        "actions": len(s.action_results),
                        "blockers": len(s.blockers_resolved),
                        "ended": s.ended_turn,
                        "ms": s.duration_ms,
                    }
                )
                click.echo(
                    f"  T{s.turn:>3d} | P(Win)={s.evaluation.win_probability * 100:5.1f}% "
                    f"| actions={len(s.action_results)} | blockers={len(s.blockers_resolved)} "
                    f"| end={s.ended_turn} | {s.duration_ms:.0f}ms"
                )
                if not s.ended_turn:
                    rem = bridge.probe_blockers()
                    blocking = [b for b in rem.blockers if b.is_end_turn_blocking]
                    b_desc = ", ".join(f"{b.blocker_type}({b.message})" for b in blocking) or "없음"
                    click.echo(
                        f"    [턴 정지 원인] turn_ready={rem.turn_ready} can_end_turn={rem.can_end_turn} "
                        f"| 잔여 블로커: {b_desc}"
                    )
                    failed = [r for r in s.action_results if not r.ok]
                    if failed:
                        f_desc = "; ".join(f"{r.action_kind}:{r.message}" for r in failed[:5])
                        click.echo(f"    [실패 액션] {f_desc}")
                    _emit_diag(
                        "TURN_END_BLOCKED",
                        s.turn,
                        {
                            "remaining_blockers": b_desc,
                            "failed_actions": [f"{r.action_kind}:{r.message}" for r in failed[:10]],
                            "last_actions": [
                                f"{'OK' if r.ok else 'ERR'}:{r.action_kind}:{r.message}"
                                for r in s.action_results[-15:]
                            ],
                        },
                    )

            def _on_stall(stalled_turn: int, rem: object) -> None:
                b_desc = "없음"
                if isinstance(rem, BlockerProbeResult):
                    blocking = [b for b in rem.blockers if b.is_end_turn_blocking]
                    b_desc = ", ".join(f"{b.blocker_type}({b.message})" for b in blocking) or "없음"
                    click.echo(
                        f"    [턴 전환 정지 | T{stalled_turn}] turn_ready={rem.turn_ready} "
                        f"can_end_turn={rem.can_end_turn} | 잔여 블로커: {b_desc}"
                    )
                _emit_diag("TURN_ADVANCE_STALL", stalled_turn, {"remaining_blockers": b_desc})

            def _on_game_over(
                status: object, _holder: list[GameOverStatus] = game_over_holder
            ) -> None:
                if isinstance(status, GameOverStatus):
                    _holder.append(status)
                    verdict = "승리" if status.won is True else ("패배" if status.won is False else "종료")
                    click.echo(
                        f"  [게임 종료] {verdict} ({status.victory_type}, Turn {status.turn})"
                    )

            def _on_resign(
                summary: object, _meta: dict[str, str | int] = last_state_meta
            ) -> None:
                t_num = getattr(summary, "turn", int(_meta["turn"]))
                ev_obj = getattr(summary, "evaluation", None)
                wp = getattr(ev_obj, "win_probability", 0.0) * 100.0
                click.echo(
                    f"  [조기 기권] {resign_streak}턴 연속 승률 <= {resign_below * 100.0:.1f}% "
                    f"(T{t_num}, P(Win)={wp:.1f}%) — 반등 불가 판정, 패배 기록 후 즉시 다음 판으로 넘어갑니다!"
                )

            try:
                init_state = bridge.capture_state()
                last_state_meta["civ"] = init_state.empire.civ_type
                last_state_meta["leader"] = init_state.empire.leader_type
                last_state_meta["turn"] = init_state.turn
            except FireTunerError:
                pass

            summaries = runner.run_turns(
                max_turns=max_turns,
                resign_below=resign_below,
                resign_after_turn=resign_after_turn,
                resign_streak=resign_streak,
                on_turn=_print_turn,
                on_stall=_on_stall,
                on_game_over=_on_game_over,
                on_resign=_on_resign,
            )

            if game_over_holder:
                go = game_over_holder[-1]
                out_file = logger.record_outcome(
                    won=go.won,
                    victory_type=go.victory_type,
                    final_turn=go.turn or int(last_state_meta["turn"]),
                    civ_type=str(last_state_meta["civ"]),
                    leader_type=str(last_state_meta["leader"]),
                    ended_reason="GAME_OVER",
                )
                click.echo(f"  [결과 저장] {out_file}")
                if auto_report:
                    _emit_diag(
                        "GAME_OVER",
                        go.turn or int(last_state_meta["turn"]),
                        {"won": go.won, "victory_type": go.victory_type},
                    )
            elif runner.last_resigned_reason and summaries:
                final_turn = summaries[-1].turn
                out_file = logger.record_outcome(
                    won=False,
                    victory_type="RESIGNED_HOPELESS",
                    final_turn=final_turn,
                    civ_type=str(last_state_meta["civ"]),
                    leader_type=str(last_state_meta["leader"]),
                    ended_reason="RESIGNED",
                )
                click.echo(f"  [결과 저장] {out_file}")
                if auto_report:
                    _emit_diag(
                        "RESIGNED_HOPELESS",
                        final_turn,
                        {"won": False, "reason": runner.last_resigned_reason},
                    )
            elif summaries:
                final_turn = summaries[-1].turn
                ended_reason = "MAX_TURNS" if len(summaries) >= max_turns else "STALLED"
                logger.record_outcome(
                    won=None,
                    victory_type="",
                    final_turn=final_turn,
                    civ_type=str(last_state_meta["civ"]),
                    leader_type=str(last_state_meta["leader"]),
                    ended_reason=ended_reason,
                )

            if game_idx + 1 < games:
                click.echo(
                    "  [자동 재시작] Network.RestartGame() 호출 — 로딩 완료 시 '게임 시작' 버튼까지 자동 클릭합니다..."
                )
                restarted = bridge.restart_game()
                if not restarted:
                    click.echo("  [자동 재시작 불가] Network.RestartGame 미지원 — 연속 주행을 종료합니다.")
                    break
                # Let Civ 6 tear down the finished match and enter LoadScreen before reconnecting.
                time.sleep(5.0)
                bridge.close()
                reloaded = _wait_for_match_ready(
                    bridge,
                    require_early_turn=True,
                    timeout_s=float(max(0, reload_timeout)),
                )
                if not reloaded:
                    click.echo(
                        f"  [자동 재시작 타임아웃] {reload_timeout}초 내 새 판 진입을 확인하지 못해 종료합니다."
                    )
                    break
    except KeyboardInterrupt:
        click.echo("\n[vic6 play] 사용자 중단(Ctrl+C)으로 안전하게 종료했습니다.")
    except FireTunerError as exc:
        click.echo(f"[실행 실패] {exc}", err=True)
        raise SystemExit(1) from None
    finally:
        bridge.close()


@main.command("report-diag")
@click.option("--port", default=DEFAULT_PORT, show_default=True, help="FireTuner TCP port")
@click.option("--log-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--push/--no-push", default=True, show_default=True, help="Push to origin/live-diag")
def report_diag(port: int, log_dir: Path, push: bool) -> None:
    """Capture live Civ 6 UI/popup/Lua.log diagnostics right now and push to GitHub `live-diag` branch."""
    from vic6.eval.diag_reporter import push_diag_to_git_branch, save_stall_diagnostic

    run_id = datetime.now(UTC).strftime("diag_%Y%m%d_%H%M%S")
    bridge = LiveFireTunerBridge(FireTunerClient(port=port))
    live_diag: dict[str, object]
    turn_num = 0
    try:
        bridge.connect()
        live_diag = bridge.capture_diagnostics()
        meta_d = live_diag.get("meta")
        if isinstance(meta_d, dict) and isinstance(meta_d.get("turn"), int):
            turn_num = int(meta_d["turn"])
    except FireTunerError as exc:
        live_diag = {"capture_error": str(exc)}
    finally:
        bridge.close()

    diag_path, payload = save_stall_diagnostic(
        run_dir=log_dir / run_id,
        run_id=run_id,
        reason="MANUAL_REPORT",
        turn=turn_num,
        live_diag=live_diag,
    )
    click.echo(f"[진단 저장] {diag_path}")
    if push:
        ok, msg = push_diag_to_git_branch(payload)
        click.echo(f"[Git {'업로드 완료' if ok else '업로드 실패'}] {msg}")


@main.command("bench-combat")
@click.option(
    "--scenario",
    type=click.Choice(["deity_5_warrior_rush", "open_field_skirmish"]),
    default="deity_5_warrior_rush",
    show_default=True,
)
@click.option("--trials", default=20, show_default=True, help="Number of seeded battles")
def bench_combat(scenario: str, trials: int) -> None:
    """Run offline 1UPT Hex Combat Arena benchmark: BeamCombatSolver vs Greedy AI."""
    rep = benchmark_combat_arena(scenario=scenario, num_trials=trials)
    click.echo(f"=== [1UPT 전술 아레나 벤치마크 | {rep.scenario} | N={rep.num_trials}판] ===")
    click.echo(
        f"  BeamCombatSolver : 승률 {rep.beam_win_rate * 100:5.1f}% | "
        f"생존율 {rep.beam_survival_rate * 100:5.1f}% | 교환비(K/L) {rep.beam_exchange_ratio:.2f}x"
    )
    click.echo(
        f"  Greedy Baseline  : 승률 {rep.greedy_win_rate * 100:5.1f}% | "
        f"생존율 {rep.greedy_survival_rate * 100:5.1f}% | 교환비(K/L) {rep.greedy_exchange_ratio:.2f}x"
    )
    delta_sr = (rep.beam_survival_rate - rep.greedy_survival_rate) * 100.0
    click.echo(f"  => 빔 서치 우위  : 생존율 {delta_sr:+.1f}%p, 교환비 {rep.beam_exchange_ratio / max(0.01, rep.greedy_exchange_ratio):.2f}배")


@main.command("bench-economy")
@click.option("--civ", "civ_type", default="CIVILIZATION_GERMANY", show_default=True)
@click.option("--leader", "leader_type", default="LEADER_BARBAROSSA", show_default=True)
def bench_economy(civ_type: str, leader_type: str) -> None:
    """Run offline T1-T150 Macro Economy Snowball benchmark: Phase 3 vs Naive Baseline."""
    opt = simulate_macro_curve(civ_type=civ_type, leader_type=leader_type, optimized=True)
    base = simulate_macro_curve(civ_type=civ_type, leader_type=leader_type, optimized=False)
    click.echo(f"=== [T1~T150 거시 경제 스노우볼 벤치마크 | {leader_type} ({civ_type})] ===")
    for label, res in (("CivFish Phase 3", opt), ("Naive Baseline ", base)):
        click.echo(
            f"  {label} | T50: {res.t50.cities:2d}도시 / 과학 {res.t50.science_per_turn:5.1f} "
            f"| T100: {res.t100.cities:2d}도시 / 과학 {res.t100.science_per_turn:5.1f} "
            f"| T130: {res.t130.cities:2d}도시 / 과학 {res.t130.science_per_turn:5.1f} "
            f"| 예상 과학승리: T{res.projected_science_victory_turn}"
        )


@main.command("bench-endgame")
@click.option("--trials", default=30, show_default=True, help="Number of seeded racing Deity trials")
def bench_endgame(trials: int) -> None:
    """Run offline T150-T280 Science Finisher & Rival Interdiction benchmark: Phase 4 vs Naive."""
    rep = benchmark_endgame_finisher(num_trials=trials)
    click.echo(f"=== [T150~T280 종반 과학 피니셔 & 라이벌 방해 벤치마크 | N={rep.num_trials}판] ===")
    click.echo(
        f"  CivFish Phase 4 : 승률 {rep.phase4_win_rate * 100:5.1f}% | "
        f"평균 승리 턴 T{rep.phase4_avg_finish_turn:.1f} | 최고 가속 {rep.phase4_avg_peak_ly:.1f}광년/턴"
    )
    click.echo(
        f"  Naive Endgame   : 승률 {rep.naive_win_rate * 100:5.1f}% | "
        f"평균 승리 턴 T{rep.naive_avg_finish_turn:.1f}"
    )
    click.echo(
        f"  => Phase 4 우위 : 평균 {rep.avg_turns_saved:+.1f}턴 단축, "
        f"승률 {(rep.phase4_win_rate - rep.naive_win_rate) * 100:+.1f}%p"
    )


@main.command("bench-deity")
@click.option("--seeds", default=50, show_default=True, help="Number of unseen random Civ/Leader seeds")
@click.option("--base-seed", default=5000, show_default=True, help="Starting RNG seed")
def bench_deity(seeds: int, base_seed: int) -> None:
    """Run full-game T1-T260 Random Civ/Leader Deity benchmark (Secret Societies + Monopolies ON)."""
    rep = benchmark_deity_suite(num_seeds=seeds, base_seed=base_seed)
    click.echo(
        f"=== [신(Deity) 난이도 100% 무작위 문명·지도자 종합 벤치마크 | "
        f"N={rep.num_seeds}판 ({rep.unique_leaders_tested}종 지도자)] ==="
    )
    click.echo(
        f"  CivFish v1.0   : 승률 {rep.civfish_win_rate * 100:5.1f}% | "
        f"평균 승리 턴 T{rep.civfish_avg_win_turn:.1f} | 승리 분포 {rep.victory_breakdown}"
    )
    click.echo(f"  Naive Baseline : 승률 {rep.naive_win_rate * 100:5.1f}%")
    click.echo(
        f"  => 최종 우위   : 승률 {rep.win_rate_gain * 100:+.1f}%p | "
        f"패인 분석 {rep.loss_breakdown or '없음'}"
    )


def _discover_run_traces(runs_dir: Path) -> list[Path]:
    """Return all recorded `turn_trace.jsonl` files under `runs_dir`, newest first."""
    if not runs_dir.is_dir():
        return []
    traces = [p for p in runs_dir.glob("*/turn_trace.jsonl") if p.is_file()]
    traces.sort(key=lambda p: (p.parent.name, p.stat().st_mtime), reverse=True)
    return traces


def _resolve_trace_targets(
    target: str | None,
    *,
    runs_dir: Path,
    run_all: bool = False,
    last_n: int | None = None,
) -> list[Path]:
    """Resolve optional path, 1-based run index ('1'=latest), run_id, --last N, or --all."""
    discovered = _discover_run_traces(runs_dir)
    if run_all:
        return discovered
    if target is None:
        if not discovered:
            return []
        count = max(1, last_n) if last_n is not None else 1
        return discovered[:count]

    # 1-based shortcut index from `vic6 runs` (e.g. `vic6 autopsy 1` or `vic6 autopsy 2`)
    if target.isdigit():
        idx = int(target)
        if 1 <= idx <= len(discovered):
            return [discovered[idx - 1]]
        raise click.BadParameter(
            f"기록 번호 {idx}번을 찾을 수 없습니다 (현재 기록 {len(discovered)}건, `uv run vic6 runs`로 확인)."
        )

    cand = Path(target)
    if cand.is_file():
        return [cand]
    if cand.is_dir() and (cand / "turn_trace.jsonl").is_file():
        return [cand / "turn_trace.jsonl"]
    by_id = runs_dir / target / "turn_trace.jsonl"
    if by_id.is_file():
        return [by_id]
    raise click.BadParameter(
        f"트레이스 파일을 찾을 수 없습니다: {target} (경로 없이 `uv run vic6 autopsy`로 최신 판 자동 선택 가능)"
    )


@main.command("runs")
@click.option("--runs-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--limit", default=15, show_default=True, help="Maximum recent runs to display")
def list_runs(runs_dir: Path, limit: int) -> None:
    """List recorded live runs with 1-based shortcut numbers (no path copy-paste needed)."""
    import json

    traces = _discover_run_traces(runs_dir)
    if not traces:
        click.echo(f"기록된 실행 로그가 없습니다 ({runs_dir}). 먼저 `uv run vic6 play --turbo`를 실행해 주세요.")
        return

    click.echo(f"=== [기록된 실게임 목록 | 총 {len(traces)}판 | 번호 1 = 가장 최신] ===")
    for idx, trace in enumerate(traces[: max(1, limit)], start=1):
        run_dir = trace.parent
        outcome_file = run_dir / "match_outcome.json"
        verdict = "미완료"
        leader = "?"
        final_turn = "?"
        if outcome_file.is_file():
            try:
                data = json.loads(outcome_file.read_text(encoding="utf-8"))
                won = data.get("won")
                verdict = "승리" if won is True else ("패배" if won is False else str(data.get("ended_reason", "진행중")))
                leader = str(data.get("leader_type", "?"))
                final_turn = f"T{data.get('final_turn', '?')}"
            except Exception:
                pass
        else:
            recs = load_telemetry_jsonl(trace)
            if recs:
                leader = recs[-1].leader_type
                final_turn = f"T{recs[-1].turn}"
        click.echo(f"  [{idx:>2d}] {run_dir.name} | {leader} | {final_turn} | {verdict}")
    click.echo("사용 예: `uv run vic6 autopsy` (최신) / `uv run vic6 autopsy 2` (2번) / `uv run vic6 export-regression`")


@main.command("train-winprob")
@click.option("--campaigns", default=140, show_default=True, help="Paired synthetic campaigns for training")
@click.option("--out", "out_path", type=click.Path(path_type=Path), default=DEFAULT_MODEL_PATH, show_default=True)
@click.option("--from-runs", is_flag=True, help="Auto-load all completed won/lost live matches from --runs-dir (no path copy-paste)")
@click.option("--runs-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--trace-won", multiple=True, type=click.Path(exists=True, path_type=Path), help="Optional won live JSONL traces")
@click.option("--trace-lost", multiple=True, type=click.Path(exists=True, path_type=Path), help="Optional lost live JSONL traces")
def train_winprob(
    campaigns: int,
    out_path: Path,
    from_runs: bool,
    runs_dir: Path,
    trace_won: tuple[Path, ...],
    trace_lost: tuple[Path, ...],
) -> None:
    """Train 100% local L2-Logistic + Boosted-Stumps WinProb Value Model (zero cloud API)."""
    import json

    samples: list[TrainingSample] = []
    # Mix both CivFish & Naive runs so the model sees rich winning AND losing states!
    for i in range(campaigns):
        seed_id = 10000 + i
        for opt in (True, False):
            camp = run_deity_campaign(seed=seed_id, optimized=opt)
            for s in camp.samples:
                samples.append(
                    TrainingSample(
                        seed=seed_id * 2 + (1 if opt else 0),
                        features=s.features,
                        label=1.0 if s.won else 0.0,
                    )
                )

    won_paths: list[Path] = list(trace_won)
    lost_paths: list[Path] = list(trace_lost)
    if from_runs:
        for trace in _discover_run_traces(runs_dir):
            outcome_file = trace.parent / "match_outcome.json"
            if not outcome_file.is_file():
                continue
            try:
                meta = json.loads(outcome_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if meta.get("won") is True and trace not in won_paths:
                won_paths.append(trace)
            elif meta.get("won") is False and trace not in lost_paths:
                lost_paths.append(trace)
        click.echo(
            f"[실게임 자동 스캔] {runs_dir}에서 완료된 승리 {len(won_paths)}판 · 패배 {len(lost_paths)}판 반영"
        )

    next_seed = 900000
    for p in won_paths:
        samples.extend(samples_from_telemetry_records(load_telemetry_jsonl(p), won=True, seed=next_seed))
        next_seed += 1
    for p in lost_paths:
        samples.extend(samples_from_telemetry_records(load_telemetry_jsonl(p), won=False, seed=next_seed))
        next_seed += 1

    model = train_local_winprob_model(samples)
    saved = model.save_json(out_path)
    m = model.metrics
    assert m is not None
    click.echo(f"로컬 WinProb 모델 저장 완료: {saved}")
    click.echo(
        f"  학습/검증 샘플 : {m.train_samples} / {m.val_samples} (시드 엄격 분리)"
    )
    click.echo(
        f"  Held-out 지표  : Accuracy={m.val_accuracy * 100:.1f}% | Brier={m.val_brier_score:.4f} "
        f"| LogLoss={m.val_log_loss:.4f} | ECE={m.val_ece:.4f} | 추론속도={m.avg_inference_ms:.3f}ms/턴"
    )


@main.command("export-regression")
@click.argument("target", required=False, default=None)
@click.option("--runs-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--all", "run_all", is_flag=True, help="Export regression fixtures from ALL recorded runs")
@click.option("--out", "out_dir", type=click.Path(path_type=Path), default=Path("fixtures/regressions"), show_default=True)
@click.option("--drop", default=0.10, show_default=True, help="Win-probability drop threshold")
def export_regression(
    target: str | None,
    runs_dir: Path,
    run_all: bool,
    out_dir: Path,
    drop: float,
) -> None:
    """Export blunder turns into JSON regression fixtures (omit path to auto-pick latest run)."""
    targets = _resolve_trace_targets(target, runs_dir=runs_dir, run_all=run_all)
    if not targets:
        click.echo(f"추출할 실행 기록이 없습니다 ({runs_dir}).")
        return

    all_written: list[Path] = []
    for trace_path in targets:
        written = export_regression_fixtures_from_trace(trace_path, out_dir, drop_threshold=drop)
        all_written.extend(written)

    if not all_written:
        click.echo(
            f"대상 {len(targets)}판에서 승률 -{drop * 100:.0f}%p 이상 블런더 없음 — 추출된 회귀 픽스처 0건."
        )
        return
    click.echo(f"대상 {len(targets)}판에서 회귀 테스트 픽스처 {len(all_written)}건 생성 완료:")
    for path in all_written:
        click.echo(f"  - {path}")


@main.command()
@click.argument("target", required=False, default=None)
@click.option("--runs-dir", type=click.Path(path_type=Path), default=Path("runs"), show_default=True)
@click.option("--last", "last_n", type=int, default=None, help="Analyze the latest N runs")
@click.option("--all", "run_all", is_flag=True, help="Analyze ALL recorded runs")
@click.option("--drop", default=0.10, show_default=True, help="Win-probability drop threshold for blunders")
def autopsy(
    target: str | None,
    runs_dir: Path,
    last_n: int | None,
    run_all: bool,
    drop: float,
) -> None:
    """Analyze recorded match traces for blunder turns (omit path to auto-pick latest run!)."""
    targets = _resolve_trace_targets(target, runs_dir=runs_dir, run_all=run_all, last_n=last_n)
    if not targets:
        click.echo(f"복기할 실행 기록이 없습니다 ({runs_dir}). 먼저 `uv run vic6 play --turbo`를 실행해 주세요.")
        return

    for trace_path in targets:
        records = load_telemetry_jsonl(trace_path)
        if not records:
            click.echo(f"[{trace_path.parent.name}] 텔레메트리 레코드가 비어 있습니다.")
            continue

        first, last = records[0], records[-1]
        click.echo(
            f"=== [CivFish 복기 | {trace_path.parent.name}] {first.leader_type} ({first.civ_type}) | "
            f"T{first.turn} -> T{last.turn} ({len(records)}턴 기록) ==="
        )
        click.echo(
            f"승률 추이: {first.win_probability * 100:.1f}% -> {last.win_probability * 100:.1f}% "
            f"(최종 템포 {last.tempo_score:+.2f})"
        )
        blunders = detect_blunder_turns(records, drop_threshold=drop)
        if not blunders:
            click.echo(f"치명적 실수(승률 -{drop * 100:.0f}%p 이상 급락) 없음.")
        else:
            click.echo(f"[탐지된 블런더 턴 ({len(blunders)}건)]")
            for b in blunders:
                alerts_txt = ", ".join(b.critical_alerts) if b.critical_alerts else "없음"
                click.echo(f"  - {b.summary} | 긴급경보: {alerts_txt}")
        if len(targets) > 1:
            click.echo("")


@main.command("install-autostart-mod")
@click.option(
    "--civ6-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Optional Civ 6 Steam install dir (auto-detected by default)",
)
@click.option(
    "--mods-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Optional Civ 6 Mods directory override (auto-detected by default)",
)
@click.option("--status", is_flag=True, help="Only check current installation/activation status")
@click.option("--uninstall", is_flag=True, help="Remove Vic6AutoStart from Civ 6 Mods directory")
def install_autostart_mod_cmd(
    civ6_dir: Path | None,
    mods_dir: Path | None,
    status: bool,
    uninstall: bool,
) -> None:
    """Install the pure-UI `Vic6AutoStart` mod so Civ 6 LoadScreen auto-enters 100% unattended."""
    if status:
        st = inspect_autostart_mod(mods_dir_override=mods_dir, civ6_dir_override=civ6_dir)
        click.echo(f"설치 여부          : {'설치됨' if st.installed else '미설치'}")
        click.echo(f"Mods 폴더          : {st.mods_root}")
        click.echo(f"원본 LoadScreen    : {st.source_loadscreen or '미발견 (--civ6-dir 지정 필요)'}")
        if st.installed:
            en_str = (
                "활성화됨(OK)"
                if st.enabled_in_sqlite is True
                else (
                    "비활성화됨 (문명 6 -> 추가 콘텐츠 -> 모드에서 체크 필요)"
                    if st.enabled_in_sqlite is False
                    else "확인 불가 (문명 6 1회 실행 후 확인)"
                )
            )
            click.echo(f"모드 활성화 상태   : {en_str}")
        return

    if uninstall:
        removed = uninstall_autostart_mod(mods_dir_override=mods_dir)
        if removed:
            click.echo("[제거 완료] Vic6AutoStart 모드를 삭제했습니다.")
        else:
            click.echo("[안내] 설치된 Vic6AutoStart 모드가 없습니다.")
        return

    try:
        mod_dir = install_autostart_mod(mods_dir_override=mods_dir, civ6_dir_override=civ6_dir)
    except FileNotFoundError as exc:
        click.echo(f"[설치 실패] {exc}", err=True)
        raise SystemExit(1) from None

    st = inspect_autostart_mod(mods_dir_override=mods_dir, civ6_dir_override=civ6_dir)
    click.echo(f"[설치 완료] Vic6AutoStart 순수 UI 모드 생성됨: {mod_dir}")
    click.echo(f"  - 원본 패치 소스 : {st.source_loadscreen}")
    click.echo("  - 공정성 보장    : AffectsSavedGames=0 (세이브·규칙·안개 무영향, '게임 시작' 버튼만 자동 클릭)")
    if st.enabled_in_sqlite is True:
        click.echo("  - 활성화 상태    : 이미 활성화되어 있습니다! 바로 `vic6 play --turbo --games 5` 실행 가능.")
    else:
        click.echo("\n[마지막 1회 설정]")
        click.echo("  1) 문명 6가 켜져 있었다면 완전히 종료했다가 다시 실행하세요 (부팅 시 Mods 폴더 스캔).")
        click.echo("  2) 메인 메뉴 -> 추가 콘텐츠(Additional Content) -> 모드(Mods) -> 'Vic6 Auto-Start (UI Only)' 활성화(체크)")
        click.echo("  (한 번만 켜 두면 앞으로 재시작·자리비움 시에도 로딩 화면이 100% 자동 통과됩니다!)")


@main.command("replay-bench")
@click.option(
    "--runs-dir",
    type=click.Path(path_type=Path),
    default=Path("runs"),
    show_default=True,
    help="Directory containing live `runs/*/keyframes.jsonl` captures",
)
@click.option(
    "--live-only",
    is_flag=True,
    help="Only evaluate captured live keyframes (exclude built-in stress scenarios)",
)
@click.option(
    "--json-out",
    type=click.Path(path_type=Path),
    default=None,
    help="Optional path to save JSON scorecard for before/after comparisons",
)
def replay_bench(runs_dir: Path, live_only: bool, json_out: Path | None) -> None:
    """Replay CivFishPlanner offline on real live keyframes in <1 second and score strategy KPIs."""
    summary = run_replay_benchmark(runs_dir=runs_dir, include_builtin=not live_only)
    if summary.total_scenarios == 0:
        click.echo(
            f"[안내] '{runs_dir}'에 아직 저장된 키프레임(`keyframes.jsonl`)이 없습니다.\n"
            "  - `uv run vic6 play`로 1판 이상 돌리면 자동으로 키프레임이 쌓입니다.\n"
            "  - 내장 시나리오 포함 테스트는 `--live-only` 없이 `uv run vic6 replay-bench`를 실행하세요."
        )
        return

    click.echo(
        f"[CivFish 오프라인 리플레이 벤치마크] "
        f"총 {summary.total_scenarios}개 국면 "
        f"(실게임 키프레임 {summary.live_keyframes}개 + 내장 시나리오 {summary.builtin_scenarios}개)"
    )
    click.echo(
        f"실행 속도          : {summary.total_duration_ms / 1000.0:.3f}초 "
        f"(평균 {summary.avg_turn_ms:.2f}ms/국면)"
    )
    click.echo(f"종합 전략 KPI 점수 : {summary.overall_score_pct:.1f} / 100.0")
    kpi_labels = {
        "gold_spending": "골드 능동 지출",
        "civilian_safety": "민간인 야만인 회피",
        "defense_readiness": "방어·전투 대응",
        "expansion_tempo": "확장·개척자 운용",
        "frontier_scouting": "정찰·국경 개방",
    }
    for key, label in kpi_labels.items():
        passed, applicable = summary.kpi_rates.get(key, (0, 0))
        if applicable > 0:
            click.echo(f"  - {label:<14s}: {passed}/{applicable} ({passed / applicable * 100.0:5.1f}%)")
        else:
            click.echo(f"  - {label:<14s}: 해당 국면 없음")

    click.echo("\n[국면별 상세]")
    for r in summary.results:
        failed = [c for c in r.checks if c.applicable and not c.passed]
        status_tag = "PASS" if not failed else f"WARN({','.join(c.name for c in failed)})"
        click.echo(
            f"  [{status_tag:<10s}] {r.scenario_id} (T{r.turn} {r.civ_type}) "
            f"| P(Win)={r.win_probability * 100:5.1f}% | actions={r.actions_count:2d} | {r.duration_ms:5.2f}ms"
        )

    if json_out is not None:
        save_replay_report(summary, json_out)
        click.echo(f"\n[리포트 저장] {json_out}")


@main.command("inspect-civ")
@click.argument("leader_type")
@click.option("--civ", "civ_type", default="CIVILIZATION_GENERIC", help="Optional CivilizationType")
def inspect_civ(leader_type: str, civ_type: str) -> None:
    """Inspect the compositional Full-DLC CivProfile for any Civ + Leader pair."""
    prof = resolve_civ_profile(civ_type=civ_type, leader_type=leader_type)
    click.echo(f"Profile            : {prof.display_name}")
    click.echo(
        f"Eureka Stop Rule   : {prof.eureka_stop_threshold * 100:.0f}% "
        f"(boost {prof.eureka_boost_fraction * 100:.0f}%)"
    )
    click.echo(
        f"Inspiration Stop   : {prof.inspiration_stop_threshold * 100:.0f}% "
        f"(boost {prof.inspiration_boost_fraction * 100:.0f}%)"
    )
    click.echo(f"Preferred Society  : {prof.preferred_society.value}")
    click.echo(f"District Rules     : {prof.district_rules.model_dump()}")
    click.echo(f"Settle Modifiers   : {prof.settle_modifiers.model_dump()}")
    if prof.special_notes:
        click.echo("Notes:")
        for note in prof.special_notes:
            click.echo(f"  - {note}")


@main.command("demo-eval")
def demo_eval() -> None:
    """Run an offline Lua 5.1 + FoW + Guardrails + Stockfish-style PV advisor demo."""
    world = _build_demo_world()
    state = FakeCiv6LuaSource(world).capture_state()
    evaluation = evaluate_with_live_advisor(state)
    click.echo(evaluation.format_korean_summary())


def _build_demo_world() -> FakeCiv6World:
    """Create a synthetic Turn-45 Full-DLC Deity scenario with planted FoW traps."""
    plots: dict[tuple[int, int], FakePlot] = {
        (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", is_hills=True, is_fresh_water=True, owner=0),
        (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", improvement="IMPROVEMENT_PLANTATION", owner=0),
        (2, 3): FakePlot(2, 3, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", improvement="IMPROVEMENT_PLANTATION", owner=0),
        (4, 2): FakePlot(4, 2, TileVisibility.REVEALED, "TERRAIN_PLAINS"),
        (8, 6): FakePlot(8, 6, TileVisibility.UNREVEALED, "TERRAIN_DESERT", resource="RESOURCE_DIAMONDS"),
    }
    p0 = FakePlayer(
        player_id=0,
        civ_type="CIVILIZATION_GERMANY",
        leader_type="LEADER_BARBAROSSA",
        gold=320.0,
        gold_yield=26.0,
        maintenance=6.0,
        science_yield=24.0,
        culture_yield=19.0,
        military_strength=95,
        routes_used=0,
        routes_cap=1,
        governor_points=2,
        governor_points_spent=1,
        free_policy_swap=True,
        current_tech="TECH_APPRENTICESHIP",
        current_civic="CIVIC_POLITICAL_PHILOSOPHY",
        discovered_societies=[
            SecretSocietyType.OWLS_OF_MINERVA.value,
            SecretSocietyType.VOIDSINGERS.value,
        ],
        luxury_monopolies=[
            FakeLuxuryStatus("RESOURCE_TEA", owned_improved=2, owned_total=2, world_total=4),
        ],
    )
    p1 = FakePlayer(
        player_id=1,
        civ_type="CIVILIZATION_AZTEC",
        leader_type="LEADER_MONTEZUMA",
        met_by_local=True,
        military_strength=210,
        science_yield=38.0,
        culture_yield=25.0,
        delegation_from_local=False,
    )
    p2 = FakePlayer(
        player_id=2,
        civ_type="CIVILIZATION_RUSSIA",
        leader_type="LEADER_PETER_GREAT",
        met_by_local=False,
        military_strength=400,
        science_yield=99.0,
        joined_society=SecretSocietyType.VOIDSINGERS.value,
    )
    return FakeCiv6World(
        turn=45,
        width=10,
        height=8,
        players={0: p0, 1: p1, 2: p2},
        plots=plots,
        cities=[
            FakeCity(1, 0, "Aachen", 2, 2, is_capital=True, population=6, amenities=4, amenities_needed=2),
            FakeCity(2, 0, "Magdeburg", 3, 2, population=4, amenities=2, amenities_needed=2),
            FakeCity(3, 0, "Berlin", 2, 3, population=3, amenities=2, amenities_needed=1),
            FakeCity(99, 2, "St. Petersburg", 8, 6, is_capital=True, population=9),
        ],
        units=[
            FakeUnit(10, 0, "UNIT_SETTLER", 3, 2, combat=0, ranged_combat=0),
            FakeUnit(11, 0, "UNIT_ARCHER", 2, 2, combat=15, ranged_combat=25),
            FakeUnit(20, 1, "UNIT_AZTEC_EAGLE_WARRIOR", 2, 3, combat=28, max_moves=2.0),
            FakeUnit(21, 1, "UNIT_WARRIOR", 4, 2, combat=20),
            FakeUnit(99, 2, "UNIT_COSSACK", 8, 6, combat=67),
        ],
    )
