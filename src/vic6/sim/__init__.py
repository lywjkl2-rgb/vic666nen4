"""Offline simulators: Lua 5.1 harness, FireTuner TCP server, Combat Arena, and Macro Economy Sim."""

from vic6.sim.combat_arena import (
    ArenaBattleOutcome,
    ArenaBenchmarkReport,
    benchmark_combat_arena,
    build_scenario,
    run_arena_battle,
)
from vic6.sim.endgame_sim import (
    EndgameBenchmarkReport,
    EndgameTrialOutcome,
    benchmark_endgame_finisher,
    run_endgame_trial,
)
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6LuaSource,
    FakeCiv6World,
    FakeLuxuryStatus,
    FakePlayer,
    FakePlot,
    FakeUnit,
    load_snapshot_lua_source,
)
from vic6.sim.fake_tuner_server import (
    FakeFireTunerServer,
    FakeNotification,
    MutableFakeGameSession,
)
from vic6.sim.macro_sim import MacroMilestoneSnapshot, MacroSimResult, simulate_macro_curve

__all__ = [
    "ArenaBattleOutcome",
    "ArenaBenchmarkReport",
    "EndgameBenchmarkReport",
    "EndgameTrialOutcome",
    "FakeCity",
    "FakeCiv6LuaSource",
    "FakeCiv6World",
    "FakeFireTunerServer",
    "FakeLuxuryStatus",
    "FakeNotification",
    "FakePlayer",
    "FakePlot",
    "FakeUnit",
    "MacroMilestoneSnapshot",
    "MacroSimResult",
    "MutableFakeGameSession",
    "benchmark_combat_arena",
    "benchmark_endgame_finisher",
    "build_scenario",
    "load_snapshot_lua_source",
    "run_arena_battle",
    "run_endgame_trial",
    "simulate_macro_curve",
]
