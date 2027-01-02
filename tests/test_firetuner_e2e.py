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


def test_live_bottleneck_fixes_production_skip_capture_and_popups() -> None:
    """Verify obsolete production auto-fallback, InGame UNITOPERATION_SKIP_TURN hash,
    Trader auto-route, RazeCity CityDestroyDirectives, Cinematic popup close, and World Congress."""
    import lupa.lua51 as lupa

    from vic6.domain.actions import CityCaptureDecisionAction, DismissPopupAction, UnitSkipAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, object]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), val))
    lua.execute(
        """
        Game = {
            GetLocalPlayer = function() return 0 end,
            GetWorldCongress = function()
                return {
                    IsInSession = function() return true end,
                    GetResolutions = function() return {{ Type = 777 }} end,
                }
            end,
        }
        GameInfo = {
            Units = {
                [0] = { Index = 0, Hash = 100, UnitType = "UNIT_SLINGER" },
                [1] = { Index = 1, Hash = 101, UnitType = "UNIT_ARCHER" },
                [2] = { Index = 2, Hash = 102, UnitType = "UNIT_SETTLER" },
                [3] = { Index = 3, Hash = 103, UnitType = "UNIT_TRADER" },
                UNIT_SLINGER = { Index = 0, Hash = 100, UnitType = "UNIT_SLINGER" },
                UNIT_ARCHER = { Index = 1, Hash = 101, UnitType = "UNIT_ARCHER" },
                UNIT_SETTLER = { Index = 2, Hash = 102, UnitType = "UNIT_SETTLER" },
                UNIT_TRADER = { Index = 3, Hash = 103, UnitType = "UNIT_TRADER" },
            },
            Buildings = {},
            Districts = {
                DISTRICT_CITY_CENTER = { Index = 0, Hash = 300, DistrictType = "DISTRICT_CITY_CENTER" },
            },
            Projects = {},
            UnitOperations = {
                UNITOPERATION_SKIP_TURN = { Hash = 55501 },
                UNITOPERATION_SLEEP = { Hash = 55502 },
                UNITOPERATION_HEAL = { Hash = 55503 },
            },
        }
        setmetatable(GameInfo.Units, { __call = function() return function() return nil end end })
        setmetatable(GameInfo.Buildings, { __call = function() return function() return nil end end })
        setmetatable(GameInfo.Projects, { __call = function() return function() return nil end end })
        UnitOperationTypes = {
            PARAM_X = "X", PARAM_Y = "Y", PARAM_FLAGS = "FLAGS",
            PARAM_X0 = "X0", PARAM_Y0 = "Y0", PARAM_X1 = "X1", PARAM_Y1 = "Y1",
            FORTIFY = 55504,
            MAKE_TRADE_ROUTE = 55509,
        }
        CityOperationTypes = {
            BUILD = 1, PARAM_UNIT_TYPE = "U", PARAM_BUILDING_TYPE = "B",
            PARAM_DISTRICT_TYPE = "D", PARAM_PROJECT_TYPE = "P",
            PARAM_INSERT_MODE = "M", VALUE_EXCLUSIVE = 9,
            PARAM_X = "X", PARAM_Y = "Y",
        }
        CityCommandTypes = { DESTROY = 77 }
        CityDestroyDirectives = { KEEP = 10, RAZE = 11, REJECT = 12 }
        PlayerOperations = {
            WORLD_CONGRESS_RESOLUTION_VOTE = 61,
            WORLD_CONGRESS_SUBMIT_TURN = 62,
            SET_ESCAPE_ROUTE = 63,
            PARAM_RESOLUTION_TYPE = "RT",
            PARAM_WORLD_CONGRESS_VOTES = "WV",
            PARAM_RESOLUTION_OPTION = "RO",
            PARAM_RESOLUTION_SELECTION = "RS",
            PARAM_DISTRICT_TYPE = "DT",
        }
        InterfaceModeTypes = { SELECTION = 0, CINEMATIC = 1 }
        UI = {
            RequestPlayerOperation = function(_, op, p)
                if op == 61 then _rec("WC_VOTE", p.RT) end
                if op == 62 then _rec("WC_SUBMIT", 1) end
                if op == 63 then _rec("SPY_ESC", p.DT) end
            end,
            SetInterfaceMode = function(m) _rec("IFMODE", m) end,
        }
        Events = { StopAllCameraAnimations = function() _rec("STOP_CAM", 1) end }
        ContextPtr = {
            LookUpControl = function(_, path)
                if path == "/InGame/WonderBuiltPopup/Close" then
                    return { DoLeftClick = function() _rec("CLICK", path) end }
                end
                return nil
            end,
        }
        local fakeBQ = {
            CanProduce = function(_, hash, _) return hash == 101 end, -- Slinger(100) obsolete, Archer(101) legal!
        }
        local fakeCity = {
            GetID = function() return 65536 end,
            GetX = function() return 10 end,
            GetY = function() return 10 end,
            GetBuildQueue = function() return fakeBQ end,
        }
        local destCity = { GetID = function() return 65537 end, GetX = function() return 14 end, GetY = function() return 10 end }
        CityManager = {
            GetCity = function(_, cid) if cid == 65536 then return fakeCity end return nil end,
            CanStartOperation = function(_, _, params, _) return params.U == 101 end,
            RequestOperation = function(_, _, params) _rec("BUILD", params.U) end,
            CanStartCommand = function(_, cmd, _) return cmd == 77 end,
            RequestCommand = function(_, cmd, params) _rec("CAPTURE", tostring(cmd) .. ":" .. tostring(params.FLAGS)) end,
        }
        local settlerUnit = { GetID = function() return 1 end, GetType = function() return 2 end, GetX = function() return 10 end, GetY = function() return 10 end }
        local traderUnit = { GetID = function() return 2 end, GetType = function() return 3 end, GetX = function() return 10 end, GetY = function() return 10 end }
        UnitManager = {
            GetUnit = function(_, uid) if uid == 1 then return settlerUnit elseif uid == 2 then return traderUnit end return nil end,
            CanStartOperation = function(u, op, _, _)
                if u == traderUnit and op == 55509 then return true end
                return op == 55501
            end,
            RequestOperation = function(u, op, _) _rec("UNIT_OP", tostring(u:GetID()) .. ":" .. tostring(op)) end,
        }
        PlayerManager = { GetAliveIDs = function() return {0} end }
        Players = {
            [0] = {
                GetCities = function()
                    local list = { fakeCity, destCity }
                    return { Members = function() local i = 0 return function() i = i + 1 if list[i] then return i, list[i] end end end }
                end,
                GetUnits = function()
                    return { Members = function() return function() return nil end end }
                end,
                GetTrade = function() return { GetOutgoingRouteCapacity = function() return 2 end } end,
            },
        }
        """
    )

    # 1. Obsolete UNIT_SLINGER -> auto-falls back to legal UNIT_ARCHER (Hash 101)
    lua.execute("(function()\n" + compile_action_lua(CitySetProductionAction(city_id=65536, item_kind="UNIT", item_type="UNIT_SLINGER")) + "\nend)()")
    assert parse_action_output("city_set_production", "\n".join(printed)).ok
    assert ("BUILD", 101) in calls

    # 2. Settler UnitSkipAction in InGame (no FinishMoves, no UnitOperationTypes.SKIP_TURN) -> uses Hash 55501
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(UnitSkipAction(unit_id=1)) + "\nend)()")
    assert parse_action_output("unit_skip", "\n".join(printed)).ok
    assert ("UNIT_OP", "1:55501") in calls

    # 3. Trader UnitSkipAction -> auto-launches MAKE_TRADE_ROUTE (55509) first!
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(UnitSkipAction(unit_id=2)) + "\nend)()")
    assert parse_action_output("unit_skip", "\n".join(printed)).ok
    assert ("UNIT_OP", "2:55509") in calls

    # 4. CityCaptureDecisionAction with city_id=0 auto-discovers city & uses CityDestroyDirectives.KEEP (10)
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(CityCaptureDecisionAction(city_id=0, decision="KEEP")) + "\nend)()")
    assert parse_action_output("city_capture_decision", "\n".join(printed)).ok
    assert ("CAPTURE", "77:10") in calls

    # 5. Cinematic popup close + World Congress vote/submit + Spy Escape
    for pname in ("CINEMATIC_POPUP:WonderBuiltPopup", "WORLD_CONGRESS_SESSION", "SPY_ESCAPE"):
        printed.clear()
        lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name=pname)) + "\nend)()")
        assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert ("CLICK", "/InGame/WonderBuiltPopup/Close") in calls
    assert ("WC_VOTE", 777) in calls
    assert ("WC_SUBMIT", 1) in calls
    assert ("SPY_ESC", 0) in calls


def test_no_false_positive_blockers_turn1_zero_policies_zero_cities_and_post_wc() -> None:
    """Verify real Civ 6 Turn 1 (2 empty Chiefdom slots, 0 unlocked policies, 0 cities,
    or post-submit World Congress) produces ZERO false-positive blockers when Firaxis
    GetAllEndTurnBlocking() is empty, plus UNSTACK_UNITS and 2nd Governor Title."""
    from importlib import resources

    import lupa.lua51 as lupa

    from vic6.bridge.live_bridge import parse_blocker_probe_wire
    from vic6.domain.actions import AppointGovernorAction, DismissPopupAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, object]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), val))
    lua.execute(
        """
        Game = {
            GetLocalPlayer = function() return 0 end,
            GetWorldCongress = function()
                return { IsInSession = function() return true end } -- still true AFTER submit!
            end,
        }
        UI = {
            CanEndTurn = function() return true end,
            IsProcessingMessages = function() return false end,
            RequestPlayerOperation = function(_, op, p)
                if op == 13 then _rec("APPOINT", p.GOV) end
                if op == 14 then _rec("ASSIGN", tostring(p.GOV) .. ":" .. tostring(p.CITY)) end
            end,
        }
        EndTurnBlockingTypes = { NO_ENDTURN_BLOCKING = 0 }
        NotificationManager = {
            GetList = function() return {} end,
            GetFirstEndTurnBlocking = function() return 0 end,
            GetAllEndTurnBlocking = function() return {} end,
        }
        PlayerManager = { GetAliveMajorIDs = function() return {0} end }
        DiplomacyManager = { FindOpenSessionID = function() return -1 end }
        GameInfo = {
            Governors = {
                [0] = { Index = 0, Hash = 7000, GovernorType = "GOVERNOR_THE_EDUCATOR" },
                [1] = { Index = 1, Hash = 7001, GovernorType = "GOVERNOR_THE_RESOURCE_MANAGER" },
                GOVERNOR_THE_EDUCATOR = { Index = 0, Hash = 7000, GovernorType = "GOVERNOR_THE_EDUCATOR" },
                GOVERNOR_THE_RESOURCE_MANAGER = { Index = 1, Hash = 7001, GovernorType = "GOVERNOR_THE_RESOURCE_MANAGER" },
            },
            Units = {
                [0] = { Index = 0, UnitType = "UNIT_WARRIOR", FormationClass = "FORMATION_CLASS_LAND_COMBAT" },
            },
        }
        PlayerOperations = {
            APPOINT_GOVERNOR = 13, ASSIGN_GOVERNOR = 14,
            PARAM_GOVERNOR_TYPE = "GOV", PARAM_PLAYER_ONE = "P1", PARAM_CITY_DEST = "CITY",
        }
        UnitOperationTypes = { MOVE_TO = 91, PARAM_X = "X", PARAM_Y = "Y" }
        UnitManager = {
            RequestOperation = function(u, op, p) _rec("UNSTACK", tostring(u:GetID()) .. "->" .. tostring(p.X) .. "," .. tostring(p.Y)) end,
        }
        Map = {
            GetPlot = function(x, y)
                return { IsMountain = function() return false end, IsWater = function() return false end, IsImpassable = function() return false end }
            end,
        }
        local u1 = { GetID = function() return 11 end, GetType = function() return 0 end, GetX = function() return 5 end, GetY = function() return 5 end, GetCombat = function() return 20 end, GetMovesRemaining = function() return 2 end }
        local u2 = { GetID = function() return 12 end, GetType = function() return 0 end, GetX = function() return 5 end, GetY = function() return 5 end, GetCombat = function() return 20 end, GetMovesRemaining = function() return 2 end }
        local capCity = { GetID = function() return 65536 end, GetAssignedGovernor = function() return {} end }
        local city2 = { GetID = function() return 65537 end, GetAssignedGovernor = function() return nil end }
        Players = {
            [0] = {
                IsTurnActiveComplete = function() return true end,
                GetTechs = function() return { GetResearchingTech = function() return -1 end } end,
                GetCulture = function()
                    return {
                        GetProgressingCivic = function() return -1 end,
                        GetNumPolicySlotsOpen = function() return 2 end, -- Turn 1 Chiefdom has 2 open slots!
                    }
                end,
                GetCities = function()
                    local list = { capCity, city2 }
                    return {
                        GetCapitalCity = function() return capCity end,
                        Members = function() local i = 0 return function() i = i + 1 if list[i] then return i, list[i] end end end,
                    }
                end,
                GetUnits = function()
                    local list = { u1, u2 }
                    return { Members = function() local i = 0 return function() i = i + 1 if list[i] then return i, list[i] end end end }
                end,
                GetGovernors = function()
                    return {
                        CanAppoint = function() return true end,
                        HasGovernor = function(_, h) return h == 7000 end, -- Pingala already appointed!
                        GetGovernorList = function() return true, { { GetType = function() return 0 end, GetAssignedCity = function() return capCity end } } end,
                    }
                end,
            },
        }
        """
    )
    probe_lua = (
        resources.files("vic6.bridge.lua").joinpath("blocker_probe.lua").read_text(encoding="utf-8")
    )
    lua.execute(probe_lua)
    probe = parse_blocker_probe_wire("\n".join(printed))
    # ZERO false positives despite GetNumPolicySlotsOpen=2, GetResearchingTech=-1, wc:IsInSession=true!
    assert probe.can_end_turn is True
    assert probe.blockers == ()

    # 2nd Governor Title: Pingala(0) already appointed -> MUST appoint Magnus(1) and assign to city2 (65537)!
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(AppointGovernorAction(governor_type="GOVERNOR_THE_EDUCATOR", city_id=65536)) + "\nend)()")
    assert parse_action_output("appoint_governor", "\n".join(printed)).ok
    assert ("APPOINT", 1) in calls
    assert ("ASSIGN", "1:65537") in calls

    # UNSTACK_UNITS moves one of the two stacked warriors off (5, 5)!
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="UNSTACK_UNITS")) + "\nend)()")
    assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert any(k == "UNSTACK" for k, _ in calls)


def test_unit_standby_real_check_false_wake_promote_and_skip_all() -> None:
    """Verify _standby_unit uses real CanStartOperation(..., false), WAKEs, auto-promotes, and routes Traders."""
    import lupa.lua51 as lupa

    from vic6.domain.actions import DismissPopupAction, UnitSkipAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        PlayerManager = { GetAliveIDs = function() return {0} end }
        ActivityTypes = { ACTIVITY_AWAKE = 0, ACTIVITY_HOLD = 1, ACTIVITY_OPERATION = 2 }
        UnitCommandTypes = { WAKE = 10, PROMOTE = 11, PARAM_PROMOTION_TYPE = "PROMO" }
        UnitCommandResults = { PROMOTIONS = "PROMOS" }
        UnitOperationTypes = {
            FORTIFY = 200, ALERT = 201, MAKE_TRADE_ROUTE = 205,
            PARAM_X0 = "X0", PARAM_Y0 = "Y0", PARAM_X1 = "X1", PARAM_Y1 = "Y1",
        }
        GameInfo = {
            UnitOperations = {
                UNITOPERATION_SKIP_TURN = { Hash = 101 },
                UNITOPERATION_SLEEP = { Hash = 102 },
                UNITOPERATION_HEAL = { Hash = 103 },
                UNITOPERATION_FORTIFY = { Hash = 200 },
                UNITOPERATION_ALERT = { Hash = 201 },
            },
            Units = {
                [0] = { Index = 0, UnitType = "UNIT_WARRIOR" },
                [1] = { Index = 1, UnitType = "UNIT_TRADER" },
            },
        }
        local u10 = { _id = 10, _act = 1, GetID = function() return 10 end, GetType = function() return 0 end, GetX = function() return 2 end, GetY = function() return 2 end, IsReadyToSelect = function() return true end, GetMovesRemaining = function() return 2 end }
        local u11 = { _id = 11, _act = 0, GetID = function() return 11 end, GetType = function() return 0 end, GetX = function() return 3 end, GetY = function() return 2 end, IsReadyToSelect = function() return true end, GetMovesRemaining = function() return 2 end }
        local u12 = { _id = 12, _act = 0, GetID = function() return 12 end, GetType = function() return 1 end, GetX = function() return 2 end, GetY = function() return 2 end, IsReadyToSelect = function() return true end, GetMovesRemaining = function() return 2 end }
        local byId = { [10] = u10, [11] = u11, [12] = u12 }
        UnitManager = {
            GetUnit = function(_, id) return byId[id] end,
            GetActivityType = function(u) return u._act end,
            CanStartCommand = function(u, cmd, _, bRes)
                if cmd == 10 then return true end
                if cmd == 11 and u._id == 11 and bRes == true then
                    return true, { PROMOS = { 42 } }
                end
                return false
            end,
            RequestCommand = function(u, cmd, p)
                if cmd == 10 then u._act = 0; _rec("WAKE", u._id) end
                if cmd == 11 then _rec("PROMOTE", tostring(u._id) .. ":" .. tostring(p.PROMO)) end
            end,
            CanStartOperation = function(u, op, _, arg4)
                -- Simulate real Civ 6 trap: loose check (arg4 == true) lies and returns true for SKIP!
                if arg4 == true then return true end
                if u._id == 10 then
                    -- Real check (arg4 == false): SKIP(101) fails, FORTIFY(200) succeeds!
                    return op == 200
                end
                if u._id == 11 then
                    -- All stances fail -> must auto-promote!
                    return false
                end
                if u._id == 12 and op == 205 and type(arg4) == "table" and arg4.X0 == 10 and arg4.Y0 == 10 then
                    return true
                end
                return false
            end,
            RequestOperation = function(u, op, p)
                if op == 205 then _rec("TRADE", tostring(u._id) .. "->" .. tostring(p.X0) .. "," .. tostring(p.Y0))
                else _rec("OP", tostring(u._id) .. ":" .. tostring(op)) end
            end,
        }
        local c1 = { GetX = function() return 2 end, GetY = function() return 2 end }
        local c2 = { GetX = function() return 10 end, GetY = function() return 10 end }
        Players = {
            [0] = {
                GetUnits = function()
                    local list = { u10, u11, u12 }
                    return { Members = function() local i = 0 return function() i = i + 1 if list[i] then return i, list[i] end end end }
                end,
                GetCities = function()
                    local list = { c1, c2 }
                    return { Members = function() local i = 0 return function() i = i + 1 if list[i] then return i, list[i] end end end }
                end,
            },
        }
        """
    )

    # 1. Unit 10: must WAKE and cascade past SKIP(101) to FORTIFY(200) because real check is false!
    lua.execute("(function()\n" + compile_action_lua(UnitSkipAction(unit_id=10)) + "\nend)()")
    assert parse_action_output("unit_skip", "\n".join(printed)).ok
    assert ("WAKE", "10") in calls
    assert ("OP", "10:200") in calls
    assert ("OP", "10:101") not in calls

    # 2. SKIP_ALL_UNITS: handles unit 10 (FORTIFY), unit 11 (auto-PROMOTE 42), and unit 12 (MAKE_TRADE_ROUTE->10,10)!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="SKIP_ALL_UNITS")) + "\nend)()")
    res = parse_action_output("dismiss_popup", "\n".join(printed))
    assert res.ok and res.message == "skip_all_units:3"
    assert ("OP", "10:200") in calls
    assert ("PROMOTE", "11:42") in calls
    assert ("TRADE", "12->10,10") in calls


def test_end_turn_soft_units_world_crisis_diplo_and_purchase_fallback() -> None:
    """Verify EndTurnAction permits soft unit reminders, blocks mandatory ones, and fixes WORLD_CRISIS/war/purchase."""
    import lupa.lua51 as lupa

    from vic6.domain.actions import (
        CityPurchaseAction,
        DeclareWarAction,
        DismissPopupAction,
        EndTurnAction,
        MakePeaceAction,
    )

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        ActionTypes = { ACTION_ENDTURN = 999 }
        UI = {
            CanEndTurn = function() return true end,
            RequestAction = function(a) _rec("ACTION", a) end,
        }
        EndTurnBlockingTypes = {
            NO_ENDTURN_BLOCKING = 0,
            ENDTURN_BLOCKING_UNITS = 1,
            ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS = 2,
            ENDTURN_BLOCKING_PRODUCTION = 3,
            ENDTURN_BLOCKING_EMERGENCY_NEEDS_ATTENTION = 4,
        }
        _blockers = { 1 }
        NotificationManager = {
            GetAllEndTurnBlocking = function() return _blockers end,
            GetFirstEndTurnBlocking = function() return _blockers[1] or 0 end,
            FindEndTurnBlocking = function(bt, _)
                if bt == 4 then return { GetID = function() return 777 end } end
                return nil
            end,
            Dismiss = function(_, nid) _rec("DISMISS", nid) end,
        }
        ContextPtr = {
            LookUpControl = function(_, path)
                if path == "/InGame/WorldCrisisPopup/Close" then
                    return { DoLeftClick = function() _rec("CLICK", path) end }
                end
                return nil
            end,
        }
        local openSid = -1
        DiplomacyManager = {
            FindOpenSessionID = function() return openSid end,
            RequestSession = function(_, target, req) openSid = 55; _rec("DIPLO_REQ", tostring(target) .. ":" .. req) end,
            AddResponse = function(sid, _, resp) _rec("DIPLO_RESP", tostring(sid) .. ":" .. resp) end,
            CloseSession = function(sid) openSid = -1; _rec("DIPLO_CLOSE", sid) end,
        }
        GameInfo = {
            Units = {
                UNIT_SLINGER = { Hash = 300, UnitType = "UNIT_SLINGER" },
                UNIT_ARCHER = { Hash = 301, UnitType = "UNIT_ARCHER" },
            },
            Yields = { YIELD_GOLD = { Index = 0 } },
        }
        CityCommandTypes = { PURCHASE = 1, PARAM_UNIT_TYPE = "U", PARAM_YIELD_TYPE = "Y" }
        CityManager = {
            GetCity = function() return { _id = 1 } end,
            CanStartCommand = function(_, _, p) return p.U == 301 end, -- Slinger obsolete, Archer legal!
            RequestCommand = function(_, _, p) _rec("PURCHASE", p.U) end,
        }
        Players = {
            [0] = {
                GetDiplomacy = function()
                    return { IsDiplomaticActionValid = function() return true end }
                end,
            },
        }
        """
    )

    # 1. EndTurnAction with ONLY ENDTURN_BLOCKING_UNITS -> succeeds!
    lua.execute("(function()\n" + compile_action_lua(EndTurnAction()) + "\nend)()")
    assert parse_action_output("end_turn", "\n".join(printed)).ok
    assert ("ACTION", "999") in calls

    # 2. EndTurnAction with ENDTURN_BLOCKING_UNITS + ENDTURN_BLOCKING_PRODUCTION -> MUST BLOCK!
    printed.clear()
    calls.clear()
    lua.execute("_blockers = { 1, 3 }")
    lua.execute("(function()\n" + compile_action_lua(EndTurnAction()) + "\nend)()")
    blocked_res = parse_action_output("end_turn", "\n".join(printed))
    assert not blocked_res.ok and "BLOCKED" in blocked_res.message
    assert ("ACTION", "999") not in calls

    # 3. WORLD_CRISIS closes popup AND dismisses emergency notification!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="WORLD_CRISIS")) + "\nend)()")
    assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert ("CLICK", "/InGame/WorldCrisisPopup/Close") in calls
    assert ("DISMISS", "777") in calls

    # 4. DeclareWarAction & MakePeaceAction run real DiplomacyManager sessions!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(DeclareWarAction(target_player_id=2, war_type="SURPRISE_WAR")) + "\nend)()")
    lua.execute("(function()\n" + compile_action_lua(MakePeaceAction(target_player_id=2)) + "\nend)()")
    assert ("DIPLO_REQ", "2:DECLARE_SURPRISE_WAR") in calls
    assert ("DIPLO_REQ", "2:MAKE_PEACE") in calls
    assert ("DIPLO_CLOSE", "55") in calls

    # 5. CityPurchaseAction falls back from obsolete UNIT_SLINGER to UNIT_ARCHER!
    printed.clear()
    calls.clear()
    lua.execute(
        "(function()\n"
        + compile_action_lua(CityPurchaseAction(city_id=1, currency="YIELD_GOLD", item_kind="UNIT", item_type="UNIT_SLINGER"))
        + "\nend)()"
    )
    pur = parse_action_output("city_purchase", "\n".join(printed))
    assert pur.ok and "UNIT_ARCHER" in pur.message
    assert ("PURCHASE", "301") in calls


def test_turn_runner_ends_turn_after_skip_all_on_stubborn_unit_reminder() -> None:
    """TurnRunner must sweep SKIP_ALL_UNITS once and legally end turn when only soft unit reminders persist."""
    from vic6.bridge.live_bridge import BlockerProbeResult, TurnBlocker
    from vic6.domain.actions import ActionResult
    from vic6.domain.state import (
        EmpirePrivateState,
        GameModesConfig,
        GameState,
        PlayerPublicState,
    )

    class _StubbornUnitBridge:
        def __init__(self) -> None:
            self.executed: list[str] = []

        def capture_state(self) -> GameState:
            return GameState(
                turn=30,
                map_width=10,
                map_height=10,
                modes=GameModesConfig(),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_ROME",
                    leader_type="LEADER_TRAJAN",
                ),
                players=(
                    PlayerPublicState(
                        player_id=0,
                        civ_type="CIVILIZATION_ROME",
                        leader_type="LEADER_TRAJAN",
                        is_major=True,
                        is_alive=True,
                        is_met=True,
                    ),
                ),
            )

        def probe_blockers(self) -> BlockerProbeResult:
            return BlockerProbeResult(
                can_end_turn=False,
                turn_ready=True,
                blockers=(
                    TurnBlocker(
                        source="STATE_BLOCKER",
                        blocker_type="ENDTURN_BLOCKING_UNITS",
                        entity_id=0,
                        is_end_turn_blocking=True,
                        message="FirstEndTurnBlocking",
                    ),
                    TurnBlocker(
                        source="STATE_BLOCKER",
                        blocker_type="UNIT_NEEDS_ORDERS",
                        entity_id=10,
                        is_end_turn_blocking=False,
                        message="40,13",
                    ),
                ),
            )

        def execute(self, action: object) -> ActionResult:
            kind = getattr(action, "kind", "")
            popup = getattr(action, "popup_name", "")
            self.executed.append(f"{kind}:{popup}" if popup else kind)
            return ActionResult(ok=True, action_kind=kind, message="ok", state_changed=True)

    class _EmptyPlanner:
        def plan_turn(self, state: GameState, profile: object) -> list[object]:
            return []

    bridge = _StubbornUnitBridge()
    runner = TurnRunner(bridge, planner=_EmptyPlanner(), blocker_settle_s=0.0)  # type: ignore[arg-type]
    summary = runner.step_turn()
    assert summary.ended_turn is True
    assert "dismiss_popup:SKIP_ALL_UNITS" in bridge.executed
    assert bridge.executed[-1] == "end_turn"


def test_consider_government_change_upgrades_and_sets_considered() -> None:
    """Verify ChangeGovernmentAction upgrades unlocked tiers AND always calls SetGovernmentChangeConsidered(true)."""
    import lupa.lua51 as lupa

    from vic6.bridge.live_bridge import parse_blocker_probe_wire
    from vic6.domain.actions import ChangeGovernmentAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        PlayerOperations = { CHANGE_GOVERNMENT = 1, PARAM_GOVERNMENT_TYPE = "G" }
        GameInfo = {
            Governments = {
                [0] = { Index = 0, Hash = 10, GovernmentType = "GOVERNMENT_CHIEFDOM" },
                [1] = { Index = 1, Hash = 11, GovernmentType = "GOVERNMENT_CLASSICAL_REPUBLIC" },
                [2] = { Index = 2, Hash = 12, GovernmentType = "GOVERNMENT_MERCHANT_REPUBLIC" },
                GOVERNMENT_CHIEFDOM = { Index = 0, Hash = 10, GovernmentType = "GOVERNMENT_CHIEFDOM" },
                GOVERNMENT_CLASSICAL_REPUBLIC = { Index = 1, Hash = 11, GovernmentType = "GOVERNMENT_CLASSICAL_REPUBLIC" },
                GOVERNMENT_MERCHANT_REPUBLIC = { Index = 2, Hash = 12, GovernmentType = "GOVERNMENT_MERCHANT_REPUBLIC" },
            },
        }
        _curGov = 0
        _unlocked = { [0] = true, [1] = true, [2] = false }
        Players = {
            [0] = {
                GetCulture = function()
                    return {
                        GetCurrentGovernment = function() return _curGov end,
                        IsGovernmentUnlocked = function(_, idx) return _unlocked[idx] == true end,
                        GovernmentChangeMade = function() return false end,
                        RequestChangeGovernment = function(_, h) _rec("REQ_GOV", h); _curGov = 1 end,
                        SetGovernmentChangeConsidered = function(_, v) _rec("CONSIDERED", tostring(v)) end,
                    }
                end,
            },
        }
        """
    )

    # Case 1: Chiefdom(0) -> Classical Republic(1) unlocked: upgrades AND marks considered!
    lua.execute("(function()\n" + compile_action_lua(ChangeGovernmentAction(government_type="GOVERNMENT_CLASSICAL_REPUBLIC")) + "\nend)()")
    r1 = parse_action_output("change_government", "\n".join(printed))
    assert r1.ok and "GOVERNMENT_CLASSICAL_REPUBLIC" in r1.message
    assert ("REQ_GOV", "11") in calls
    assert ("CONSIDERED", "true") in calls

    # Case 2: Already on Classical Republic(1), Merchant Republic(2) NOT unlocked -> keeps gov AND sets considered!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(ChangeGovernmentAction(government_type="GOVERNMENT_MERCHANT_REPUBLIC")) + "\nend)()")
    r2 = parse_action_output("change_government", "\n".join(printed))
    assert r2.ok and "gov_considered:GOVERNMENT_CLASSICAL_REPUBLIC" in r2.message
    assert not any(k == "REQ_GOV" for k, _ in calls)
    assert ("CONSIDERED", "true") in calls

    # Case 3: parse_blocker_probe_wire marks UNIT_NEEDS_ORDERS as non-blocking!
    probe = parse_blocker_probe_wire(
        "__VIC6_BLOCKERS_BEGIN__\n"
        "CAN_END|0\n"
        "TURN_READY|1\n"
        "STATE_BLOCKER|ENDTURN_BLOCKING_CONSIDER_GOVERNMENT_CHANGE|0|FirstEndTurnBlocking\n"
        "STATE_BLOCKER|UNIT_NEEDS_ORDERS|10|40,13\n"
        "__VIC6_BLOCKERS_END__\n"
    )
    by_type = {b.blocker_type: b for b in probe.blockers}
    assert by_type["ENDTURN_BLOCKING_CONSIDER_GOVERNMENT_CHANGE"].is_end_turn_blocking is True
    assert by_type["UNIT_NEEDS_ORDERS"].is_end_turn_blocking is False


def test_turbo_batch_execution_and_game_over_outcome(tmp_path: Path) -> None:
    """Verify LiveFireTunerBridge.execute_batch runs multiple actions in 1 TCP call and records outcomes."""
    from vic6.bridge.live_bridge import parse_game_over_wire
    from vic6.eval.telemetry import TurnTelemetryLogger

    session = _make_session_with_blockers()
    with FakeFireTunerServer(session) as srv:
        client = FireTunerClient(host="127.0.0.1", port=srv.port)
        bridge = LiveFireTunerBridge(client)
        bridge.connect()
        try:
            batch = [
                SetTechAction(tech_type="TECH_CURRENCY"),
                SetCivicAction(civic_type="CIVIC_FEUDALISM"),
                CitySetProductionAction(city_id=1, item_kind="BUILDING", item_type="BUILDING_MONUMENT"),
            ]
            res = bridge.execute_batch(batch)
            assert len(res) == 3
            assert all(r.ok for r in res)

            # Run a full turbo turn over TCP!
            runner = TurnRunner(bridge, turbo=True)
            summaries = runner.run_turns(max_turns=2)
            assert len(summaries) == 2
            assert all(s.ended_turn for s in summaries)
        finally:
            bridge.close()

    # Game-over wire parsing & match_outcome.json writing
    go_win = parse_game_over_wire("__VIC6_GAMEOVER__|1|1|VICTORY|235\n")
    assert go_win.is_over is True and go_win.won is True and go_win.turn == 235
    go_loss = parse_game_over_wire("__VIC6_GAMEOVER__|1|0|DEFEAT_ELIMINATED|84\n")
    assert go_loss.is_over is True and go_loss.won is False and go_loss.victory_type == "DEFEAT_ELIMINATED"

    logger = TurnTelemetryLogger(tmp_path / "run_1" / "turn_trace.jsonl", run_id="run_1")
    out_path = logger.record_outcome(
        won=True,
        victory_type="VICTORY",
        final_turn=235,
        civ_type="CIVILIZATION_ROME",
        leader_type="LEADER_TRAJAN",
    )
    assert out_path.exists()
    assert '"won": true' in out_path.read_text(encoding="utf-8")


def test_live_diag_probe_modal_popups_and_git_plumbing_upload(tmp_path: Path) -> None:
    """Verify diagnostic Lua probe, SecretSocietyPopup/LeaderScene closing, and zero-conflict git live-diag push."""
    import json
    import subprocess

    import lupa.lua51 as lupa

    from vic6.domain.actions import DismissPopupAction
    from vic6.eval.diag_reporter import (
        build_live_diag_lua,
        parse_live_diag_wire,
        push_diag_to_git_branch,
    )

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end, GetCurrentGameTurn = function() return 15 end }
        InterfaceModeTypes = { SELECTION = 1, CINEMATIC = 2 }
        UI = {
            IsProcessingMessages = function() return false end,
            CanEndTurn = function() return false end,
            GetInterfaceMode = function() return 2 end,
            SetInterfaceMode = function(m) _rec("IFACE", m) end,
        }
        EndTurnBlockingTypes = { NO_ENDTURN_BLOCKING = 0 }
        NotificationManager = {
            GetFirstEndTurnBlocking = function() return 0 end,
            GetAllEndTurnBlocking = function() return {} end,
            GetList = function() return {} end,
        }
        PlayerManager = { GetAliveIDs = function() return {0, 1} end }
        DiplomacyManager = {
            FindOpenSessionID = function(_, oid) return oid == 1 and 99 or -1 end,
            AddResponse = function(sid, _, r) _rec("DIPLO_RESP", tostring(sid) .. ":" .. r) end,
            CloseSession = function(sid) _rec("DIPLO_CLOSE", sid) end,
        }
        ContextPtr = {
            LookUpControl = function(_, path)
                if path == "/InGame/SecretSocietyPopup" then
                    return { IsHidden = function() return false end, SetHide = function(_, v) _rec("HIDE", path .. ":" .. tostring(v)) end }
                end
                if path == "/InGame/SecretSocietyPopup/OkButton" then
                    return { DoLeftClick = function() _rec("CLICK", path) end }
                end
                if path == "/InGame/LeaderScene" then
                    return { IsHidden = function() return false end, SetHide = function(_, v) _rec("HIDE", path .. ":" .. tostring(v)) end }
                end
                return nil
            end,
        }
        Players = {
            [0] = {
                IsTurnActiveComplete = function() return false end,
                GetUnits = function() return { Members = function() return function() return nil end end } end,
            },
        }
        """
    )

    # 1. Live diagnostic Lua detects SecretSocietyPopup + LeaderScene + CINEMATIC mode + diplo session!
    lua.execute(build_live_diag_lua())
    diag = parse_live_diag_wire("\n".join(printed))
    assert diag["meta"]["turn"] == 15
    assert diag["meta"]["interface_mode"] == "CINEMATIC"
    assert diag["meta"]["is_turn_active_complete"] == "false"
    assert "SecretSocietyPopup" in diag["visible_popups"]
    assert "LeaderScene" in diag["visible_popups"]
    assert diag["open_diplo_sessions"] == [{"session_id": "99", "other_player_id": "1"}]

    # 2. Closing SecretSocietyPopup clicks OkButton; closing LeaderScene closes DiplomacyManager session 99!
    printed.clear()
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="CINEMATIC_POPUP:SecretSocietyPopup")) + "\nend)()")
    lua.execute("(function()\n" + compile_action_lua(DismissPopupAction(popup_name="CINEMATIC_POPUP:LeaderScene")) + "\nend)()")
    assert ("CLICK", "/InGame/SecretSocietyPopup/OkButton") in calls
    assert ("DIPLO_CLOSE", "99") in calls

    # 3. Git plumbing upload pushes to origin/live-diag WITHOUT touching main or working tree!
    remote_dir = tmp_path / "remote.git"
    local_dir = tmp_path / "local"
    subprocess.run(["git", "init", "--bare", str(remote_dir)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(local_dir)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(local_dir), "config", "user.email", "test@vic6.local"], check=True)
    subprocess.run(["git", "-C", str(local_dir), "config", "user.name", "vic6"], check=True)
    subprocess.run(["git", "-C", str(local_dir), "remote", "add", "origin", str(remote_dir)], check=True)
    (local_dir / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(local_dir), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(local_dir), "commit", "-m", "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(local_dir), "push", "-u", "origin", "main"], check=True, capture_output=True)
    head_before = subprocess.check_output(["git", "-C", str(local_dir), "rev-parse", "HEAD"], text=True).strip()

    ok1, msg1 = push_diag_to_git_branch(
        {"run_id": "run_test", "turn": 15, "reason": "TURN_ADVANCE_STALL", "live_diag": diag},
        repo_dir=local_dir,
    )
    assert ok1, msg1
    ok2, msg2 = push_diag_to_git_branch(
        {"run_id": "run_test", "turn": 16, "reason": "TURN_ADVANCE_STALL", "live_diag": diag},
        repo_dir=local_dir,
    )
    assert ok2, msg2

    # main HEAD & working tree are 100% untouched!
    head_after = subprocess.check_output(["git", "-C", str(local_dir), "rev-parse", "HEAD"], text=True).strip()
    status_after = subprocess.check_output(["git", "-C", str(local_dir), "status", "--porcelain"], text=True).strip()
    assert head_before == head_after
    assert status_after == ""

    # Remote live-diag has latest_diag.json (T16) and linear 2-commit history!
    latest_raw = subprocess.check_output(
        ["git", "--git-dir", str(remote_dir), "show", "refs/heads/live-diag:latest_diag.json"],
        text=True,
    )
    assert json.loads(latest_raw)["turn"] == 16
    rev_cnt = subprocess.check_output(
        ["git", "--git-dir", str(remote_dir), "rev-list", "--count", "refs/heads/live-diag"],
        text=True,
    ).strip()
    assert rev_cnt == "2"


def test_t109_all_city_states_at_war_no_endturn_blocking_and_envoy_dismiss() -> None:
    """Reproduce T109 live stall: all city-states at war -> firstBt=NO_ENDTURN_BLOCKING while GetAll has GIVE_INFLUENCE_TOKEN."""
    from importlib import resources

    import lupa.lua51 as lupa

    from vic6.bridge.live_bridge import parse_blocker_probe_wire
    from vic6.domain.actions import EndTurnAction, SendEnvoyAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end, GetCurrentGameTurn = function() return 109 end }
        ActionTypes = { ACTION_ENDTURN = 999 }
        PlayerOperations = { GIVE_INFLUENCE_TOKEN = 77, PARAM_PLAYER_ONE = "P1" }
        EndTurnBlockingTypes = {
            NO_ENDTURN_BLOCKING = 0,
            ENDTURN_BLOCKING_UNITS = 1,
            ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS = 2,
            ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN = 5,
        }
        _firstBlk = 0
        _allBlk = { 5, 1 }
        UI = {
            CanEndTurn = function() return true end,
            RequestAction = function(a) _rec("ACTION", a) end,
            RequestPlayerOperation = function(_, op, p) _rec("PLAYER_OP", tostring(op) .. ":" .. tostring(p.P1)) end,
        }
        NotificationManager = {
            GetFirstEndTurnBlocking = function() return _firstBlk end,
            GetAllEndTurnBlocking = function() return _allBlk end,
            GetList = function() return {} end,
            FindEndTurnBlocking = function(bt, _)
                if bt == 5 then return { GetID = function() return 888 end } end
                return nil
            end,
            Dismiss = function(_, nid) _rec("DISMISS", nid) end,
        }
        PlayerManager = {
            GetAliveMinorIDs = function() return { 10, 11, 12 } end,
            GetAliveMajorIDs = function() return { 0, 1 } end,
        }
        Players = {
            [0] = {
                IsTurnActiveComplete = function() return true end,
                GetInfluence = function()
                    return {
                        CanGiveTokensToPlayer = function(_, _cid) return false end,
                    }
                end,
                GetCities = function() return { Members = function() return function() return nil end end } end,
                GetUnits = function() return { Members = function() return function() return nil end end } end,
            },
        }
        """
    )

    # 1. blocker_probe.lua sees firstBt == NO_ENDTURN_BLOCKING -> can_end_turn=True, 0 stale blockers!
    probe_lua = (
        resources.files("vic6.bridge.lua").joinpath("blocker_probe.lua").read_text(encoding="utf-8")
    )
    lua.execute(probe_lua)
    probe = parse_blocker_probe_wire("\n".join(printed))
    assert probe.can_end_turn is True
    assert probe.blockers == ()

    # 2. EndTurnAction trusts firstBt == NO_ENDTURN_BLOCKING and presses ACTION_ENDTURN!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(EndTurnAction()) + "\nend)()")
    assert parse_action_output("end_turn", "\n".join(printed)).ok
    assert ("ACTION", "999") in calls

    # 3. SendEnvoyAction with 0 eligible city-states dismisses notification & does NOT send to targetCS=0!
    printed.clear()
    calls.clear()
    lua.execute("(function()\n" + compile_action_lua(SendEnvoyAction(city_state_player_id=0, count=1)) + "\nend)()")
    envoy_res = parse_action_output("send_envoy", "\n".join(printed))
    assert envoy_res.ok and envoy_res.message == "envoy_none_eligible"
    assert ("DISMISS", "888") in calls
    assert not any(k == "PLAYER_OP" for k, _ in calls)

    # 4. If firstBt is ACTUALLY GIVE_INFLUENCE_TOKEN (5), EndTurnAction MUST still block!
    printed.clear()
    calls.clear()
    lua.execute("_firstBlk = 5")
    lua.execute("(function()\n" + compile_action_lua(EndTurnAction()) + "\nend)()")
    blocked = parse_action_output("end_turn", "\n".join(printed))
    assert not blocked.ok and "BLOCKED" in blocked.message
    assert ("ACTION", "999") not in calls


def test_t55_world_congress_intro_and_load_screen_auto_click() -> None:
    """Verify T55 WorldCongressIntro detection/Continue click and LoadScreen ActivateButton auto-click."""
    from importlib import resources

    import lupa.lua51 as lupa

    from vic6.bridge.live_bridge import build_load_screen_dismiss_lua, parse_blocker_probe_wire
    from vic6.domain.actions import DismissPopupAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end, GetCurrentGameTurn = function() return 55 end }
        InterfaceModeTypes = { SELECTION = 0, CINEMATIC = 1 }
        UI = {
            CanEndTurn = function() return true end,
            SetInterfaceMode = function(m) _rec("IFACE", m) end,
        }
        Events = { StopAllCameraAnimations = function() _rec("STOP_CAM", "1") end }
        LuaEvents = { WorldCongressIntro_Close = function() _rec("WC_INTRO_EVT", "1") end }
        EndTurnBlockingTypes = { NO_ENDTURN_BLOCKING = 0 }
        NotificationManager = {
            GetFirstEndTurnBlocking = function() return 0 end,
            GetAllEndTurnBlocking = function() return {} end,
            GetList = function() return {} end,
        }
        local wcHidden = false
        local continueBtn = {
            GetID = function() return "Continue" end,
            IsHidden = function() return false end,
            DoLeftClick = function() wcHidden = true; _rec("CLICK", "Continue") end,
        }
        local footer = {
            GetID = function() return "Footer" end,
            IsHidden = function() return false end,
            GetChildren = function() return { continueBtn } end,
        }
        local wcPanel = {
            IsHidden = function() return wcHidden end,
            SetHide = function(_, v) wcHidden = v; _rec("HIDE", tostring(v)) end,
            GetChildren = function() return { footer } end,
        }
        ContextPtr = {
            LookUpControl = function(_, path)
                if path == "/InGame/WorldCongressIntro" then return wcPanel end
                return nil
            end,
        }
        Players = {
            [0] = {
                IsTurnActiveComplete = function() return false end,
                GetCities = function() return { Members = function() return function() return nil end end } end,
                GetUnits = function() return { Members = function() return function() return nil end end } end,
            },
        }
        """
    )

    # 1. blocker_probe.lua detects WorldCongressIntro as CINEMATIC_POPUP!
    probe_lua = (
        resources.files("vic6.bridge.lua").joinpath("blocker_probe.lua").read_text(encoding="utf-8")
    )
    lua.execute(probe_lua)
    probe = parse_blocker_probe_wire("\n".join(printed))
    assert any(b.blocker_type == "CINEMATIC_POPUP" and b.message == "WorldCongressIntro" for b in probe.blockers)

    # 2. DismissPopupAction finds deeply nested Continue button, clicks it, fires event, resets mode!
    printed.clear()
    calls.clear()
    lua.execute(
        "(function()\n"
        + compile_action_lua(DismissPopupAction(popup_name="CINEMATIC_POPUP:WorldCongressIntro"))
        + "\nend)()"
    )
    assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert ("CLICK", "Continue") in calls
    assert ("WC_INTRO_EVT", "1") in calls
    assert ("IFACE", "0") in calls

    # 3. LoadScreen auto-click: hidden during map gen -> WAITING; visible when ready -> CLICKED!
    ls_lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    ls_out: list[str] = []
    ls_clicks: list[str] = []
    ls_lua.globals().print = lambda *args: ls_out.append("\t".join(str(a) for a in args))
    ls_lua.globals()._clicked = lambda: ls_clicks.append("BEGIN_GAME")
    ls_lua.execute(
        """
        _btnHidden = true
        Controls = {
            ActivateButton = {
                IsHidden = function() return _btnHidden end,
                IsDisabled = function() return false end,
                DoLeftClick = function() _clicked() end,
            },
        }
        """
    )
    dismiss_code = build_load_screen_dismiss_lua()
    ls_lua.execute("(function()\n" + dismiss_code + "\nend)()")
    assert "__VIC6_LOADSCREEN__|WAITING" in "\n".join(ls_out)
    assert ls_clicks == []

    ls_out.clear()
    ls_lua.execute("_btnHidden = false")
    ls_lua.execute("(function()\n" + dismiss_code + "\nend)()")
    assert "__VIC6_LOADSCREEN__|CLICKED" in "\n".join(ls_out)
    assert ls_clicks == ["BEGIN_GAME"]


def test_t38_production_dedup_strict_filters_and_escalation() -> None:
    """Reproduce T38 Ha Noi production loop: dedup 3 prod blockers, skip built/MustPurchase, rotate escalation."""
    import lupa.lua51 as lupa

    from vic6.bridge.blocker_resolver import plan_blocker_resolutions
    from vic6.bridge.live_bridge import BlockerProbeResult, TurnBlocker
    from vic6.domain.actions import ActionResult, CitySetProductionAction
    from vic6.domain.hex_grid import HexCoord
    from vic6.domain.state import CityState, EmpirePrivateState, GameState
    from vic6.rules.civ_profiles import resolve_civ_profile

    state = GameState(
        turn=38,
        game_speed="GAMESPEED_ONLINE",
        map_width=20,
        map_height=12,
        empire=EmpirePrivateState(
            player_id=0,
            civ_type="CIVILIZATION_VIETNAM",
            leader_type="LEADER_BA_TRIEU",
        ),
        my_cities=(
            CityState(
                city_id=65536,
                owner_id=0,
                name="LOC_CITY_HA_NOI",
                coord=HexCoord(x=6, y=6),
                is_capital=True,
                population=4,
            ),
        ),
    )
    profile = resolve_civ_profile("CIVILIZATION_VIETNAM", "LEADER_BA_TRIEU")

    # 1. Three overlapping production blockers (NOTIF id=240, ENDTURN_BLOCKING=0, CHOOSE_PRODUCTION=65536)
    #    MUST collapse to ONE single CitySetProductionAction for city_id=65536!
    probe = BlockerProbeResult(
        can_end_turn=False,
        turn_ready=True,
        blockers=(
            TurnBlocker(
                source="NOTIF",
                blocker_type="NOTIFICATION_CHOOSE_CITY_PRODUCTION",
                entity_id=240,
                is_end_turn_blocking=True,
                message="생산 품목 선택",
            ),
            TurnBlocker(
                source="STATE_BLOCKER",
                blocker_type="ENDTURN_BLOCKING_PRODUCTION",
                entity_id=0,
                is_end_turn_blocking=True,
                message="FirstEndTurnBlocking",
            ),
            TurnBlocker(
                source="STATE_BLOCKER",
                blocker_type="CHOOSE_PRODUCTION",
                entity_id=65536,
                is_end_turn_blocking=True,
                message="LOC_CITY_HA_NOI",
            ),
        ),
    )
    resolutions = plan_blocker_resolutions(probe, state, profile)
    assert len(resolutions) == 1
    assert isinstance(resolutions[0], CitySetProductionAction)
    assert resolutions[0].city_id == 65536

    # 2. CitySetProductionAction skips already-built Monument & MustPurchase buildings,
    #    passes PARAM_INSERT_MODE + PARAM_MILITARY_FORMATION_TYPE consistently, and queues UNIT_BUILDER!
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    req_params: list[dict[str, object]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec_req = lambda ins, form, uhash: req_params.append(
        {"ins": ins, "form": form, "uhash": uhash}
    )
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        CityOperationTypes = {
            BUILD = 1,
            PARAM_UNIT_TYPE = "U",
            PARAM_BUILDING_TYPE = "B",
            PARAM_DISTRICT_TYPE = "D",
            PARAM_PROJECT_TYPE = "P",
            PARAM_INSERT_MODE = "INS",
            VALUE_EXCLUSIVE = 77,
            PARAM_MILITARY_FORMATION_TYPE = "FORM",
            PARAM_X = "X",
            PARAM_Y = "Y",
        }
        MilitaryFormationTypes = { STANDARD_MILITARY_FORMATION = 0 }
        GameInfo = {
            Buildings = setmetatable({
                BUILDING_MONUMENT = { Index = 1, Hash = 101, BuildingType = "BUILDING_MONUMENT", IsWonder = false },
                BUILDING_CATHEDRAL = { Index = 2, Hash = 102, BuildingType = "BUILDING_CATHEDRAL", IsWonder = false, MustPurchase = true },
            }, { __call = function() return function() return nil end end }),
            Units = setmetatable({
                UNIT_BUILDER = { Index = 10, Hash = 201, UnitType = "UNIT_BUILDER", CanTrain = true },
            }, { __call = function() return function() return nil end end }),
            Projects = setmetatable({}, { __call = function() return function() return nil end end }),
        }
        local bq = {
            GetSize = function() return 0 end,
            GetCurrentProductionTypeHash = function() return 0 end,
            CanProduce = function(_, h, _) return h == 101 or h == 102 or h == 201 end,
        }
        local bldgs = {
            HasBuilding = function(_, idx) return idx == 1 end, -- Monument already built!
            IsPillaged = function() return false end,
        }
        local city = {
            GetID = function() return 65536 end,
            GetBuildQueue = function() return bq end,
            GetBuildings = function() return bldgs end,
        }
        CityManager = {
            GetCity = function(_, cid) return cid == 65536 and city or nil end,
            CanStartOperation = function(_, _, p)
                -- Matches official Firaxis ProductionPanel.lua BuildUnit: VALUE_EXCLUSIVE only (no FORM)!
                return p.U == 201 and p.INS == 77 and p.FORM == nil
            end,
            RequestOperation = function(_, _, p) _rec_req(p.INS, p.FORM, p.U) end,
        }
        """
    )
    lua.execute(
        "(function()\n"
        + compile_action_lua(
            CitySetProductionAction(city_id=65536, item_kind="BUILDING", item_type="BUILDING_MONUMENT")
        )
        + "\nend)()"
    )
    res = parse_action_output("city_set_production", "\n".join(printed))
    assert res.ok and "UNIT_BUILDER" in res.message and ":q0" in res.message
    assert req_params == [{"ins": 77, "form": None, "uhash": 201}]

    # 3. TurnRunner production escalation rotates to UNIT_BUILDER -> UNIT_SCOUT if Pass 1 fails to clear!
    class _StuckProdBridge:
        def __init__(self) -> None:
            self.items: list[str] = []

        def capture_state(self) -> GameState:
            return state

        def probe_blockers(self) -> BlockerProbeResult:
            if "UNIT_SCOUT" in self.items:
                return BlockerProbeResult(can_end_turn=True, turn_ready=True, blockers=())
            return probe

        def execute(self, action: object) -> ActionResult:
            if isinstance(action, CitySetProductionAction):
                self.items.append(action.item_type)
            return ActionResult(ok=True, action_kind=getattr(action, "kind", ""), message="ok", state_changed=True)

    class _EmptyPlanner:
        def plan_turn(self, s: GameState, p: object) -> list[object]:
            return []

    sb = _StuckProdBridge()
    runner = TurnRunner(sb, planner=_EmptyPlanner(), blocker_settle_s=0.0)  # type: ignore[arg-type]
    summary = runner.step_turn()
    assert summary.ended_turn is True
    assert sb.items == ["UNIT_SETTLER", "UNIT_BUILDER", "UNIT_SCOUT"]


def test_t50_world_congress_results_and_numeric_blocking_hash_dismiss() -> None:
    """Reproduce T50 stall: NOTIFICATION_WORLD_CONGRESS_RESULTS (id=334) + BLOCKING_-138271579."""
    import lupa.lua51 as lupa

    from vic6.bridge.blocker_resolver import plan_blocker_resolutions
    from vic6.bridge.live_bridge import BlockerProbeResult, TurnBlocker
    from vic6.domain.actions import DismissPopupAction
    from vic6.domain.state import EmpirePrivateState, GameState
    from vic6.rules.civ_profiles import resolve_civ_profile

    state = GameState(
        turn=50,
        game_speed="GAMESPEED_ONLINE",
        map_width=20,
        map_height=12,
        empire=EmpirePrivateState(player_id=0),
    )
    profile = resolve_civ_profile("CIVILIZATION_NUBIA", "LEADER_AMANITORE")
    probe = BlockerProbeResult(
        can_end_turn=False,
        turn_ready=False,
        blockers=(
            TurnBlocker(
                source="NOTIF",
                blocker_type="NOTIFICATION_WORLD_CONGRESS_RESULTS",
                entity_id=334,
                is_end_turn_blocking=True,
                message="LOC_NOTIFICATION_WORLD_CONGRESS_RESULTS_MESSAGE",
            ),
            TurnBlocker(
                source="STATE_BLOCKER",
                blocker_type="BLOCKING_-138271579",
                entity_id=0,
                is_end_turn_blocking=True,
                message="FirstEndTurnBlocking",
            ),
        ),
    )
    actions = plan_blocker_resolutions(probe, state, profile)
    assert any(isinstance(a, DismissPopupAction) and a.popup_name == "WORLD_CONGRESS_RESULTS:334" for a in actions)
    assert any(isinstance(a, DismissPopupAction) and a.popup_name == "BLOCKING_-138271579" for a in actions)

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = {
            GetLocalPlayer = function() return 0 end,
            GetWorldCongress = function() return { IsInSession = function() return false end } end,
        }
        InterfaceModeTypes = { SELECTION = 0 }
        PlayerOperations = { WORLD_CONGRESS_LOOKED_AT_RESULTS = 91 }
        EndTurnBlockingTypes = { NO_ENDTURN_BLOCKING = 0 }
        UI = {
            RequestPlayerOperation = function(_, op, _) _rec("OP", op) end,
            SetInterfaceMode = function(m) _rec("IFACE", m) end,
        }
        local n334 = {
            GetID = function() return 334 end,
            IsDismissed = function() return false end,
            GetTypeName = function() return "NOTIFICATION_WORLD_CONGRESS_RESULTS" end,
            GetEndTurnBlocking = function() return -138271579 end,
        }
        NotificationManager = {
            GetList = function() return { 334 } end,
            Find = function(_, nid) return nid == 334 and n334 or nil end,
            FindEndTurnBlocking = function(bt, _) return bt == -138271579 and n334 or nil end,
            Dismiss = function(_, nid) _rec("DISMISS", nid) end,
        }
        """
    )

    # 1. WORLD_CONGRESS_RESULTS:334 dismisses notification 334 & calls WORLD_CONGRESS_LOOKED_AT_RESULTS!
    lua.execute(
        "(function()\n"
        + compile_action_lua(DismissPopupAction(popup_name="WORLD_CONGRESS_RESULTS:334"))
        + "\nend)()"
    )
    assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert ("DISMISS", "334") in calls
    assert ("OP", "91") in calls

    # 2. Generic BLOCKING_-138271579 ALSO parses signed hash -138271579 and dismisses notification 334!
    printed.clear()
    calls.clear()
    lua.execute(
        "(function()\n"
        + compile_action_lua(DismissPopupAction(popup_name="BLOCKING_-138271579"))
        + "\nend)()"
    )
    assert parse_action_output("dismiss_popup", "\n".join(printed)).ok
    assert ("DISMISS", "334") in calls


def test_t21_leader_scene_hide_and_popup_queue_restore() -> None:
    """T21 regression: closing delegation / LeaderScene / DIPLO_SESSION must call HideLeaderScreen & re-enable popup queue."""
    import lupa

    from vic6.domain.actions import DismissPopupAction, SendDelegationAction

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    calls: list[tuple[str, str]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))
    lua.globals()._rec = lambda tag, val: calls.append((str(tag), str(val)))
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        Players = {
            [0] = {
                GetDiplomacy = function()
                    return { IsDiplomaticActionValid = function() return true end }
                end,
            },
        }
        PlayerManager = { GetAliveIDs = function() return { 0, 1 } end }
        DiplomacyManager = {
            FindOpenSessionID = function(_, other) return other == 1 and 7 or -1 end,
            RequestSession = function(_, other, kind) _rec("REQ", tostring(other) .. ":" .. tostring(kind)) end,
            AddResponse = function(sid, _, resp) _rec("RESP", tostring(sid) .. ":" .. tostring(resp)) end,
            CloseSession = function(sid) _rec("CLOSE_SID", sid) end,
        }
        Events = { HideLeaderScreen = function() _rec("EVENT", "HideLeaderScreen") end }
        LuaEvents = {
            DiploScene_SceneClosed = function() _rec("LUA", "DiploScene_SceneClosed") end,
            DiplomacyActionView_ShowIngameUI = function() _rec("LUA", "ShowIngameUI") end,
            DiploBasePopup_HideUI = function(v) _rec("LUA", "HideUI:" .. tostring(v)) end,
        }
        UIManager = {
            DisablePopupQueue = function(_, flag) _rec("QUEUE", tostring(flag)) end,
            DequeuePopup = function(_, _) end,
        }
        UI = { PlaySound = function(s) _rec("SND", s) end }
        ContextPtr = {
            LookUpControl = function(_, path)
                if path == "/InGame/DiplomacyActionView/CloseButton" then
                    return { IsHidden = function() return false end, DoLeftClick = function() _rec("CLICK", "CloseButton") end }
                end
                return { SetHide = function(_, v) _rec("HIDE", path .. ":" .. tostring(v)) end }
            end,
        }
        """
    )

    for act in (
        SendDelegationAction(target_player_id=1),
        DismissPopupAction(popup_name="DIPLO_SESSION:7:1"),
        DismissPopupAction(popup_name="CINEMATIC_POPUP:LeaderScene"),
    ):
        printed.clear()
        calls.clear()
        lua.execute("(function()\n" + compile_action_lua(act) + "\nend)()")
        assert parse_action_output(act.kind, "\n".join(printed)).ok
        assert ("EVENT", "HideLeaderScreen") in calls
        assert ("LUA", "DiploScene_SceneClosed") in calls
        assert ("LUA", "ShowIngameUI") in calls
        assert ("QUEUE", "False") in calls or ("QUEUE", "false") in calls


def test_t41_krakow_water_mill_and_unit_build_params() -> None:
    """T41 Krakow regression: BUILD must check CanProduce(hash,true)+(false,true), respect river, and omit PARAM_MILITARY_FORMATION_TYPE."""
    import lupa

    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    printed: list[str] = []
    req_params: list[dict[str, object]] = []
    lua.globals().print = lambda *args: printed.append("\t".join(str(a) for a in args))

    def _capture(p: object) -> None:
        d: dict[str, object] = {}
        if p is not None:
            for k, v in p.items():  # type: ignore[attr-defined]
                d[str(k)] = v
        req_params.append(d)

    lua.globals()._cap = _capture
    lua.execute(
        """
        Game = { GetLocalPlayer = function() return 0 end }
        MilitaryFormationTypes = { STANDARD_MILITARY_FORMATION = 0 }
        CityOperationTypes = {
            BUILD = 1,
            PARAM_UNIT_TYPE = "U",
            PARAM_BUILDING_TYPE = "B",
            PARAM_DISTRICT_TYPE = "D",
            PARAM_PROJECT_TYPE = "P",
            PARAM_INSERT_MODE = "IM",
            VALUE_EXCLUSIVE = 1,
            PARAM_MILITARY_FORMATION_TYPE = "MF",
        }
        GameInfo = {
            Buildings = {
                BUILDING_MONUMENT = { Index = 1, Hash = 101, BuildingType = "BUILDING_MONUMENT", MustPurchase = false },
                BUILDING_WATER_MILL = { Index = 2, Hash = 102, BuildingType = "BUILDING_WATER_MILL", MustPurchase = false, RequiresAdjacentRiver = true },
            },
            Units = {
                UNIT_BUILDER = { Index = 10, Hash = 201, UnitType = "UNIT_BUILDER", CanTrain = true },
                UNIT_SCOUT = { Index = 11, Hash = 202, UnitType = "UNIT_SCOUT", CanTrain = true },
            },
            Districts = {},
            Projects = {},
        }
        setmetatable(GameInfo.Buildings, { __call = function() return function() return nil end end })
        setmetatable(GameInfo.Units, { __call = function() return function() return nil end end })
        setmetatable(GameInfo.Projects, { __call = function() return function() return nil end end })
        Map = {
            GetPlot = function(_, _) return { IsRiver = function() return false end } end,
        }
        local bq = {
            GetSize = function() return 0 end,
            GetCurrentProductionTypeHash = function() return 0 end,
            -- Trap from T41: CanProduce(102, false) returns true, but CanProduce(102, true) is false!
            CanProduce = function(_, h, bVis)
                if h == 102 then return not bVis end
                return h == 201 or h == 202
            end,
        }
        local krakow = {
            GetID = function() return 65536 end,
            GetX = function() return 10 end,
            GetY = function() return 10 end,
            GetBuildQueue = function() return bq end,
            GetBuildings = function()
                return { HasBuilding = function(_, idx) return idx == 1 end, IsPillaged = function() return false end }
            end,
        }
        CityManager = {
            GetCity = function(_, cid) return cid == 65536 and krakow or nil end,
            -- Reject if bogus PARAM_MILITARY_FORMATION_TYPE is passed on BUILD!
            CanStartOperation = function(_, _, p)
                if p.MF ~= nil then return false end
                return p.U == 201 or p.U == 202
            end,
            RequestOperation = function(_, _, p) _cap(p) end,
        }
        """
    )

    # Requesting already-built Monument must skip Water Mill (no river / CanProduce(true)==false) and build UNIT_BUILDER cleanly!
    lua.execute(
        "(function()\n"
        + compile_action_lua(
            CitySetProductionAction(city_id=65536, item_kind="BUILDING", item_type="BUILDING_MONUMENT")
        )
        + "\nend)()"
    )
    res = parse_action_output("city_set_production", "\n".join(printed))
    assert res.ok and "UNIT_BUILDER" in res.message
    assert len(req_params) == 1
    assert req_params[0].get("U") == 201
    assert "MF" not in req_params[0]

