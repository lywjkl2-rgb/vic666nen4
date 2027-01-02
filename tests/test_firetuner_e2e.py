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


def test_blocker_probe_overrides_ui_can_end_turn_for_dedication_and_diplo_session() -> None:
    """Real Civ 6 UI.CanEndTurn() returns true even with active blockers — probe must set CAN_END=0."""
    from importlib import resources

    import lupa.lua51 as lupa

    from vic6.bridge.blocker_resolver import plan_blocker_resolutions
    from vic6.bridge.live_bridge import parse_blocker_probe_wire
    from vic6.rules.civ_profiles import resolve_civ_profile
    from vic6.sim.fake_civ6_lua import FakeCiv6LuaSource

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.execute(
        """
        Game = {
            GetLocalPlayer = function() return 0 end,
            GetEras = function()
                return {
                    GetCurrentEra = function() return 1 end,
                    GetPlayerNumAllowedCommemorations = function(_, _) return 1 end,
                    GetPlayerActiveCommemorations = function(_, _) return {} end,
                    GetPlayerCommemorateChoices = function(_, _) return {0, 1, 2, 3} end,
                }
            end,
        }
        UI = {
            CanEndTurn = function() return true end,
            IsProcessingMessages = function() return false end,
        }
        EndTurnBlockingTypes = {
            NO_ENDTURN_BLOCKING = 0,
            ENDTURN_BLOCKING_COMMEMORATION_AVAILABLE = 17,
            ENDTURN_BLOCKING_RESEARCH = 5,
        }
        NotificationManager = {
            GetList = function() return {} end,
            GetFirstEndTurnBlocking = function() return 17 end,
            GetAllEndTurnBlocking = function() return {17, 5} end,
        }
        PlayerManager = {
            GetAliveMajorIDs = function() return {0, 1} end,
        }
        DiplomacyManager = {
            FindOpenSessionID = function(_, other) if other == 1 then return 42 end return -1 end,
        }
        Players = {
            [0] = {
                IsTurnActiveComplete = function() return true end,
                GetTechs = function() return { GetResearchingTech = function() return -1 end } end,
                GetCulture = function()
                    return {
                        GetProgressingCivic = function() return 2 end,
                        GetNumPolicySlotsOpen = function() return 0 end,
                    }
                end,
                GetCities = function() return { Members = function() return function() return nil end end } end,
                GetUnits = function() return { Members = function() return function() return nil end end } end,
            },
        }
        """
    )
    probe_lua = (
        resources.files("vic6.bridge.lua").joinpath("blocker_probe.lua").read_text(encoding="utf-8")
    )
    lua.execute(probe_lua)
    probe = parse_blocker_probe_wire("\n".join(printed))
    assert probe.turn_ready is True
    assert probe.can_end_turn is False
    btypes = {b.blocker_type for b in probe.blockers}
    assert "DIPLOMACY_SESSION" in btypes
    assert "ENDTURN_BLOCKING_COMMEMORATION_AVAILABLE" in btypes
    assert "ENDTURN_BLOCKING_RESEARCH" in btypes

    session = _make_session_with_blockers()
    state = FakeCiv6LuaSource(session.world).capture_state()
    profile = resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
    resolved = plan_blocker_resolutions(probe, state, profile)
    assert resolved[0].kind == "dismiss_popup"
    assert any(a.kind == "choose_dedication" for a in resolved)
    assert any(a.kind == "set_tech" for a in resolved)


def test_dedication_uses_row_index_and_heroic_age_3_picks_plus_pantheon_and_diplo() -> None:
    """Verify Dedication sends row.Index (not Hash) x3 on Heroic Age, Pantheon skips taken beliefs,
    Governor passes PARAM_PLAYER_ONE, and Diplomacy session rejects deals vs accepts promises."""
    import lupa.lua51 as lupa

    from vic6.domain.actions import AppointGovernorAction, DismissPopupAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, object]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._record = lambda tag, val: calls.append((str(tag), val))
    lua.execute(
        """
        Game = {
            GetLocalPlayer = function() return 0 end,
            GetEras = function()
                return {
                    GetPlayerNumAllowedCommemorations = function(_, _) return 3 end,
                    GetPlayerActiveCommemorations = function(_, _) return {} end,
                    GetPlayerCommemorateChoices = function(_, _) return {0, 1, 2, 3} end,
                }
            end,
            GetReligion = function()
                return {
                    IsInSomePantheon = function(_, idx) return idx == 0 end,
                    IsInSomeReligion = function(_, _) return false end,
                }
            end,
        }
        GameInfo = {
            CommemorationTypes = {
                [0] = { Index = 0, Hash = 9000, CommemorationType = "COMMEMORATION_SCIENTIFIC" },
                [1] = { Index = 1, Hash = 9001, CommemorationType = "COMMEMORATION_CULTURAL" },
                [2] = { Index = 2, Hash = 9002, CommemorationType = "COMMEMORATION_INFRASTRUCTURE" },
                [3] = { Index = 3, Hash = 9003, CommemorationType = "COMMEMORATION_RELIGIOUS" },
            },
            Beliefs = {
                BELIEF_RELIGIOUS_SETTLEMENTS = { Index = 0, Hash = 8000, BeliefType = "BELIEF_RELIGIOUS_SETTLEMENTS", BeliefClassType = "BELIEF_CLASS_PANTHEON" },
                BELIEF_DANCE_OF_THE_AURORA = { Index = 1, Hash = 8001, BeliefType = "BELIEF_DANCE_OF_THE_AURORA", BeliefClassType = "BELIEF_CLASS_PANTHEON" },
            },
            Governors = {
                GOVERNOR_THE_EDUCATOR = { Index = 4, Hash = 7004, GovernorType = "GOVERNOR_THE_EDUCATOR" },
            },
        }
        PlayerOperations = {
            COMMEMORATE = 11, PARAM_COMMEMORATION_TYPE = "COMM",
            FOUND_PANTHEON = 12, PARAM_BELIEF_TYPE = "BELIEF", PARAM_INSERT_MODE = "MODE", VALUE_EXCLUSIVE = 99,
            APPOINT_GOVERNOR = 13, ASSIGN_GOVERNOR = 14,
            PARAM_GOVERNOR_TYPE = "GOV", PARAM_PLAYER_ONE = "P1", PARAM_CITY_DEST = "CITY",
        }
        UI = {
            RequestPlayerOperation = function(_, op, params)
                if op == 11 then _record("COMM", params.COMM) end
                if op == 12 then _record("PANTHEON", tostring(params.BELIEF) .. ":" .. tostring(params.MODE)) end
                if op == 14 then _record("ASSIGN_GOV", tostring(params.GOV) .. ":" .. tostring(params.P1) .. ":" .. tostring(params.CITY)) end
            end,
        }
        Players = { [0] = {} }
        _pendingDeal = true
        DealManager = { HasPendingDeal = function(_, _) return _pendingDeal end }
        DiplomacyManager = {
            AddResponse = function(sid, _, resp) _record("DIPLO_RESP", tostring(sid) .. ":" .. tostring(resp)) end,
            CloseSession = function(sid) _record("DIPLO_CLOSE", sid) end,
        }
        """
    )

    # 1. Heroic Age Dedication -> 3 distinct row.Index values (2, 0, 1), NEVER 9000+ Hash!
    res_ded = parse_action_output(
        "choose_dedication",
        (
            lua.execute("(function()\n" + compile_action_lua(ChooseDedicationAction(commemoration_type="COMMEMORATION_INFRASTRUCTURE")) + "\nend)()")
            or "\n".join(printed)
        ),
    )
    assert res_ded.ok
    comm_vals = [v for k, v in calls if k == "COMM"]
    assert comm_vals == [2, 0, 1]

    # 2. Pantheon skips taken BELIEF_RELIGIOUS_SETTLEMENTS (idx 0) -> picks BELIEF_DANCE_OF_THE_AURORA (Hash 8001) + VALUE_EXCLUSIVE (99)
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(ChoosePantheonAction(belief_type="BELIEF_RELIGIOUS_SETTLEMENTS")) + "\nend)()")
    assert parse_action_output("choose_pantheon", "\n".join(printed)).ok
    assert ("PANTHEON", "8001:99") in calls

    # 3. Governor assign includes PARAM_PLAYER_ONE = 0
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(AppointGovernorAction(governor_type="GOVERNOR_THE_EDUCATOR", city_id=65536)) + "\nend)()")
    assert parse_action_output("appoint_governor", "\n".join(printed)).ok
    assert ("ASSIGN_GOV", "4:0:65536") in calls

    # 4. Diplomacy session: pending deal -> NEGATIVE + Close; promise (no deal) -> POSITIVE + Close
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="DIPLO_SESSION:42:1")) + "\nend)()")
    assert ("DIPLO_RESP", "42:NEGATIVE") in calls
    assert ("DIPLO_CLOSE", 42) in calls

    lua.execute("_pendingDeal = false")
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="DIPLO_SESSION:43:2")) + "\nend)()")
    assert ("DIPLO_RESP", "43:POSITIVE") in calls
    assert ("DIPLO_CLOSE", 43) in calls
