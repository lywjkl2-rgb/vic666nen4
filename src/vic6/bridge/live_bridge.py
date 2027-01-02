"""Live FireTuner bidirectional bridge (`TurnBridge`) and Dry-Run Advisor wrapper."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from vic6.bridge.action_compiler import compile_action_lua, parse_action_output
from vic6.bridge.parser import WireParseError, parse_snapshot_wire
from vic6.bridge.ports import StateSource
from vic6.bridge.tuner_client import FireTunerClient
from vic6.domain.actions import Action, ActionResult
from vic6.domain.state import GameState


@dataclass(frozen=True, slots=True)
class TurnBlocker:
    """One active end-turn blocker discovered by `blocker_probe.lua`."""

    source: str          # "NOTIF" or "STATE_BLOCKER"
    blocker_type: str    # e.g., CHOOSE_PRODUCTION, CHOOSE_TECH, UNIT_NEEDS_ORDERS, NOTIFICATION_*
    entity_id: int       # Notification ID, City ID, or Unit ID
    message: str
    is_end_turn_blocking: bool = True


@dataclass(frozen=True, slots=True)
class BlockerProbeResult:
    can_end_turn: bool
    blockers: tuple[TurnBlocker, ...]
    turn_ready: bool = True


@dataclass(frozen=True, slots=True)
class LiveGameInfoSnapshot:
    local_civ_type: str
    local_leader_type: str
    tech_costs: dict[str, float]
    civic_costs: dict[str, float]
    district_costs: dict[str, float]


def _load_lua(filename: str) -> str:
    return resources.files("vic6.bridge.lua").joinpath(filename).read_text(encoding="utf-8")


def parse_blocker_probe_wire(raw_output: str) -> BlockerProbeResult:
    """Parse `__VIC6_BLOCKERS_BEGIN__ ... __VIC6_BLOCKERS_END__` output."""
    lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
    try:
        start = lines.index("__VIC6_BLOCKERS_BEGIN__")
        end = lines.index("__VIC6_BLOCKERS_END__", start + 1)
    except ValueError as exc:
        raise WireParseError("Missing __VIC6_BLOCKERS_BEGIN__ / __VIC6_BLOCKERS_END__") from exc

    can_end = False
    turn_ready = True
    blockers: list[TurnBlocker] = []
    for line in lines[start + 1 : end]:
        parts = line.split("|", 4)
        tag = parts[0]
        if tag == "CAN_END" and len(parts) >= 2:
            can_end = parts[1] == "1"
        elif tag == "TURN_READY" and len(parts) >= 2:
            turn_ready = parts[1] == "1"
        elif tag == "NOTIF" and len(parts) >= 5:
            blockers.append(
                TurnBlocker(
                    source="NOTIF",
                    entity_id=int(parts[1]),
                    blocker_type=parts[2] or "NOTIFICATION_UNKNOWN",
                    is_end_turn_blocking=(parts[3] == "1"),
                    message=parts[4],
                )
            )
        elif tag == "STATE_BLOCKER" and len(parts) >= 4:
            blockers.append(
                TurnBlocker(
                    source="STATE_BLOCKER",
                    blocker_type=parts[1],
                    entity_id=int(parts[2]),
                    message=parts[3],
                    is_end_turn_blocking=True,
                )
            )

    return BlockerProbeResult(can_end_turn=can_end, blockers=tuple(blockers), turn_ready=turn_ready)


def parse_gameinfo_sync_wire(raw_output: str) -> LiveGameInfoSnapshot:
    """Parse `__VIC6_GAMEINFO_BEGIN__ ... __VIC6_GAMEINFO_END__` output."""
    lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
    try:
        start = lines.index("__VIC6_GAMEINFO_BEGIN__")
        end = lines.index("__VIC6_GAMEINFO_END__", start + 1)
    except ValueError as exc:
        raise WireParseError("Missing __VIC6_GAMEINFO_BEGIN__ / __VIC6_GAMEINFO_END__") from exc

    civ_type = "CIVILIZATION_GENERIC"
    leader_type = "LEADER_GENERIC"
    tech_costs: dict[str, float] = {}
    civic_costs: dict[str, float] = {}
    district_costs: dict[str, float] = {}

    for line in lines[start + 1 : end]:
        parts = line.split("|")
        tag = parts[0]
        if tag == "LOCAL" and len(parts) >= 3:
            civ_type, leader_type = parts[1], parts[2]
        elif tag == "TECH" and len(parts) >= 4:
            tech_costs[parts[2]] = float(parts[3])
        elif tag == "CIVIC" and len(parts) >= 4:
            civic_costs[parts[2]] = float(parts[3])
        elif tag == "DISTRICT" and len(parts) >= 4:
            district_costs[parts[2]] = float(parts[3])

    return LiveGameInfoSnapshot(
        local_civ_type=civ_type,
        local_leader_type=leader_type,
        tech_costs=tech_costs,
        civic_costs=civic_costs,
        district_costs=district_costs,
    )


class LiveFireTunerBridge:
    """Production `TurnBridge` speaking directly to Civilization VI over TCP 4318."""

    def __init__(self, client: FireTunerClient | None = None) -> None:
        self.client = client if client is not None else FireTunerClient()
        self._snapshot_lua = _load_lua("snapshot_query.lua")
        self._blocker_lua = _load_lua("blocker_probe.lua")
        self._gameinfo_lua = _load_lua("gameinfo_sync.lua")

    def connect(self) -> None:
        self.client.connect()

    def close(self) -> None:
        self.client.close()

    def capture_state(self) -> GameState:
        """Capture FoW-verified GameState in a single InGame Lua round-trip."""
        raw = self.client.eval_lua(self._snapshot_lua, state_name="InGame")
        return parse_snapshot_wire(raw)

    def probe_blockers(self) -> BlockerProbeResult:
        """Check `UI.CanEndTurn()` and enumerate every active end-turn blocker."""
        raw = self.client.eval_lua(self._blocker_lua, state_name="InGame")
        return parse_blocker_probe_wire(raw)

    def sync_gameinfo(self) -> LiveGameInfoSnapshot:
        """Fetch exact Full-DLC metadata from the live running Civ 6 database."""
        raw = self.client.eval_lua(self._gameinfo_lua, state_name="InGame")
        return parse_gameinfo_sync_wire(raw)

    def execute(self, action: Action) -> ActionResult:
        """Compile and execute one strictly UI-legal Action in Civ 6's `InGame` context."""
        lua_code = compile_action_lua(action)
        raw = self.client.eval_lua(lua_code, state_name="InGame")
        return parse_action_output(action.kind, raw)


class DryRunAdvisorBridge:
    """Read-only `TurnBridge` for Stockfish Advisor / Analysis mode (never mutates the game)."""

    def __init__(self, source: StateSource) -> None:
        self._source = source
        self.recorded_recommendations: list[Action] = []

    def capture_state(self) -> GameState:
        return self._source.capture_state()

    def execute(self, action: Action) -> ActionResult:
        self.recorded_recommendations.append(action)
        return ActionResult(
            ok=True,
            action_kind=action.kind,
            message="DRY_RUN_ADVISOR (no game mutation)",
            state_changed=False,
        )
