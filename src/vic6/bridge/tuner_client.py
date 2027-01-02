"""Civilization VI FireTuner TCP 4318 binary wire protocol client.

Wire format (Firaxis FireTuner / Live Tuner):
    [4-byte LE uint32 length][4-byte LE int32 tag][UTF-8 payload + NUL]

Handshake sequence:
    1. Drain initial banner frames.
    2. Send TAG_HANDSHAKE (4): "APP:" -> game identity.
    3. Send TAG_HANDSHAKE (4): "LSQ:" -> alternating Lua state index / name list.

Command execution:
    Send TAG_COMMAND (3): "CMD:<state_idx>:<lua_code>"
    Responses arrive as framed messages where Lua `print(...)` lines are encoded as:
        "O\\0<context>: <text>"
    and Lua errors arrive prefixed with "E\\0" or "ERR:".

Single-connection rule:
    Civ 6 only accepts ONE TCP connection on 127.0.0.1:4318 at a time.
    All I/O is serialized via an internal RLock and restricted to localhost.
"""

from __future__ import annotations

import contextlib
import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4318
LOCAL_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})

HEADER_STRUCT = struct.Struct("<Ii")  # uint32 length (includes NUL), int32 tag
TAG_COMMAND = 3
TAG_HANDSHAKE = 4

DEFAULT_SENTINEL = "__VIC6_CMD_DONE__"


class FireTunerError(RuntimeError):
    """Base error for FireTuner TCP communication failures."""


class FireTunerConnectionError(FireTunerError):
    """Raised when connecting to or communicating over TCP 4318 fails."""


class FireTunerLuaError(FireTunerError):
    """Raised when Civilization VI reports a Lua runtime/syntax error."""


class FireTunerStateNotFoundError(FireTunerError):
    """Raised when the requested Lua state (e.g. InGame) is not loaded yet."""


@dataclass(frozen=True, slots=True)
class WireFrame:
    """One decoded Firaxis FireTuner wire frame."""

    tag: int
    payload: str


def encode_frame(tag: int, payload: str) -> bytes:
    """Encode a FireTuner frame `[len:uint32 LE][tag:int32 LE][utf8 + NUL]`."""
    raw = payload.encode("utf-8") + b"\x00"
    return HEADER_STRUCT.pack(len(raw), tag) + raw


def extract_print_text(payload: str) -> str | None:
    """Extract text from a Civ 6 Lua `print()` frame (`O\\0<ctx>: <text>`)."""
    if not payload.startswith("O"):
        return None
    sep = payload.find(": ", 2)
    if sep >= 0:
        return payload[sep + 2 :]
    return payload[1:].lstrip("\x00").strip()


def extract_error_text(payload: str) -> str | None:
    """Extract error text from a Civ 6 Lua error frame (`E\\0...` or `ERR:...`)."""
    if payload.startswith("E\x00"):
        return payload[2:].strip()
    if payload.startswith("ERR:"):
        return payload[4:].strip()
    return None


def parse_lua_state_list(raw: str) -> dict[int, str]:
    """Parse `LSQ:` response containing alternating `[index, name, ...]` entries."""
    entries = [s.strip() for s in raw.split("\x00") if s.strip()]
    if len(entries) <= 1 and "\n" in raw:
        entries = [s.strip() for s in raw.split("\n") if s.strip()]

    states: dict[int, str] = {}
    i = 0
    while i + 1 < len(entries):
        try:
            idx = int(entries[i])
        except ValueError:
            i += 1
            continue
        states[idx] = entries[i + 1]
        i += 2
    return states


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    """Read exactly `n` bytes from socket or raise FireTunerConnectionError."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise FireTunerConnectionError("FireTuner TCP connection closed unexpectedly")
        buf.extend(chunk)
    return bytes(buf)


class FireTunerClient:
    """Thread-safe, localhost-only Civilization VI FireTuner TCP client."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        connect_timeout: float = 5.0,
        command_timeout: float = 30.0,
    ) -> None:
        if host not in LOCAL_HOSTS:
            raise ValueError(f"FireTuner host must be localhost, got {host!r}")
        self.host = host
        self.port = port
        self.connect_timeout = connect_timeout
        self.command_timeout = command_timeout

        self._lock = threading.RLock()
        self._sock: socket.socket | None = None
        self._cmd_seq: int = 0
        self.app_identity: str = ""
        self.lua_states: dict[int, str] = {}

    @property
    def is_connected(self) -> bool:
        return self._sock is not None

    @property
    def ingame_state_index(self) -> int | None:
        """Index of Civ 6's `InGame` UI Lua context (only present once a match is loaded)."""
        for idx, name in self.lua_states.items():
            if name == "InGame":
                return idx
        return None

    @property
    def gamecore_state_index(self) -> int | None:
        """Index of Civ 6's `GameCore_Tuner` state."""
        for idx, name in self.lua_states.items():
            if name == "GameCore_Tuner":
                return idx
        return None

    def __enter__(self) -> FireTunerClient:
        self.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def connect(self) -> None:
        """Open TCP connection to Civ 6 FireTuner and complete `APP:` + `LSQ:` handshake."""
        with self._lock:
            self.close()
            try:
                sock = socket.create_connection(
                    (self.host, self.port),
                    timeout=self.connect_timeout,
                )
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError as exc:
                raise FireTunerConnectionError(
                    f"Cannot connect to Civ 6 FireTuner at {self.host}:{self.port}. "
                    "Ensure Civ 6 is running, EnableTuner=1 is active, a game is loaded, "
                    "and FireTuner.exe is closed."
                ) from exc

            self._sock = sock
            try:
                self._drain(0.25)
                self._send_raw(TAG_HANDSHAKE, "APP:")
                app_frame = self._recv_frame(timeout=5.0)
                self.app_identity = app_frame.payload if app_frame else ""
                self.refresh_states()
            except Exception:
                self.close()
                raise

            log.info(
                "Connected to Civ 6 FireTuner (%s) with %d Lua states (InGame=%s)",
                self.app_identity,
                len(self.lua_states),
                self.ingame_state_index,
            )

    def refresh_states(self) -> dict[int, str]:
        """Re-query `LSQ:` to discover newly loaded Lua contexts (e.g. after loading a save)."""
        with self._lock:
            self._send_raw(TAG_HANDSHAKE, "LSQ:")
            lsq_frame = self._recv_frame(timeout=5.0)
            raw = lsq_frame.payload if lsq_frame else ""
            self.lua_states = parse_lua_state_list(raw)
            return dict(self.lua_states)

    def close(self) -> None:
        """Cleanly close the underlying TCP socket."""
        with self._lock:
            if self._sock is not None:
                with contextlib.suppress(OSError):
                    self._sock.shutdown(socket.SHUT_RDWR)
                with contextlib.suppress(OSError):
                    self._sock.close()
                self._sock = None

    def eval_lua(
        self,
        lua_code: str,
        *,
        state_name: str = "InGame",
        sentinel: str = DEFAULT_SENTINEL,
        timeout: float | None = None,
    ) -> str:
        """Execute Lua code in the named Civ 6 state and return all captured `print()` output.

        Appends a unique completion sentinel so stale frames or unrelated background UI Lua errors
        (e.g. Civ 6's ActionPanel.lua overflow error) cannot desynchronize or crash the bridge.
        """
        with self._lock:
            if self._sock is None:
                self.connect()

            state_idx = self._resolve_state_index(state_name)
            self._cmd_seq += 1
            eff_sentinel = (
                f"{sentinel}_{self._cmd_seq}" if sentinel == DEFAULT_SENTINEL else sentinel
            )
            wrapped = f"(function()\n{lua_code}\nend)()\nprint({eff_sentinel!r})"
            cmd = f"CMD:{state_idx}:{wrapped}"

            self._send_raw(TAG_COMMAND, cmd)

            effective_timeout = timeout if timeout is not None else self.command_timeout
            deadline = time.monotonic() + effective_timeout
            lines: list[str] = []

            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise FireTunerConnectionError(
                        f"Timed out after {effective_timeout:.1f}s waiting for Lua sentinel {eff_sentinel!r}"
                    )

                frame = self._recv_frame(timeout=min(remaining, 1.0))
                if frame is None:
                    continue

                err = extract_error_text(frame.payload)
                if err is not None:
                    # Ignore unrelated background Civ 6 UI errors (e.g. ActionPanel.lua:233)
                    # while waiting for our own chunk sentinel!
                    is_background_ui_err = (
                        ".lua:" in err
                        and "[string " not in err
                        and "syntax error" not in err.lower()
                    )
                    if is_background_ui_err:
                        log.warning("Ignored background Civ 6 UI Lua error: %s", err)
                        continue
                    raise FireTunerLuaError(err)

                text = extract_print_text(frame.payload)
                if text is None:
                    continue

                stripped = text.strip()
                if stripped == eff_sentinel:
                    break
                lines.append(text)

            return "\n".join(lines)

    def _resolve_state_index(self, state_name: str) -> int:
        for idx, name in self.lua_states.items():
            if name == state_name:
                return idx
        # Retry LSQ once in case the player just finished loading a map from main menu.
        self.refresh_states()
        for idx, name in self.lua_states.items():
            if name == state_name:
                return idx
        raise FireTunerStateNotFoundError(
            f"Lua state {state_name!r} not found (available: {sorted(self.lua_states.values())}). "
            "If Civ 6 is on the main menu, load a single-player match first."
        )

    def _send_raw(self, tag: int, payload: str) -> None:
        if self._sock is None:
            raise FireTunerConnectionError("Not connected to FireTuner")
        try:
            self._sock.sendall(encode_frame(tag, payload))
        except OSError as exc:
            self.close()
            raise FireTunerConnectionError(f"Send failed: {exc}") from exc

    def _recv_frame(self, timeout: float) -> WireFrame | None:
        if self._sock is None:
            raise FireTunerConnectionError("Not connected to FireTuner")
        self._sock.settimeout(max(0.05, timeout))
        try:
            header = _recv_exact(self._sock, HEADER_STRUCT.size)
            length, tag = HEADER_STRUCT.unpack(header)
            if length < 0 or length > 16 * 1024 * 1024:
                raise FireTunerConnectionError(f"Invalid FireTuner frame length: {length}")
            body = _recv_exact(self._sock, length) if length > 0 else b""
        except TimeoutError:
            return None
        except OSError as exc:
            self.close()
            raise FireTunerConnectionError(f"Recv failed: {exc}") from exc
        payload = body.rstrip(b"\x00").decode("utf-8", errors="replace")
        return WireFrame(tag=tag, payload=payload)

    def _drain(self, timeout: float) -> None:
        while self._recv_frame(timeout=timeout) is not None:
            pass
