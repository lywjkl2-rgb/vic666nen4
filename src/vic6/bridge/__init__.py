"""Bridge package: FireTuner TCP 4318 client, Lua compilers, blocker resolver, and Win11 helper."""

from vic6.bridge.action_compiler import compile_action_lua, parse_action_output
from vic6.bridge.blocker_resolver import plan_blocker_resolutions, resolve_single_blocker
from vic6.bridge.fow_guard import FogOfWarViolationError, validate_fow_integrity
from vic6.bridge.live_bridge import (
    BlockerProbeResult,
    DryRunAdvisorBridge,
    LiveFireTunerBridge,
    LiveGameInfoSnapshot,
    TurnBlocker,
    parse_blocker_probe_wire,
    parse_gameinfo_sync_wire,
)
from vic6.bridge.parser import WireParseError, parse_snapshot_wire
from vic6.bridge.ports import ActionExecutor, StateSource, TurnBridge
from vic6.bridge.tuner_client import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    TAG_COMMAND,
    TAG_HANDSHAKE,
    FireTunerClient,
    FireTunerConnectionError,
    FireTunerError,
    FireTunerLuaError,
    FireTunerStateNotFoundError,
    encode_frame,
)
from vic6.bridge.win11_setup import (
    TunerConfigStatus,
    candidate_appoptions_paths,
    enable_tuner_in_file,
    inspect_tuner_config,
    is_wsl,
    probe_tuner_port,
)

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "TAG_COMMAND",
    "TAG_HANDSHAKE",
    "ActionExecutor",
    "BlockerProbeResult",
    "DryRunAdvisorBridge",
    "FireTunerClient",
    "FireTunerConnectionError",
    "FireTunerError",
    "FireTunerLuaError",
    "FireTunerStateNotFoundError",
    "FogOfWarViolationError",
    "LiveFireTunerBridge",
    "LiveGameInfoSnapshot",
    "StateSource",
    "TunerConfigStatus",
    "TurnBlocker",
    "TurnBridge",
    "WireParseError",
    "candidate_appoptions_paths",
    "compile_action_lua",
    "enable_tuner_in_file",
    "encode_frame",
    "inspect_tuner_config",
    "is_wsl",
    "parse_action_output",
    "parse_blocker_probe_wire",
    "parse_gameinfo_sync_wire",
    "parse_snapshot_wire",
    "plan_blocker_resolutions",
    "probe_tuner_port",
    "resolve_single_blocker",
    "validate_fow_integrity",
]
