"""End-to-end TCP FireTuner wire protocol, Lua 5.1 execution, blocker, and multi-turn MVP tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from vic6.bridge.action_compiler import compile_action_lua, parse_action_output
from vic6.bridge.live_bridge import DryRunAdvisorBridge, LiveFireTunerBridge
from vic6.bridge.tuner_client import (
    FireTunerClient,
    FireTunerLuaError,
    FireTunerStateNotFoundError,
)
from vic6.domain.actions import (
    ChooseDedicationAction,
    ChoosePantheonAction,
    CityPurchaseAction,
    CitySetProductionAction,
    EndTurnAction,
    JoinSecretSocietyAction,
    SendDelegationAction,
    SetCivicAction,
    SetTechAction,
    UnitBuildImprovementAction,
    UnitMoveAction,
)
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import SecretSocietyType, TileVisibility
from vic6.engine.mvp_runner import TurnRunner
from vic6.eval.telemetry import TurnTelemetryLogger, load_telemetry_jsonl
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6World,
    FakeLuxuryStatus,
    FakePlayer,
    FakePlot,
    FakeUnit,
)
from vic6.sim.fake_tuner_server import (
    FakeFireTunerServer,
    FakeNotification,
    MutableFakeGameSession,
)


def _make_session_with_blockers() -> MutableFakeGameSession:
    plots = {
        (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", is_hills=True, owner=0),
        (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", owner=0),
        (2, 3): FakePlot(2, 3, TileVisibility.VISIBLE, "TERRAIN_GRASS", owner=0),
        # Unrevealed secret plot (must NEVER leak over TCP!)
        (8, 6): FakePlot(8, 6, TileVisibility.UNREVEALED, "TERRAIN_DESERT", resource="RESOURCE_SECRET_CANARY"),
    }
    p0 = FakePlayer(
        player_id=0,
        civ_type="CIVILIZATION_GERMANY",
        leader_type="LEADER_BARBAROSSA",
        gold=150.0,
        science_yield=12.0,
        culture_yield=10.0,
        governor_points=1,
        governor_points_spent=0,
        current_tech=None,   # Blocker #1: Choose Tech!
        current_civic=None,  # Blocker #2: Choose Civic!
        discovered_societies=[SecretSocietyType.OWLS_OF_MINERVA.value],
        luxury_monopolies=[FakeLuxuryStatus("RESOURCE_TEA", 2, 2, 4)],
    )
    p1 = FakePlayer(
        player_id=1,
        civ_type="CIVILIZATION_AZTEC",
        leader_type="LEADER_MONTEZUMA",
        met_by_local=True,
        delegation_from_local=False,
        military_strength=140,
    )
    world = FakeCiv6World(
        turn=10,
        width=10,
        height=8,
        players={0: p0, 1: p1},
        plots=plots,
        cities=[
            # Blocker #3: Idle city production!
            FakeCity(1, 0, "Aachen", 2, 2, is_capital=True, population=3, current_production=""),
        ],
        units=[
            # Blocker #4: Movable Warrior!
            FakeUnit(10, 0, "UNIT_WARRIOR", 2, 2, hp=100, combat=20, moves_remaining=2.0),
        ],
    )
    # Blocker #5: Active blocking popup notification!
    notifs = [
        FakeNotification(
            notif_id=501,
            type_name="NOTIFICATION_DIPLOMACY_SESSION",
            message="Montezuma greets you",
            end_turn_blocking=True,
        )
    ]
    return MutableFakeGameSession(world=world, notifications=notifs)


def test_e2e_firetuner_tcp_3_consecutive_turns_and_telemetry(tmp_path: Path) -> None:
    session = _make_session_with_blockers()
    log_path = tmp_path / "run_e2e" / "turn_trace.jsonl"
    logger = TurnTelemetryLogger(log_path, run_id="e2e_test")

    with FakeFireTunerServer(session) as server:
        client = FireTunerClient(host="127.0.0.1", port=server.port)
        bridge = LiveFireTunerBridge(client)
        bridge.connect()
        try:
            assert "Civilization VI" in client.app_identity
            assert client.ingame_state_index == 2

            # Verify live GameInfo sync over real TCP
            gi = bridge.sync_gameinfo()
            assert gi.local_leader_type == "LEADER_BARBAROSSA"
            assert "TECH_CURRENCY" in gi.tech_costs

            # Run 3 full turns autonomously over real TCP + Lua 5.1!
            runner = TurnRunner(bridge, telemetry=logger, dry_run=False)
            summaries = runner.run_turns(
                max_turns=3,
                turn_advance_timeout_s=2.0,
                poll_interval_s=0.01,
            )

            assert [s.turn for s in summaries] == [10, 11, 12]
            assert all(s.ended_turn for s in summaries)
            assert session.world.turn == 13

            # Verify survival delegation, Secret Society join, and all blockers resolved!
            assert session.world.players[1].delegation_from_local is True
            assert session.world.players[0].joined_society == SecretSocietyType.OWLS_OF_MINERVA.value
            assert session.world.players[0].current_tech is not None
            assert session.world.players[0].current_civic is not None
            assert session.world.cities[0].current_production != ""
            assert session.notifications[0].dismissed is True

            # Verify telemetry JSONL recorded all 3 turns cleanly
            records = load_telemetry_jsonl(log_path)
            assert len(records) == 3
            assert records[0].secret_societies_on is True
            assert records[0].monopolies_on is True
            assert records[0].features["turn"] == 10.0
        finally:
            bridge.close()


def test_firetuner_client_errors_and_localhost_guard() -> None:
    with pytest.raises(ValueError, match="localhost"):
        FireTunerClient(host="192.168.1.99")

    # Main menu state (no InGame state loaded yet) -> FireTunerStateNotFoundError
    session = _make_session_with_blockers()
    session.include_ingame_state = False
    with (
        FakeFireTunerServer(session) as server,
        FireTunerClient(port=server.port) as client,
        pytest.raises(FireTunerStateNotFoundError),
    ):
        client.eval_lua("print('hi')", state_name="InGame")

    # Lua runtime syntax error -> FireTunerLuaError
    session.include_ingame_state = True
    with (
        FakeFireTunerServer(session) as server,
        FireTunerClient(port=server.port) as client,
        pytest.raises(FireTunerLuaError),
    ):
        client.eval_lua("this is invalid lua syntax !!!", state_name="InGame")


def test_dry_run_advisor_bridge_never_mutates_game() -> None:
    session = _make_session_with_blockers()
    with FakeFireTunerServer(session) as server, FireTunerClient(port=server.port) as client:
        live = LiveFireTunerBridge(client)
        advisor = DryRunAdvisorBridge(live)
        state = advisor.capture_state()
        assert state.turn == 10
        res = advisor.execute(EndTurnAction())
        assert res.ok
        assert res.state_changed is False
        assert session.world.turn == 10  # Game untouched!


def test_action_compiler_executes_all_major_actions_in_lua51() -> None:
    session = _make_session_with_blockers()
    actions = [
        UnitMoveAction(unit_id=10, target=HexCoord(x=3, y=2)),
        UnitBuildImprovementAction(unit_id=10, improvement_type="IMPROVEMENT_INDUSTRY"),
        CitySetProductionAction(city_id=1, item_kind="BUILDING", item_type="BUILDING_MONUMENT"),
        CityPurchaseAction(
            city_id=1, currency="YIELD_GOLD", item_kind="UNIT", item_type="UNIT_SCOUT"
        ),
        SetTechAction(tech_type="TECH_CURRENCY"),
        SetCivicAction(civic_type="CIVIC_FEUDALISM"),
        JoinSecretSocietyAction(society=SecretSocietyType.OWLS_OF_MINERVA),
        SendDelegationAction(target_player_id=1),
        ChoosePantheonAction(belief_type="BELIEF_RELIGIOUS_SETTLEMENTS"),
        ChooseDedicationAction(commemoration_type="COMMEMORATION_INFRASTRUCTURE"),
    ]
    for act in actions:
        lua_code = compile_action_lua(act)
        lines = session.execute_ingame_lua(lua_code)
        result = parse_action_output(act.kind, "\n".join(lines))
        assert result.ok, f"Action {act.kind} failed: {result.message}"
