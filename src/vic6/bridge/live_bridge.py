"""Live FireTuner bidirectional bridge (`TurnBridge`) and Dry-Run Advisor wrapper."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from vic6.bridge.action_compiler import compile_action_lua, parse_action_output
from vic6.bridge.parser import WireParseError, parse_snapshot_wire
from vic6.bridge.ports import StateSource
from vic6.bridge.tuner_client import FireTunerClient
from vic6.domain.actions import Action, ActionResult
from vic6.domain.state import GameState, TileState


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
                    is_end_turn_blocking=(parts[1] != "UNIT_NEEDS_ORDERS"),
                )
            )

    return BlockerProbeResult(can_end_turn=can_end, blockers=tuple(blockers), turn_ready=turn_ready)


@dataclass(frozen=True, slots=True)
class GameOverStatus:
    """Detected match completion status from live Civ 6 InGame context."""

    is_over: bool
    won: bool | None = None
    victory_type: str = ""
    turn: int = 0


def parse_game_over_wire(raw_output: str) -> GameOverStatus:
    """Parse `__VIC6_GAMEOVER__|<over>|<won>|<victory_type>|<turn>`."""
    for line in raw_output.splitlines():
        s = line.strip()
        if s.startswith("__VIC6_GAMEOVER__|"):
            parts = s.split("|", 4)
            is_over = len(parts) > 1 and parts[1] == "1"
            won_raw = parts[2] if len(parts) > 2 else ""
            won: bool | None = True if won_raw == "1" else (False if won_raw == "0" else None)
            vtype = parts[3] if len(parts) > 3 else ""
            turn = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
            return GameOverStatus(is_over=is_over, won=won, victory_type=vtype, turn=turn)
    return GameOverStatus(is_over=False)


_GAME_OVER_PROBE_LUA = (
    "local localID = Game.GetLocalPlayer()\n"
    "local pPlayer = Players and Players[localID] or nil\n"
    "local turn = (Game.GetCurrentGameTurn and Game.GetCurrentGameTurn()) or 0\n"
    "local isOver = 0\n"
    "local won = ''\n"
    "local vType = ''\n"
    "if pPlayer ~= nil and pPlayer.IsAlive ~= nil and not pPlayer:IsAlive() then\n"
    "  isOver = 1; won = '0'; vType = 'DEFEAT_ELIMINATED'\n"
    "end\n"
    "if isOver == 0 and Game.GetWinningTeam ~= nil then\n"
    "  local okW, winTeam = pcall(Game.GetWinningTeam)\n"
    "  if okW and winTeam ~= nil and winTeam >= 0 then\n"
    "    isOver = 1\n"
    "    local myTeam = pPlayer and pPlayer.GetTeam and pPlayer:GetTeam() or -2\n"
    "    won = (winTeam == myTeam) and '1' or '0'\n"
    "    vType = (won == '1') and 'VICTORY' or 'DEFEAT_RIVAL_VICTORY'\n"
    "  end\n"
    "end\n"
    "if isOver == 0 and ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
    "  local okE, ctrl = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/EndGameMenu')\n"
    "  if okE and ctrl ~= nil and ctrl.IsHidden ~= nil then\n"
    "    local okH, hidden = pcall(ctrl.IsHidden, ctrl)\n"
    "    if okH and hidden == false then\n"
    "      isOver = 1; vType = 'ENDGAME_MENU'\n"
    "    end\n"
    "  end\n"
    "end\n"
    "print('__VIC6_GAMEOVER__|' .. tostring(isOver) .. '|' .. won .. '|' .. vType .. '|' .. tostring(turn))\n"
)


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


def build_load_screen_dismiss_lua() -> str:
    """Build Lua 5.1 snippet that auto-clicks Civ 6's Leader Loading Screen `ActivateButton`."""
    return (
        "local function _is_ready_btn(b)\n"
        "  if b == nil or b.DoLeftClick == nil then return false, false end\n"
        "  local hid = false\n"
        "  if b.IsHidden ~= nil then\n"
        "    local okH, h = pcall(b.IsHidden, b)\n"
        "    if okH and h == true then hid = true end\n"
        "  end\n"
        "  local dis = false\n"
        "  if b.IsDisabled ~= nil then\n"
        "    local okD, d = pcall(b.IsDisabled, b)\n"
        "    if okD and d == true then dis = true end\n"
        "  end\n"
        "  return true, (not hid and not dis)\n"
        "end\n"
        "local foundBtn = false\n"
        "local clicked = false\n"
        "local btnNames = {'ActivateButton', 'StartButton', 'BeginGameButton', 'StartGameButton', 'ContinueButton'}\n"
        "local btnSet = {}\n"
        "for i = 1, #btnNames do btnSet[btnNames[i]] = true end\n"
        "-- 1. Direct Controls table inside LoadScreen Lua state\n"
        "if Controls ~= nil then\n"
        "  for i = 1, #btnNames do\n"
        "    local b = Controls[btnNames[i]]\n"
        "    local exists, ready = _is_ready_btn(b)\n"
        "    if exists then\n"
        "      foundBtn = true\n"
        "      if ready then\n"
        "        pcall(b.DoLeftClick, b)\n"
        "        clicked = true\n"
        "        break\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "end\n"
        "-- 2. Cross-context LookUpControl paths (works from Main State / FrontEnd / InGame)\n"
        "if not clicked and ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
        "  local rootPaths = {'/LoadScreen', '/FrontEnd/LoadScreen'}\n"
        "  for r = 1, #rootPaths do\n"
        "    local okR, root = pcall(ContextPtr.LookUpControl, ContextPtr, rootPaths[r])\n"
        "    if okR and root ~= nil then\n"
        "      local rootHid = false\n"
        "      if root.IsHidden ~= nil then\n"
        "        local okRH, rh = pcall(root.IsHidden, root)\n"
        "        if okRH and rh == true then rootHid = true end\n"
        "      end\n"
        "      if not rootHid then\n"
        "        for i = 1, #btnNames do\n"
        "          local okB, b = pcall(ContextPtr.LookUpControl, ContextPtr, rootPaths[r] .. '/' .. btnNames[i])\n"
        "          if okB and b ~= nil then\n"
        "            local exists, ready = _is_ready_btn(b)\n"
        "            if exists then\n"
        "              foundBtn = true\n"
        "              if ready then\n"
        "                pcall(b.DoLeftClick, b)\n"
        "                clicked = true\n"
        "                break\n"
        "              end\n"
        "            end\n"
        "          end\n"
        "        end\n"
        "        if not clicked and root.GetChildren ~= nil then\n"
        "          local function walk(node, depth)\n"
        "            if depth > 6 or node == nil or node.GetChildren == nil then return false end\n"
        "            local okCh, ch = pcall(node.GetChildren, node)\n"
        "            if not okCh or ch == nil then return false end\n"
        "            for _, child in ipairs(ch) do\n"
        "              local okId, cid = pcall(child.GetID, child)\n"
        "              if okId and cid ~= nil and btnSet[cid] then\n"
        "                local exists, ready = _is_ready_btn(child)\n"
        "                if exists then\n"
        "                  foundBtn = true\n"
        "                  if ready then\n"
        "                    pcall(child.DoLeftClick, child)\n"
        "                    return true\n"
        "                  end\n"
        "                end\n"
        "              end\n"
        "              if walk(child, depth + 1) then return true end\n"
        "            end\n"
        "            return false\n"
        "          end\n"
        "          if walk(root, 1) then clicked = true end\n"
        "        end\n"
        "      end\n"
        "    end\n"
        "    if clicked then break end\n"
        "  end\n"
        "end\n"
        "-- 3. Fallback callback inside LoadScreen.lua if m_isLoadComplete is true\n"
        "if not clicked and m_isLoadComplete == true and OnActivateButtonClicked ~= nil then\n"
        "  pcall(OnActivateButtonClicked)\n"
        "  clicked = true\n"
        "end\n"
        "if clicked then\n"
        "  print('__VIC6_LOADSCREEN__|CLICKED')\n"
        "elseif foundBtn then\n"
        "  print('__VIC6_LOADSCREEN__|WAITING')\n"
        "else\n"
        "  print('__VIC6_LOADSCREEN__|NONE')\n"
        "end\n"
    )


class LiveFireTunerBridge:
    """Production `TurnBridge` speaking directly to Civilization VI over TCP 4318."""

    def __init__(self, client: FireTunerClient | None = None, *, enable_delta: bool = True) -> None:
        self.client = client if client is not None else FireTunerClient()
        self._snapshot_lua = _load_lua("snapshot_query.lua")
        self._blocker_lua = _load_lua("blocker_probe.lua")
        self._gameinfo_lua = _load_lua("gameinfo_sync.lua")
        self._enable_delta = enable_delta
        self._tile_cache: dict[tuple[int, int], TileState] | None = None
        self._cache_session_key: tuple[int, int, int, str, str] | None = None
        self._last_snapshot_turn: int = -1

    def reset_snapshot_cache(self) -> None:
        """Force the next `capture_state()` call to request a full tile snapshot."""
        self._tile_cache = None
        self._cache_session_key = None
        self._last_snapshot_turn = -1

    def connect(self) -> None:
        self.reset_snapshot_cache()
        self.client.connect()

    def close(self) -> None:
        self.reset_snapshot_cache()
        self.client.close()

    def capture_state(self, *, force_full: bool = False) -> GameState:
        """Capture FoW-verified GameState in a single InGame Lua round-trip (Delta-accelerated)."""
        use_delta = self._enable_delta and not force_full and self._tile_cache is not None
        prefix = "__VIC6_DELTA_MODE = true\n" if use_delta else "__VIC6_DELTA_MODE = false\n"
        raw = self.client.eval_lua(prefix + self._snapshot_lua, state_name="InGame")
        state = parse_snapshot_wire(raw, base_tiles=self._tile_cache if use_delta else None)

        session_key = (
            state.empire.player_id,
            state.map_width,
            state.map_height,
            state.empire.civ_type,
            state.empire.leader_type,
        )
        if (
            self._cache_session_key is not None
            and (session_key != self._cache_session_key or state.turn < self._last_snapshot_turn)
            and use_delta
        ):
            # Defensive full refresh if match switched unexpectedly between captures.
            self.reset_snapshot_cache()
            return self.capture_state(force_full=True)

        self._tile_cache = dict(state.tiles)
        self._cache_session_key = session_key
        self._last_snapshot_turn = state.turn
        return state

    def probe_blockers(self) -> BlockerProbeResult:
        """Check `UI.CanEndTurn()` and enumerate every active end-turn blocker."""
        raw = self.client.eval_lua(self._blocker_lua, state_name="InGame")
        return parse_blocker_probe_wire(raw)

    def check_game_over(self) -> GameOverStatus:
        """Check if the match has concluded (victory, defeat, or EndGameMenu visible)."""
        raw = self.client.eval_lua(_GAME_OVER_PROBE_LUA, state_name="InGame")
        return parse_game_over_wire(raw)

    def get_current_turn(self, *, timeout: float | None = None) -> int:
        """Ultra-fast (~2ms) turn-number read to avoid full-map scans while AI civs move."""
        raw = self.client.eval_lua(
            "print('__VIC6_TURN__|' .. tostring((Game and Game.GetCurrentGameTurn and Game.GetCurrentGameTurn()) or -1))\n",
            state_name="InGame",
            timeout=timeout,
        )
        for line in raw.splitlines():
            s = line.strip()
            if s.startswith("__VIC6_TURN__|"):
                val = s.split("|", 1)[1].strip()
                if val.lstrip("-").isdigit():
                    return int(val)
        return -1

    def capture_diagnostics(self) -> dict[str, object]:
        """Capture full UI/popup/interface-mode/blocker/unit diagnostics for live stall debugging."""
        from vic6.eval.diag_reporter import build_live_diag_lua, parse_live_diag_wire

        raw = self.client.eval_lua(build_live_diag_lua(), state_name="InGame")
        return parse_live_diag_wire(raw)

    def restart_game(self) -> bool:
        """Trigger Civ 6 official `Network.RestartGame()` to start a fresh match."""
        self.reset_snapshot_cache()
        lua_code = (
            "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
            "  local okE, ctrl = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/EndGameMenu')\n"
            "  if okE and ctrl ~= nil and ctrl.SetHide ~= nil then pcall(ctrl.SetHide, ctrl, true) end\n"
            "end\n"
            "if Network ~= nil and Network.RestartGame ~= nil then\n"
            "  pcall(Network.RestartGame)\n"
            "  print('__VIC6_RESTART__|OK')\n"
            "else\n"
            "  print('__VIC6_RESTART__|UNAVAILABLE')\n"
            "end\n"
        )
        raw = self.client.eval_lua(lua_code, state_name="InGame")
        return "__VIC6_RESTART__|OK" in raw

    def try_dismiss_load_screen(self) -> str:
        """Auto-click Civ 6's LoadScreen `ActivateButton` via Lua ONLY if a LoadScreen/FrontEnd state is exposed."""
        try:
            states = self.client.refresh_states()
        except Exception:
            states = dict(self.client.lua_states)
        state_names = list(states.values())
        candidates: list[str] = []
        # Never probe InGame/Main State here (InGame hangs while FrontEnd LoadScreen is modal!).
        for name in state_names:
            low = name.lower()
            if ("loadscreen" in low or low == "frontend") and name not in candidates:
                candidates.append(name)
        if not candidates:
            return "NONE"

        load_lua = build_load_screen_dismiss_lua()
        saw_waiting = False
        for sname in candidates:
            try:
                raw = self.client.eval_lua(load_lua, state_name=sname, timeout=2.5)
            except Exception:
                continue
            if "__VIC6_LOADSCREEN__|CLICKED" in raw:
                return "CLICKED"
            if "__VIC6_LOADSCREEN__|WAITING" in raw:
                saw_waiting = True
        return "WAITING" if saw_waiting else "NONE"

    def sync_gameinfo(self) -> LiveGameInfoSnapshot:
        """Fetch exact Full-DLC metadata from the live running Civ 6 database."""
        raw = self.client.eval_lua(self._gameinfo_lua, state_name="InGame")
        return parse_gameinfo_sync_wire(raw)

    @staticmethod
    def _needs_leader_cleanup(action: Action) -> bool:
        if action.kind in ("send_delegation", "propose_deal", "declare_war", "make_peace"):
            return True
        if action.kind == "dismiss_popup":
            pname = str(getattr(action, "popup_name", ""))
            return pname.startswith("DIPLO_SESSION:") or any(
                tag in pname for tag in ("LeaderScene", "DiplomacyActionView", "DiplomacyDealView")
            )
        return False

    def clear_stuck_leader_scene(self) -> None:
        """Cleanly close open diplomacy sessions FIRST, then call DiplomacyActionView.Close().

        Ordering `CloseSession` before `DiplomacyActionView.Close()` prevents Firaxis's
        `OnDiplomacySessionClosed` handler from re-opening `OVERVIEW_MODE` on the left panel,
        and never invokes `LeaderScene`'s internal `UninitializeView()` out of order (which
        triggers a DX12 0x0 access violation).
        """
        import contextlib
        import time

        # 1. Close open DiplomacyManager sessions first
        with contextlib.suppress(Exception):
            self.client.eval_lua(
                "local localID = Game.GetLocalPlayer()\n"
                "if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil then\n"
                "  local idFn = PlayerManager.GetAliveIDs or PlayerManager.GetAliveMajorIDs\n"
                "  local okM, ids = false, nil\n"
                "  if idFn ~= nil then okM, ids = pcall(idFn) end\n"
                "  if okM and ids ~= nil then\n"
                "    for _, oid in ipairs(ids) do\n"
                "      if oid ~= localID then\n"
                "        local okS, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, oid)\n"
                "        if okS and sid ~= nil and sid >= 0 then\n"
                "          pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
                "          pcall(DiplomacyManager.CloseSession, sid)\n"
                "        end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "print('__VIC6_LEADER_CLEAN__|SESS')\n",
                state_name="InGame",
                timeout=3.0,
            )
        time.sleep(0.05)

        # 2. Close DiplomacyActionView via Firaxis's official Close()
        states = set(self.client.lua_states.values())
        if "DiplomacyActionView" in states:
            with contextlib.suppress(Exception):
                self.client.eval_lua(
                    "if ms_bIsViewInitialized and Close ~= nil then pcall(Close) end\n"
                    "print('__VIC6_LEADER_CLEAN__|DAV')\n",
                    state_name="DiplomacyActionView",
                    timeout=3.0,
                )

        # 3. Restore InGame UI & popup queue safely (no raw DequeuePopup on LeaderScene!)
        with contextlib.suppress(Exception):
            self.client.eval_lua(
                "if Events ~= nil and Events.HideLeaderScreen ~= nil then pcall(Events.HideLeaderScreen) end\n"
                "if Events ~= nil and Events.StopAllCameraAnimations ~= nil then pcall(Events.StopAllCameraAnimations) end\n"
                "if LuaEvents ~= nil and LuaEvents.DiploScene_SceneClosed ~= nil then pcall(LuaEvents.DiploScene_SceneClosed) end\n"
                "if LuaEvents ~= nil and LuaEvents.DiplomacyActionView_ShowIngameUI ~= nil then pcall(LuaEvents.DiplomacyActionView_ShowIngameUI) end\n"
                "if LuaEvents ~= nil and LuaEvents.DiploBasePopup_HideUI ~= nil then pcall(LuaEvents.DiploBasePopup_HideUI, false) end\n"
                "if UIManager ~= nil and UIManager.DisablePopupQueue ~= nil then pcall(UIManager.DisablePopupQueue, UIManager, false) end\n"
                "if UI ~= nil and InterfaceModeTypes ~= nil and UI.SetInterfaceMode ~= nil then\n"
                "  pcall(UI.SetInterfaceMode, InterfaceModeTypes.SELECTION)\n"
                "end\n"
                "if UI ~= nil and UI.PlaySound ~= nil then\n"
                "  pcall(UI.PlaySound, 'Stop_Leader_Speech')\n"
                "  pcall(UI.PlaySound, 'Stop_Leader_Music')\n"
                "  pcall(UI.PlaySound, 'Exit_Leader_Screen')\n"
                "end\n"
                "print('__VIC6_LEADER_CLEAN__|IG')\n",
                state_name="InGame",
                timeout=3.0,
            )

    def execute(self, action: Action) -> ActionResult:
        """Compile and execute one strictly UI-legal Action in Civ 6's `InGame` context."""
        lua_code = compile_action_lua(action)
        raw = self.client.eval_lua(lua_code, state_name="InGame")
        res = parse_action_output(action.kind, raw)
        if self._needs_leader_cleanup(action):
            import time

            time.sleep(0.25)
            self.clear_stuck_leader_scene()
        return res

    def execute_batch(self, actions: list[Action], *, chunk_size: int = 12) -> list[ActionResult]:
        """Execute multiple UI-legal Actions in chunked single-roundtrip Lua batches (Turbo mode).

        Each action runs inside an isolated `pcall(function() ... end)` so an early `return` or
        individual Lua error cannot abort sibling actions or hit Lua 5.1's 200-local limit.
        """
        if not actions:
            return []
        if len(actions) == 1:
            return [self.execute(actions[0])]

        results: list[ActionResult] = []
        needs_cleanup = False
        for start_idx in range(0, len(actions), max(1, chunk_size)):
            chunk = actions[start_idx : start_idx + max(1, chunk_size)]
            parts: list[str] = []
            for local_i, act in enumerate(chunk):
                if self._needs_leader_cleanup(act):
                    needs_cleanup = True
                snippet = compile_action_lua(act)
                parts.append(
                    f"print('__VIC6_B_START__|{local_i}')\n"
                    f"local _ok_{local_i}, _err_{local_i} = pcall(function()\n"
                    f"{snippet}\n"
                    "end)\n"
                    f"if not _ok_{local_i} then print('__VIC6_ACT__|ERR|' .. tostring(_err_{local_i})) end\n"
                    f"print('__VIC6_B_END__|{local_i}')\n"
                )
            raw = self.client.eval_lua("\n".join(parts), state_name="InGame")
            # Split captured output by per-item markers and parse each ActionResult.
            buckets: dict[int, list[str]] = {i: [] for i in range(len(chunk))}
            cur_i: int | None = None
            for line in raw.splitlines():
                s = line.strip()
                if s.startswith("__VIC6_B_START__|"):
                    cur_i = int(s.split("|", 1)[1])
                    continue
                if s.startswith("__VIC6_B_END__|"):
                    cur_i = None
                    continue
                if cur_i is not None and cur_i in buckets:
                    buckets[cur_i].append(s)
            for local_i, act in enumerate(chunk):
                results.append(parse_action_output(act.kind, "\n".join(buckets[local_i])))
        if needs_cleanup:
            import time

            time.sleep(0.25)
            self.clear_stuck_leader_scene()
        return results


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
