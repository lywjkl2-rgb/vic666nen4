"""Windows 11 Steam configuration inspector and safe `EnableTuner 1` setup helper.

Handles:
- Modern Steam Civ 6 path (`%LOCALAPPDATA%\\Firaxis Games\\Sid Meier's Civilization VI\\AppOptions.txt`)
- Legacy / OneDrive Documents paths
- `VIC6_APPOPTIONS` explicit override
- Safe timestamped backups before modifying `AppOptions.txt`
- WSL2 detection warning (FireTuner TCP must be accessed natively from Windows 11)
- Localhost TCP 4318 port readiness probe
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from vic6.bridge.tuner_client import DEFAULT_HOST, DEFAULT_PORT

_ENABLE_TUNER_RE = re.compile(r"^\s*;?\s*EnableTuner\s+(\d+)\s*$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class TunerConfigStatus:
    path: Path | None
    exists: bool
    enable_tuner: int | None
    is_enabled: bool
    is_wsl: bool
    port_open: bool
    checked_paths: tuple[Path, ...]


def is_wsl() -> bool:
    """Return True if running inside Windows Subsystem for Linux (unsupported for FireTuner)."""
    rel = platform.release().lower()
    if "microsoft" in rel or "wsl" in rel:
        return True
    try:
        proc_ver = Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
        return "microsoft" in proc_ver or "wsl" in proc_ver
    except OSError:
        return False


def candidate_appoptions_paths(env: dict[str, str] | None = None) -> list[Path]:
    """Return prioritized candidate paths for Civ 6 `AppOptions.txt` on Windows 11 (+ cross-OS)."""
    e = env if env is not None else dict(os.environ)
    candidates: list[Path] = []

    override = e.get("VIC6_APPOPTIONS")
    if override:
        candidates.append(Path(override))

    # 1. Windows 11 modern Steam Civ 6 location (%LOCALAPPDATA%)
    local_appdata = e.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(
            Path(local_appdata) / "Firaxis Games" / "Sid Meier's Civilization VI" / "AppOptions.txt"
        )

    # 2. Windows 11 OneDrive-redirected or standard Documents location
    onedrive = e.get("OneDrive") or e.get("ONEDRIVE")
    if onedrive:
        candidates.append(
            Path(onedrive)
            / "Documents"
            / "My Games"
            / "Sid Meier's Civilization VI"
            / "AppOptions.txt"
        )

    userprofile = e.get("USERPROFILE")
    if userprofile:
        candidates.append(
            Path(userprofile)
            / "Documents"
            / "My Games"
            / "Sid Meier's Civilization VI"
            / "AppOptions.txt"
        )

    # 3. Fallback Home paths (macOS / Linux native)
    home = Path.home()
    candidates.extend(
        [
            home / "Documents" / "My Games" / "Sid Meier's Civilization VI" / "AppOptions.txt",
            home
            / "Library"
            / "Application Support"
            / "Sid Meier's Civilization VI"
            / "Firaxis Games"
            / "Sid Meier's Civilization VI"
            / "AppOptions.txt",
            home / ".local" / "share" / "aspyr-media" / "Sid Meier's Civilization VI" / "AppOptions.txt",
        ]
    )

    # Deduplicate preserving priority order
    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in candidates:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def read_enable_tuner_value(text: str) -> int | None:
    """Parse `EnableTuner <0|1>` value from `AppOptions.txt` text."""
    active_match: int | None = None
    commented_match: int | None = None
    for line in text.splitlines():
        stripped = line.strip()
        m = re.match(r"^EnableTuner\s+(\d+)$", stripped)
        if m:
            active_match = int(m.group(1))
        else:
            mc = re.match(r"^;\s*EnableTuner\s+(\d+)$", stripped)
            if mc:
                commented_match = int(mc.group(1))
    return active_match if active_match is not None else commented_match


def probe_tuner_port(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout: float = 0.5) -> bool:
    """Return True if a TCP listener is accepting connections on localhost:4318."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def inspect_tuner_config(
    *,
    env: dict[str, str] | None = None,
    port: int = DEFAULT_PORT,
    check_port: bool = True,
) -> TunerConfigStatus:
    """Inspect Windows 11 Civ 6 `AppOptions.txt` and FireTuner port state (read-only)."""
    checked = tuple(candidate_appoptions_paths(env=env))
    found: Path | None = None
    for p in checked:
        if p.is_file():
            found = p
            break

    val: int | None = None
    if found is not None:
        text = found.read_text(encoding="utf-8", errors="replace")
        val = read_enable_tuner_value(text)

    port_open = probe_tuner_port(port=port) if check_port else False
    return TunerConfigStatus(
        path=found,
        exists=found is not None,
        enable_tuner=val,
        is_enabled=(val == 1),
        is_wsl=is_wsl(),
        port_open=port_open,
        checked_paths=checked,
    )


def enable_tuner_in_file(path: Path, *, backup: bool = True) -> Path | None:
    """Safely set `EnableTuner 1` in `AppOptions.txt`, creating a backup copy first.

    Returns the backup file path if a backup was created.
    """
    if not path.is_file():
        raise FileNotFoundError(f"AppOptions.txt not found at {path}")

    backup_path: Path | None = None
    if backup:
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        backup_path = path.with_name(f"{path.name}.vic6-backup-{stamp}")
        shutil.copy2(path, backup_path)

    original = path.read_text(encoding="utf-8", errors="replace")
    if _ENABLE_TUNER_RE.search(original):
        updated = _ENABLE_TUNER_RE.sub("EnableTuner 1", original, count=1)
    else:
        sep = "" if original.endswith("\n") or not original else "\n"
        updated = f"{original}{sep}\n; Enabled by vic6 (CivFish)\nEnableTuner 1\n"

    path.write_text(updated, encoding="utf-8")
    return backup_path
