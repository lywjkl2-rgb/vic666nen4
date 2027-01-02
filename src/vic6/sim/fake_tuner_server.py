"""In-process Fake Civ 6 FireTuner TCP server backed by real embedded Lua 5.1 (`lupa`).

Speaks the exact Firaxis binary wire protocol over a real localhost loopback TCP socket:
    [uint32 LE length][int32 LE tag][UTF-8 payload + NUL]
    APP: -> app identity
    LSQ: -> alternating state index / name table (including InGame & GameCore_Tuner)
    CMD:<idx>:<lua> -> executes Lua 5.1 in a mutable FakeCiv6World, streams O\\0 frames,
                       or E\\0 on Lua error.
"""

from __future__ import annotations

import socket
import socketserver
import threading
from dataclasses import dataclass, field
from typing import Any

from vic6.bridge.tuner_client import HEADER_STRUCT, TAG_COMMAND, TAG_HANDSHAKE, encode_frame
from vic6.sim.fake_civ6_lua import FakeCiv6LuaSource, FakeCiv6World


@dataclass
class FakeNotification:
    notif_id: int
    type_name: str
    message: str
    end_turn_blocking: bool = True
    dismissed: bool = False


@dataclass
class MutableFakeGameSession:
    """Mutable wrapper around FakeCiv6World supporting InGame UI operations & turn advance."""

    world: FakeCiv6World
    notifications: list[FakeNotification] = field(default_factory=list)
    executed_ops: list[str] = field(default_factory=list)
    include_ingame_state: bool = True

    def can_end_turn(self) -> bool:
        p0 = self.world.players[self.world.local_player_id]
        if p0.current_tech is None or p0.current_civic is None:
            return False
        for c in self.world.cities:
            if c.owner == self.world.local_player_id and not c.current_production:
                return False
        for u in self.world.units:
            if u.owner == self.world.local_player_id and u.moves_remaining > 0:
                return False
        return all(not (n.end_turn_blocking and not n.dismissed) for n in self.notifications)

    def advance_turn(self) -> None:
        self.world.turn += 1
        for u in self.world.units:
            if u.owner == self.world.local_player_id:
                u.moves_remaining = u.max_moves
        self.executed_ops.append(f"END_TURN->T{self.world.turn}")

    def execute_ingame_lua(self, lua_code: str) -> list[str]:
        """Run arbitrary Lua 5.1 snippet against mutable Civ 6 InGame APIs."""
        from lupa.lua51 import LuaRuntime

        lua: Any = LuaRuntime(unpack_returned_tuples=True)
        captured: list[str] = []

        def py_print(*args: Any) -> None:
            captured.append("\t".join(str(a) for a in args))

        lua.globals().print = py_print

        # Inject standard read-side globals from FakeCiv6LuaSource
        helper = FakeCiv6LuaSource(self.world)
        helper._inject_civ6_globals(lua)

        # Augment GameInfo with named string-key lookup + action-side tables
        self._inject_action_globals(lua)

        lua.execute(lua_code)
        return captured

    def _inject_action_globals(self, lua: Any) -> None:
        world = self.world
        local_id = world.local_player_id
        p0 = world.players[local_id]
        gi = lua.globals().GameInfo

        # Helper to make Civ 6 tables support BOTH numeric index & string-key lookup & iteration
        def make_named_table(
            rows: list[tuple[int, str, str, int]],
        ) -> Any:
            tbl = lua.table()
            seq = lua.table()
            for i, (idx, key_col, name, cost) in enumerate(rows, start=1):
                row = lua.table_from(
                    {"Index": idx, "Hash": idx + 1000, key_col: name, "Cost": cost}
                )
                tbl[idx] = row
                tbl[name] = row
                seq[i] = row
            # Make table callable for `for row in GameInfo.Technologies() do`
            mt = lua.eval(
                "function(s) return { __call = function() local i=0; return function() "
                "i=i+1; return s[i] end end } end"
            )(seq)
            lua.eval("setmetatable")(tbl, mt)
            return tbl

        tech_names = [
            "TECH_ANIMAL_HUSBANDRY",
            "TECH_MINING",
            "TECH_POTTERY",
            "TECH_ARCHERY",
            "TECH_WRITING",
            "TECH_CURRENCY",
            "TECH_APPRENTICESHIP",
            "TECH_ECONOMICS",
            "TECH_ROCKETRY",
        ]
        if p0.current_tech and p0.current_tech not in tech_names:
            tech_names.append(p0.current_tech)
        gi.Technologies = make_named_table(
            [(i, "TechnologyType", n, 50 + i * 25) for i, n in enumerate(tech_names)]
        )

        civic_names = [
            "CIVIC_CODE_OF_LAWS",
            "CIVIC_CRAFTSMANSHIP",
            "CIVIC_FOREIGN_TRADE",
            "CIVIC_EARLY_EMPIRE",
            "CIVIC_STATE_WORKFORCE",
            "CIVIC_POLITICAL_PHILOSOPHY",
            "CIVIC_FEUDALISM",
        ]
        if p0.current_civic and p0.current_civic not in civic_names:
            civic_names.append(p0.current_civic)
        gi.Civics = make_named_table(
            [(i, "CivicType", n, 40 + i * 20) for i, n in enumerate(civic_names)]
        )

        gi.Districts = make_named_table(
            [
                (0, "DistrictType", "DISTRICT_CAMPUS", 54),
                (1, "DistrictType", "DISTRICT_COMMERCIAL_HUB", 54),
                (2, "DistrictType", "DISTRICT_INDUSTRIAL_ZONE", 54),
                (3, "DistrictType", "DISTRICT_GOVERNMENT", 30),
            ]
        )
        gi.Units = make_named_table(
            [
                (0, "UnitType", "UNIT_WARRIOR", 40),
                (1, "UnitType", "UNIT_SCOUT", 30),
                (2, "UnitType", "UNIT_SLINGER", 35),
                (3, "UnitType", "UNIT_SETTLER", 80),
                (4, "UnitType", "UNIT_ARCHER", 60),
                (5, "UnitType", "UNIT_AZTEC_EAGLE_WARRIOR", 65),
                (6, "UnitType", "UNIT_BUILDER", 50),
                (7, "UnitType", "UNIT_TRADER", 40),
            ]
        )
        gi.Buildings = make_named_table(
            [
                (0, "BuildingType", "BUILDING_MONUMENT", 60),
                (1, "BuildingType", "BUILDING_GRANARY", 65),
                (2, "BuildingType", "BUILDING_LIBRARY", 90),
                (3, "BuildingType", "BUILDING_MARKET", 120),
            ]
        )
        gi.Improvements = make_named_table(
            [
                (0, "ImprovementType", "IMPROVEMENT_FARM", 0),
                (1, "ImprovementType", "IMPROVEMENT_MINE", 0),
                (2, "ImprovementType", "IMPROVEMENT_INDUSTRY", 0),
                (3, "ImprovementType", "IMPROVEMENT_CORPORATION", 0),
                (4, "ImprovementType", "IMPROVEMENT_PLANTATION", 0),
                (5, "ImprovementType", "IMPROVEMENT_QUARRY", 0),
                (6, "ImprovementType", "IMPROVEMENT_PASTURE", 0),
                (7, "ImprovementType", "IMPROVEMENT_CAMP", 0),
                (8, "ImprovementType", "IMPROVEMENT_LUMBER_MILL", 0),
                (9, "ImprovementType", "IMPROVEMENT_FISHING_BOATS", 0),
            ]
        )
        gi.Governors = make_named_table(
            [
                (0, "GovernorType", "GOVERNOR_THE_EDUCATOR", 0),
                (1, "GovernorType", "GOVERNOR_THE_RESOURCE_MANAGER", 0),
                (2, "GovernorType", "GOVERNOR_THE_OWL", 0),
                (3, "GovernorType", "GOVERNOR_THE_VOIDSINGER", 0),
                (4, "GovernorType", "GOVERNOR_THE_HERMETIC", 0),
                (5, "GovernorType", "GOVERNOR_THE_SANGUINE", 0),
            ]
        )
        gi.Beliefs = make_named_table(
            [
                (0, "BeliefType", "BELIEF_RELIGIOUS_SETTLEMENTS", 0),
                (1, "BeliefType", "BELIEF_DANCE_OF_THE_AURORA", 0),
            ]
        )
        gi.CommemorationTypes = make_named_table(
            [
                (0, "CommemorationType", "COMMEMORATION_INFRASTRUCTURE", 0),
                (1, "CommemorationType", "COMMEMORATION_SCIENTIFIC", 0),
            ]
        )
        gi.Yields = make_named_table(
            [(0, "YieldType", "YIELD_GOLD", 0), (1, "YieldType", "YIELD_FAITH", 0)]
        )

        # Enum constants
        lua.globals().UnitOperationTypes = lua.table_from(
            {
                "MOVE_TO": 1,
                "RANGE_ATTACK": 2,
                "FORTIFY": 3,
                "HEAL": 4,
                "SKIP_TURN": 5,
                "FOUND_CITY": 6,
                "BUILD_IMPROVEMENT": 7,
                "HARVEST_RESOURCE": 8,
                "REMOVE_FEATURE": 9,
                "PILLAGE": 10,
                "REPAIR": 11,
                "PROJECT_PRODUCTION": 12,
                "SPY_COUNTERSPY": 13,
                "SPY_DISRUPT_ROCKETRY": 14,
                "SPY_STEAL_TECH_BOOST": 15,
                "SPY_SIPHON_FUNDS": 16,
                "SPY_STEAL_GREAT_WORK": 17,
                "PARAM_X": "X",
                "PARAM_Y": "Y",
                "PARAM_IMPROVEMENT_TYPE": "IMP",
            }
        )
        lua.globals().UnitCommandTypes = lua.table_from(
            {"PROMOTE": 1, "UPGRADE": 2, "PARAM_PROMOTION_TYPE": "PROMO"}
        )
        lua.globals().CityOperationTypes = lua.table_from(
            {
                "BUILD": 1,
                "PARAM_UNIT_TYPE": "UNIT",
                "PARAM_BUILDING_TYPE": "BUILDING",
                "PARAM_DISTRICT_TYPE": "DISTRICT",
                "PARAM_PROJECT_TYPE": "PROJECT",
                "PARAM_X": "X",
                "PARAM_Y": "Y",
                "PARAM_INSERT_MODE": "MODE",
                "VALUE_EXCLUSIVE": 1,
            }
        )
        lua.globals().CityCommandTypes = lua.table_from(
            {
                "PURCHASE": 1,
                "PURCHASE_PLOT": 2,
                "RANGE_ATTACK": 3,
                "DESTROY": 4,
                "KEEP_CITY": 5,
                "PARAM_UNIT_TYPE": "UNIT",
                "PARAM_BUILDING_TYPE": "BUILDING",
                "PARAM_DISTRICT_TYPE": "DISTRICT",
                "PARAM_YIELD_TYPE": "YIELD",
                "PARAM_X": "X",
                "PARAM_Y": "Y",
            }
        )
        lua.globals().PlayerOperations = lua.table_from(
            {
                "RESEARCH": 1,
                "PROGRESS_CIVIC": 2,
                "SLOTTING_POLICIES": 3,
                "CHANGE_GOVERNMENT": 4,
                "APPOINT_GOVERNOR": 5,
                "ASSIGN_GOVERNOR": 6,
                "PROMOTE_GOVERNOR": 7,
                "DIPLOMACY_SEND_DELEGATION": 8,
                "GIVE_INFLUENCE_TOKEN": 9,
                "FOUND_PANTHEON": 10,
                "COMMEMORATE": 11,
                "PARAM_TECH_TYPE": "TECH",
                "PARAM_CIVIC_TYPE": "CIVIC",
                "PARAM_GOVERNMENT_TYPE": "GOV",
                "PARAM_GOVERNOR_TYPE": "GOVERNOR",
                "PARAM_GOVERNOR_PROMOTION_TYPE": "GOV_PROMO",
                "PARAM_CITY_DEST": "CITY_DEST",
                "PARAM_PLAYER_ONE": "P1",
                "PARAM_BELIEF_TYPE": "BELIEF",
                "PARAM_COMMEMORATION_TYPE": "COMM",
            }
        )
        lua.globals().ActionTypes = lua.table_from({"ACTION_ENDTURN": 99})

        # UnitManager
        def get_unit(pid: int, uid: int) -> Any:
            for u in world.units:
                if u.owner == int(pid) and u.unit_id == int(uid):
                    return lua.table_from({"_id": u.unit_id})
            return None

        def unit_req_op(u_proxy: Any, op_type: int, params: Any = None) -> None:
            uid = int(u_proxy["_id"])
            u = next(x for x in world.units if x.unit_id == uid)
            if int(op_type) == 1 and params is not None:  # MOVE_TO
                u.x = int(params["X"])
                u.y = int(params["Y"])
            u.moves_remaining = 0.0
            self.executed_ops.append(f"UNIT_OP:{uid}:{op_type}")

        def unit_finish_moves(u_proxy: Any) -> None:
            uid = int(u_proxy["_id"])
            u = next(x for x in world.units if x.unit_id == uid)
            u.moves_remaining = 0.0
            self.executed_ops.append(f"UNIT_SKIP:{uid}")

        def can_start_op(u_proxy: Any, op_type: int, _p: Any = None) -> bool:
            if int(op_type) == 11:  # REPAIR -> only legal if tile under unit is pillaged!
                uid = int(u_proxy["_id"])
                u = next((x for x in world.units if x.unit_id == uid), None)
                if u is None:
                    return False
                plot = world.plots.get((u.x, u.y))
                return bool(plot is not None and getattr(plot, "is_pillaged", False))
            return True

        lua.globals().UnitManager = lua.table_from(
            {
                "GetUnit": get_unit,
                "CanStartOperation": can_start_op,
                "RequestOperation": unit_req_op,
                "RequestCommand": lambda u, cmd, _p=None: self.executed_ops.append(
                    f"UNIT_CMD:{int(u['_id'])}:{cmd}"
                ),
                "FinishMoves": unit_finish_moves,
            }
        )

        # CityManager
        def get_city(pid: int, cid: int) -> Any:
            for c in world.cities:
                if c.owner == int(pid) and c.city_id == int(cid):
                    return lua.table_from({"_id": c.city_id})
            return None

        def city_req_op(c_proxy: Any, op_type: int, params: Any = None) -> None:
            cid = int(c_proxy["_id"])
            c = next(x for x in world.cities if x.city_id == cid)
            c.current_production = "BUILDING_MONUMENT"
            self.executed_ops.append(f"CITY_OP:{cid}:{op_type}")

        lua.globals().CityManager = lua.table_from(
            {
                "GetCity": get_city,
                "RequestOperation": city_req_op,
                "RequestCommand": lambda c, cmd, _p=None: self.executed_ops.append(
                    f"CITY_CMD:{int(c['_id'])}:{cmd}"
                ),
            }
        )

        # UI
        def req_player_op(_pid: int, op_type: int, params: Any = None) -> None:
            op = int(op_type)
            if op == 1 and params is not None:  # RESEARCH
                raw_t = int(params["TECH"])
                idx = raw_t - 1000 if raw_t >= 1000 else raw_t
                p0.current_tech = tech_names[idx]
            elif op == 2 and params is not None:  # PROGRESS_CIVIC
                raw_c = int(params["CIVIC"])
                idx = raw_c - 1000 if raw_c >= 1000 else raw_c
                p0.current_civic = civic_names[idx]
            elif op == 5 and params is not None:  # APPOINT_GOVERNOR / Secret Society
                idx = int(params["GOVERNOR"])
                soc_map = {
                    2: "SECRETSOCIETY_OWLS_OF_MINERVA",
                    3: "SECRETSOCIETY_VOIDSINGERS",
                    4: "SECRETSOCIETY_HERMETIC_ORDER",
                    5: "SECRETSOCIETY_SANGUINE_PACT",
                }
                if idx in soc_map:
                    p0.joined_society = soc_map[idx]
                    p0.society_level = 1
                p0.governor_points_spent += 1
            elif op == 8 and params is not None:  # SEND_DELEGATION
                target = int(params["P1"])
                if target in world.players:
                    world.players[target].delegation_from_local = True
                    p0.gold = max(0.0, p0.gold - 25.0)
            self.executed_ops.append(f"PLAYER_OP:{op}")

        def req_action(action_type: int) -> None:
            if int(action_type) == 99 and self.can_end_turn():
                self.advance_turn()

        lua.globals().UI = lua.table_from(
            {
                "CanEndTurn": lambda: self.can_end_turn(),
                "RequestPlayerOperation": req_player_op,
                "RequestAction": req_action,
            }
        )

        # NotificationManager
        def notif_list(_pid: int) -> Any:
            tbl = lua.table()
            for idx, n in enumerate(self.notifications, start=1):
                tbl[idx] = n.notif_id
            return tbl

        def notif_find(_pid: int, nid: int) -> Any:
            for n in self.notifications:
                if n.notif_id == int(nid):
                    return lua.table_from(
                        {
                            "IsDismissed": lambda _s, notif=n: notif.dismissed,
                            "GetTypeName": lambda _s, notif=n: notif.type_name,
                            "GetMessage": lambda _s, notif=n: notif.message,
                            "IsEndTurnBlocking": lambda _s, notif=n: notif.end_turn_blocking,
                        }
                    )
            return None

        def notif_dismiss(_pid: int, nid: int) -> None:
            for n in self.notifications:
                if n.notif_id == int(nid):
                    n.dismissed = True
                    self.executed_ops.append(f"DISMISS_NOTIF:{nid}")

        lua.globals().NotificationManager = lua.table_from(
            {
                "GetList": notif_list,
                "Find": notif_find,
                "Dismiss": notif_dismiss,
            }
        )


def _recv_exact_sock(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


class FakeFireTunerServer:
    """Real localhost loopback TCP server speaking the exact Firaxis FireTuner protocol."""

    def __init__(self, session: MutableFakeGameSession) -> None:
        self.session = session
        self._server: _TunerTCPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("Server not started")
        return int(self._server.server_address[1])

    def start(self) -> None:
        self._server = _TunerTCPServer(("127.0.0.1", 0), _TunerRequestHandler, self.session)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> FakeFireTunerServer:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()


class _TunerTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True

    def __init__(
        self,
        addr: tuple[str, int],
        handler_cls: type[socketserver.BaseRequestHandler],
        session: MutableFakeGameSession,
    ) -> None:
        self.session = session
        super().__init__(addr, handler_cls)


class _TunerRequestHandler(socketserver.BaseRequestHandler):
    server: _TunerTCPServer

    def handle(self) -> None:
        sock: socket.socket = self.request
        session = self.server.session
        while True:
            hdr = _recv_exact_sock(sock, HEADER_STRUCT.size)
            if hdr is None:
                return
            length, tag = HEADER_STRUCT.unpack(hdr)
            body = _recv_exact_sock(sock, length)
            if body is None:
                return
            payload = body.rstrip(b"\x00").decode("utf-8", errors="replace")

            if tag == TAG_HANDSHAKE and payload == "APP:":
                sock.sendall(encode_frame(TAG_HANDSHAKE, "Sid Meier's Civilization VI (FakeTuner)"))
            elif tag == TAG_HANDSHAKE and payload == "LSQ:":
                entries = ["0", "App", "1", "GameCore_Tuner"]
                if session.include_ingame_state:
                    entries.extend(["2", "InGame"])
                sock.sendall(encode_frame(TAG_HANDSHAKE, "\x00".join(entries)))
            elif tag == TAG_COMMAND and payload.startswith("CMD:"):
                parts = payload.split(":", 2)
                lua_code = parts[2] if len(parts) == 3 else ""
                try:
                    lines = session.execute_ingame_lua(lua_code)
                    for line in lines:
                        sock.sendall(encode_frame(TAG_COMMAND, f"O\x00InGame: {line}"))
                except Exception as exc:
                    sock.sendall(encode_frame(TAG_COMMAND, f"E\x00{exc}"))
