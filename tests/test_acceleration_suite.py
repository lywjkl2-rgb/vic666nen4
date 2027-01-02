"""Tests for Experiment Acceleration Suite:
- #6 Vic6AutoStart pure-UI Civ 6 LoadScreen mod (XML, Lua 5.1 runtime hook, installer CLI)
- #4 FireTuner Delta Map Snapshot (95%+ wire reduction, lossless merge, new-match reset)
- #5 Live Keyframe persistence (`keyframes.jsonl`) & 1-second offline `vic6 replay-bench`
"""

from __future__ import annotations

import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

import lupa.lua51 as lua51
from click.testing import CliRunner

from vic6.bridge.autostart_mod import (
    MOD_ID,
    build_modinfo_xml,
    inspect_autostart_mod,
    install_autostart_mod,
    patch_loadscreen_lua,
    uninstall_autostart_mod,
)
from vic6.bridge.live_bridge import _load_lua
from vic6.bridge.parser import parse_snapshot_wire
from vic6.cli import main as cli_main
from vic6.domain.state import TileVisibility
from vic6.eval.evaluator import HeuristicPositionEvaluator
from vic6.eval.live_replay_bench import run_replay_benchmark, save_replay_report
from vic6.eval.telemetry import (
    TurnTelemetryLogger,
    deserialize_game_state,
    load_keyframes_jsonl,
    serialize_game_state,
)
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6LuaSource,
    FakeCiv6World,
    FakePlayer,
    FakePlot,
    FakeUnit,
)


def test_vic6_autostart_modinfo_xml_and_fairness() -> None:
    xml_str = build_modinfo_xml()
    root = ET.fromstring(xml_str)
    assert root.tag == "Mod"
    assert root.attrib["id"] == MOD_ID
    props = root.find("Properties")
    assert props is not None
    affects = props.find("AffectsSavedGames")
    assert affects is not None and affects.text == "0"
    fe = root.find("FrontEndActions/ImportFiles/File")
    ig = root.find("InGameActions/ImportFiles/File")
    assert fe is not None and fe.text == "UI/LoadScreen.lua"
    assert ig is not None and ig.text == "UI/LoadScreen.lua"


def test_vic6_autostart_lua_hook_executes_exactly_once_per_match_in_lua51() -> None:
    base_loadscreen = """
    _G.activate_calls = 0
    _G.is_multiplayer = false
    _G.is_worldbuilder = false
    m_isResyncLoad = false
    local _done_listeners = {}
    local _ready_listeners = {}
    Events = {
        LoadGameViewStateDone = { Add = function(fn) _done_listeners[#_done_listeners + 1] = fn end },
        LoadScreenContentReady = { Add = function(fn) _ready_listeners[#_ready_listeners + 1] = fn end },
    }
    GameConfiguration = {
        IsAnyMultiplayer = function() return _G.is_multiplayer end,
        IsWorldBuilderEditor = function(self) return _G.is_worldbuilder end,
    }
    ContextPtr = { SetShowHandler = function(self, fn) _G._show_handler = fn end }
    function OnActivateButtonClicked()
        _G.activate_calls = _G.activate_calls + 1
    end
    function OnShow() end
    function OnLoadGameViewStateDone()
        if _G.is_multiplayer then
            OnActivateButtonClicked()
        end
    end
    Events.LoadGameViewStateDone.Add(OnLoadGameViewStateDone)
    function _fire_ready()
        for i = 1, #_ready_listeners do _ready_listeners[i]() end
    end
    function _fire_done()
        for i = 1, #_done_listeners do _done_listeners[i]() end
    end
    """
    patched = patch_loadscreen_lua(base_loadscreen)
    # Idempotency check
    assert patch_loadscreen_lua(patched) == patched

    lua = lua51.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(patched)

    # Match 1 (Single-player): fires once!
    lua.execute("_fire_ready(); _fire_done()")
    assert lua.eval("_G.activate_calls") == 1

    # Duplicate LoadGameViewStateDone in same load must NOT double-click
    lua.execute("_fire_done()")
    assert lua.eval("_G.activate_calls") == 1

    # Match 2 (Simulated Network.RestartGame() -> OnShow + LoadScreenContentReady -> LoadGameViewStateDone)
    lua.execute("_G._show_handler(); _fire_ready(); _fire_done()")
    assert lua.eval("_G.activate_calls") == 2

    # Multiplayer match: vanilla already clicks once, hook must NOT click a second time!
    lua.execute("_G.is_multiplayer = true; _G._show_handler(); _fire_ready(); _fire_done()")
    assert lua.eval("_G.activate_calls") == 3

    # WorldBuilder: hook must NOT click!
    lua.execute("_G.is_multiplayer = false; _G.is_worldbuilder = true; _G._show_handler(); _fire_ready(); _fire_done()")
    assert lua.eval("_G.activate_calls") == 3


def test_vic6_autostart_installer_and_cli(tmp_path: Path) -> None:
    civ6_dir = tmp_path / "SteamCiv6"
    src_ls = civ6_dir / "Base" / "Assets" / "UI" / "FrontEnd" / "LoadScreen.lua"
    src_ls.parent.mkdir(parents=True)
    src_ls.write_text("function OnActivateButtonClicked() end\n", encoding="utf-8")

    user_data = tmp_path / "Civ6UserData"
    mods_dir = user_data / "Mods"
    mods_dir.mkdir(parents=True)

    # Create mock Civ 6 Mods.sqlite with Vic6AutoStart enabled
    db_path = user_data / "Mods.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE Mods (ModRowId INTEGER PRIMARY KEY, ModId TEXT)")
    conn.execute("CREATE TABLE ModProperties (ModRowId INTEGER, Enabled INTEGER)")
    conn.execute("INSERT INTO Mods VALUES (1, ?)", (MOD_ID,))
    conn.execute("INSERT INTO ModProperties VALUES (1, 1)")
    conn.commit()
    conn.close()

    mod_dir = install_autostart_mod(mods_dir_override=mods_dir, civ6_dir_override=civ6_dir)
    assert (mod_dir / "Vic6AutoStart.modinfo").is_file()
    assert (mod_dir / "UI" / "LoadScreen.lua").is_file()

    st = inspect_autostart_mod(mods_dir_override=mods_dir, civ6_dir_override=civ6_dir)
    assert st.installed is True
    assert st.enabled_in_sqlite is True

    runner = CliRunner()
    res_status = runner.invoke(
        cli_main,
        ["install-autostart-mod", "--status", "--mods-dir", str(mods_dir), "--civ6-dir", str(civ6_dir)],
    )
    assert res_status.exit_code == 0
    assert "활성화됨(OK)" in res_status.output

    assert uninstall_autostart_mod(mods_dir_override=mods_dir) is True
    assert not mod_dir.exists()


def test_vic6_autostart_prefers_documents_mods_over_localappdata_and_cleans_stale(
    tmp_path: Path,
) -> None:
    civ6_dir = tmp_path / "SteamCiv6"
    src_ls = civ6_dir / "Base" / "Assets" / "UI" / "FrontEnd" / "LoadScreen.lua"
    src_ls.parent.mkdir(parents=True)
    src_ls.write_text("function OnActivateButtonClicked() end\n", encoding="utf-8")

    local_appdata = tmp_path / "LocalAppData"
    local_civ = local_appdata / "Firaxis Games" / "Sid Meier's Civilization VI"
    (local_civ / "Mods" / "Vic6AutoStart").mkdir(parents=True)
    (local_civ / "AppOptions.txt").write_text("EnableTuner 1\n", encoding="utf-8")
    (local_civ / "Mods" / "Vic6AutoStart" / "stale.txt").write_text("old", encoding="utf-8")

    userprofile = tmp_path / "UserProfile"
    docs_civ = userprofile / "Documents" / "My Games" / "Sid Meier's Civilization VI"
    (docs_civ / "Saves").mkdir(parents=True)

    env = {"LOCALAPPDATA": str(local_appdata), "USERPROFILE": str(userprofile)}
    installed_dir = install_autostart_mod(civ6_dir_override=civ6_dir, env=env)
    assert installed_dir == docs_civ / "Mods" / "Vic6AutoStart"
    assert (installed_dir / "Vic6AutoStart.modinfo").is_file()
    assert not (local_civ / "Mods" / "Vic6AutoStart").exists()


def test_delta_map_snapshot_cuts_wire_tiles_and_preserves_exact_state() -> None:
    plots: dict[tuple[int, int], FakePlot] = {}
    for y in range(10):
        for x in range(10):
            plots[(x, y)] = FakePlot(
                x,
                y,
                TileVisibility.VISIBLE if (x < 4 and y < 4) else TileVisibility.REVEALED,
                "TERRAIN_PLAINS",
                is_hills=((x + y) % 3 == 0),
                resource="RESOURCE_TEA" if (x, y) in {(1, 1), (2, 1)} else None,
                owner=0 if (x < 3 and y < 3) else -1,
            )

    world = FakeCiv6World(
        turn=10,
        width=10,
        height=10,
        players={0: FakePlayer(0, "CIVILIZATION_ROME", "LEADER_TRAJAN", gold=120.0)},
        plots=plots,
        cities=[FakeCity(1, 0, "Rome", 1, 1, is_capital=True, population=4)],
        units=[FakeUnit(10, 0, "UNIT_WARRIOR", 2, 2, combat=20)],
    )
    src = FakeCiv6LuaSource(world)
    snapshot_lua = _load_lua("snapshot_query.lua")
    lua = lua51.LuaRuntime(unpack_returned_tuples=True)
    # Match Civ 6 Havok Script InGame sandbox where `_G` is nil!
    lua.execute("_G = nil")
    captured: list[str] = []

    def _run_in_same_lua(prefix: str) -> str:
        captured.clear()
        src._inject_civ6_globals(lua)
        lua.execute(
            "for _, r in pairs(GameInfo.Resources) do "
            "if type(r) == 'table' and r.ResourceType == 'RESOURCE_TEA' then "
            "r.ResourceClassType = 'RESOURCECLASS_LUXURY' end end"
        )
        lua.globals()["print"] = lambda *args: captured.append("\t".join(str(a) for a in args))
        lua.execute(prefix + snapshot_lua)
        return "\n".join(captured)

    # 1. Full snapshot on Turn 10 -> DELTA|0 with all 100 TILE lines
    raw1 = _run_in_same_lua("__VIC6_DELTA_MODE = false\n")
    assert "DELTA|0" in raw1
    tile_lines_1 = [ln for ln in raw1.splitlines() if ln.startswith("TILE|")]
    assert len(tile_lines_1) == 100
    state1 = parse_snapshot_wire(raw1)
    assert len(state1.tiles) == 100
    assert state1.empire.monopolies.luxuries["RESOURCE_TEA"].owned_total == 2

    # 2. Advance to Turn 11, mutate ONLY 2 tiles (add improvement on (1,1), flip visibility on (5,5))
    world.turn = 11
    world.plots[(1, 1)].improvement = "IMPROVEMENT_PLANTATION"
    world.plots[(5, 5)].visibility = TileVisibility.VISIBLE
    raw2 = _run_in_same_lua("__VIC6_DELTA_MODE = true\n")
    assert "DELTA|1" in raw2
    tile_lines_2 = [ln for ln in raw2.splitlines() if ln.startswith("TILE|")]
    assert len(tile_lines_2) == 2  # 98% wire reduction!
    state2 = parse_snapshot_wire(raw2, base_tiles=state1.tiles)
    assert len(state2.tiles) == 100
    assert state2.tiles[(1, 1)].improvement == "IMPROVEMENT_PLANTATION"
    assert state2.tiles[(5, 5)].visibility == TileVisibility.VISIBLE
    # Luxury tally must STILL be exact across all 100 tiles!
    assert state2.empire.monopolies.luxuries["RESOURCE_TEA"].owned_improved == 1
    assert state2.empire.monopolies.luxuries["RESOURCE_TEA"].owned_total == 2

    # 3. Reset to Turn 1 (new game) -> auto-falls back to DELTA|0 full snapshot!
    world.turn = 1
    raw3 = _run_in_same_lua("__VIC6_DELTA_MODE = true\n")
    assert "DELTA|0" in raw3
    tile_lines_3 = [ln for ln in raw3.splitlines() if ln.startswith("TILE|")]
    assert len(tile_lines_3) == 100


def test_keyframe_capture_and_offline_replay_benchmark(tmp_path: Path) -> None:
    world = FakeCiv6World(
        turn=15,
        width=10,
        height=10,
        players={0: FakePlayer(0, "CIVILIZATION_KOREA", "LEADER_SEONDEOK", gold=450.0, science_yield=18.0)},
        plots={
            (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", is_hills=True, owner=0),
            (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", owner=0),
            (4, 2): FakePlot(4, 2, TileVisibility.REVEALED, "TERRAIN_GRASS"),
        },
        cities=[FakeCity(1, 0, "Gyeongju", 2, 2, is_capital=True, population=4)],
        units=[FakeUnit(10, 0, "UNIT_SCOUT", 3, 2, combat=10, max_moves=3.0)],
    )
    state = FakeCiv6LuaSource(world).capture_state()
    # Round-trip lossless serialization check
    restored = deserialize_game_state(serialize_game_state(state))
    assert restored.turn == 15
    assert set(restored.tiles.keys()) == set(state.tiles.keys())

    run_dir = tmp_path / "run_live_test"
    logger = TurnTelemetryLogger(run_dir / "turn_trace.jsonl", run_id="run_live_test")
    ev = HeuristicPositionEvaluator().evaluate(
        state, resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
    )
    kf = logger.maybe_record_keyframe(state=state, evaluation=ev)
    assert kf is not None
    assert kf.reason == "CHECKPOINT"
    loaded = load_keyframes_jsonl(logger.keyframes_path)
    assert len(loaded) == 1

    # Run offline replay benchmark across live keyframes + built-in stress scenarios
    summary = run_replay_benchmark(runs_dir=tmp_path, include_builtin=True)
    assert summary.live_keyframes == 1
    assert summary.builtin_scenarios == 5
    assert summary.total_scenarios == 6
    assert summary.total_duration_ms < 2000.0
    assert summary.overall_score_pct >= 80.0

    report_path = tmp_path / "replay_report.json"
    save_replay_report(summary, report_path)
    assert report_path.is_file()

    # Verify CLI invocation
    runner = CliRunner()
    res = runner.invoke(cli_main, ["replay-bench", "--runs-dir", str(tmp_path)])
    assert res.exit_code == 0
    assert "실게임 키프레임 1개" in res.output


def test_stacked_settlers_disperse_via_bfs_and_cap_blocks_spam() -> None:
    from vic6.domain.actions import CityPurchaseAction, UnitMoveAction
    from vic6.domain.hex_grid import HexCoord
    from vic6.domain.state import (
        CityState,
        EmpirePrivateState,
        GameModesConfig,
        GameState,
        TileState,
        UnitState,
    )
    from vic6.engine.civfish_planner import CivFishPlanner

    # Capital at (5,5) with TWO stacked Settlers; water moat blocks (6,5), land path goes via (5,6) -> (5,9)
    tiles: dict[tuple[int, int], TileState] = {}
    for y in range(2, 11):
        for x in range(2, 10):
            is_water = (x == 6 and 4 <= y <= 7) or (x == 7 and 4 <= y <= 7)
            tiles[(x, y)] = TileState(
                coord=HexCoord(x=x, y=y),
                visibility=TileVisibility.VISIBLE,
                terrain="TERRAIN_COAST" if is_water else "TERRAIN_PLAINS",
                is_water=is_water,
                is_fresh_water=(not is_water and y >= 9),
                owner_id=0 if (abs(x - 5) <= 1 and abs(y - 5) <= 1 and not is_water) else None,
            )

    state = GameState(
        turn=40,
        game_speed="GAMESPEED_ONLINE",
        map_width=20,
        map_height=16,
        modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
        empire=EmpirePrivateState(
            player_id=0,
            civ_type="CIVILIZATION_KONGO",
            leader_type="LEADER_MVEMBA",
            treasury_gold=800.0,
            gold_per_turn=30.0,
        ),
        my_cities=(
            CityState(
                city_id=1,
                owner_id=0,
                name="Mbanza Kongo",
                coord=HexCoord(x=5, y=5),
                is_capital=True,
                population=4,
                current_production="BUILDING_MONUMENT",
            ),
        ),
        my_units=(
            UnitState(
                unit_id=101,
                owner_id=0,
                unit_type="UNIT_SETTLER",
                coord=HexCoord(x=5, y=5),
                moves_remaining=2.0,
                max_moves=2.0,
                is_civilian=True,
            ),
            UnitState(
                unit_id=102,
                owner_id=0,
                unit_type="UNIT_SETTLER",
                coord=HexCoord(x=5, y=5),
                moves_remaining=2.0,
                max_moves=2.0,
                is_civilian=True,
            ),
        ),
        tiles=tiles,
    )
    planner = CivFishPlanner()
    actions = planner.plan_turn(state, resolve_civ_profile("CIVILIZATION_KONGO", "LEADER_MVEMBA"))

    # Must NOT buy another Settler when 2 Settlers are already stacked on capital!
    settler_buys = [
        a for a in actions if isinstance(a, CityPurchaseAction) and a.item_type == "UNIT_SETTLER"
    ]
    assert not settler_buys

    # Both stacked Settlers must disperse onto DISTINCT passable land tiles!
    settler_moves = [
        a for a in actions if isinstance(a, UnitMoveAction) and a.unit_id in (101, 102)
    ]
    assert len(settler_moves) == 2
    assert settler_moves[0].target != settler_moves[1].target
    for mv in settler_moves:
        t = state.tile_at(mv.target)
        assert t is not None and not t.is_water


def test_turn_runner_escalates_unstack_when_endturn_blocked_on_soft_units() -> None:
    from vic6.bridge.live_bridge import BlockerProbeResult, TurnBlocker
    from vic6.domain.actions import Action, ActionResult, DismissPopupAction, EndTurnAction
    from vic6.engine.mvp_runner import TurnRunner

    world = FakeCiv6World(
        turn=50,
        width=10,
        height=10,
        players={0: FakePlayer(0, "CIVILIZATION_ROME", "LEADER_TRAJAN", gold=50.0)},
        plots={(2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", owner=0)},
        cities=[FakeCity(1, 0, "Rome", 2, 2, is_capital=True, population=3, current_production="BUILDING_MONUMENT")],
        units=[],
    )
    state = FakeCiv6LuaSource(world).capture_state()

    class _StubStackedBridge:
        def __init__(self) -> None:
            self.unstacked = False
            self.executed: list[str] = []

        def capture_state(self):
            return state

        def probe_blockers(self) -> BlockerProbeResult:
            return BlockerProbeResult(
                can_end_turn=self.unstacked,
                turn_ready=True,
                blockers=(
                    TurnBlocker(
                        source="STATE_BLOCKER",
                        blocker_type="ENDTURN_BLOCKING_UNITS",
                        entity_id=0,
                        message="FirstEndTurnBlocking",
                        is_end_turn_blocking=True,
                    ),
                ),
            )

        def execute(self, action: Action) -> ActionResult:
            if isinstance(action, DismissPopupAction):
                self.executed.append(action.popup_name)
                if action.popup_name == "UNSTACK_UNITS":
                    self.unstacked = True
                return ActionResult(ok=True, action_kind=action.kind, message="OK")
            if isinstance(action, EndTurnAction):
                self.executed.append("END_TURN")
                return ActionResult(
                    ok=self.unstacked,
                    action_kind=action.kind,
                    message="OK" if self.unstacked else "BLOCKED|UI.CanEndTurn() returned false",
                )
            return ActionResult(ok=True, action_kind=action.kind, message="OK")

    bridge = _StubStackedBridge()
    runner = TurnRunner(bridge, turbo=True, blocker_settle_s=0.0)
    summary = runner.step_turn()
    assert summary.ended_turn is True
    assert "UNSTACK_UNITS" in bridge.executed
