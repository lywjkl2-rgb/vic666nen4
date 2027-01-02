"""Pure-UI Civilization VI `Vic6AutoStart` local mod builder & Windows 11 installer.

Automatically clicks Civ 6's `LoadScreen` "Begin Game / Continue" button (`OnActivateButtonClicked`)
as soon as `Events.LoadGameViewStateDone` fires — eliminating all Win32 focus/DX12 flakiness so
multi-game `vic6 play --games N` runs 100% unattended even while minimized or away.

Design guarantees:
- Strict Fairness: `<AffectsSavedGames>0</AffectsSavedGames>`, pure UI hook, zero gameplay/FoW edits.
- Zero Copyright Drift: Reads the user's own local Steam `Base/Assets/UI/FrontEnd/LoadScreen.lua`
  and appends an idempotent 30-line `Vic6AutoStart` Lua hook at the bottom.
- Full DLC Safe: Uses `<LoadOrder>99999</LoadOrder>` in both `<FrontEndActions>` and
  `<InGameActions>` so both initial launch and `Network.RestartGame()` transitions auto-enter.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from vic6.bridge.win11_setup import candidate_appoptions_paths

MOD_ID = "a8f4c19e-72b5-4d3a-9e01-6c6976653031"
MOD_DIR_NAME = "Vic6AutoStart"
MODINFO_FILENAME = "Vic6AutoStart.modinfo"
HOOK_MARKER = "-- __VIC6_AUTOSTART_HOOK_V1__"

_VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)

VIC6_AUTOSTART_LUA_HOOK = f"""
{HOOK_MARKER}
-- ===========================================================================
-- Vic6AutoStart (Pure UI Mod, AffectsSavedGames = 0)
-- Automatically enters the match once Civ 6 finishes loading (single-player).
-- Safe for initial game launch, save loads, and Network.RestartGame() loops.
-- ===========================================================================
local _vic6_activated_this_load = false
local _vic6_base_OnActivateButtonClicked = OnActivateButtonClicked
if type(_vic6_base_OnActivateButtonClicked) == "function" then
    function OnActivateButtonClicked(...)
        if _vic6_activated_this_load then
            return
        end
        _vic6_activated_this_load = true
        return _vic6_base_OnActivateButtonClicked(...)
    end
end

local _vic6_base_OnShow = OnShow
if type(_vic6_base_OnShow) == "function" then
    function OnShow(...)
        _vic6_activated_this_load = false
        return _vic6_base_OnShow(...)
    end
    if ContextPtr ~= nil and ContextPtr.SetShowHandler ~= nil then
        ContextPtr:SetShowHandler(OnShow)
    end
end

local function Vic6AutoStart_OnLoadDone()
    if _vic6_activated_this_load then
        return
    end
    if GameConfiguration ~= nil then
        if GameConfiguration.IsWorldBuilderEditor ~= nil and GameConfiguration:IsWorldBuilderEditor() then
            return
        end
        if GameConfiguration.IsAnyMultiplayer ~= nil and GameConfiguration.IsAnyMultiplayer() then
            return
        end
    end
    if m_isResyncLoad == true then
        return
    end
    if type(OnActivateButtonClicked) == "function" then
        print("Vic6AutoStart: LoadGameViewStateDone -> OnActivateButtonClicked()")
        OnActivateButtonClicked()
    end
end

if Events ~= nil and Events.LoadScreenContentReady ~= nil then
    Events.LoadScreenContentReady.Add(function()
        _vic6_activated_this_load = false
    end)
end
if Events ~= nil and Events.LoadGameViewStateDone ~= nil then
    Events.LoadGameViewStateDone.Add(Vic6AutoStart_OnLoadDone)
end
"""


def build_modinfo_xml() -> str:
    """Return valid Civ 6 `.modinfo` XML for `Vic6AutoStart` (`AffectsSavedGames = 0`)."""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Mod id="{MOD_ID}" version="1">
  <Properties>
    <Name>Vic6 Auto-Start (UI Only)</Name>
    <Description>Automatically clicks Begin Game / Continue when the Civ 6 loading screen finishes, enabling 100% unattended multi-game runs for vic6 (CivFish). Pure UI hook with zero gameplay or save-file impact.</Description>
    <Teaser>Auto-skip Civ 6 loading screen Begin Game button (UI only).</Teaser>
    <Authors>vic6 (CivFish)</Authors>
    <AffectsSavedGames>0</AffectsSavedGames>
    <CompatibleVersions>1.2,2.0</CompatibleVersions>
  </Properties>
  <FrontEndActions>
    <ImportFiles id="Vic6AutoStart_FrontEnd">
      <Properties>
        <LoadOrder>99999</LoadOrder>
      </Properties>
      <File>UI/LoadScreen.lua</File>
    </ImportFiles>
  </FrontEndActions>
  <InGameActions>
    <ImportFiles id="Vic6AutoStart_InGame">
      <Properties>
        <LoadOrder>99999</LoadOrder>
      </Properties>
      <File>UI/LoadScreen.lua</File>
    </ImportFiles>
  </InGameActions>
  <Files>
    <File>UI/LoadScreen.lua</File>
  </Files>
</Mod>
"""


def patch_loadscreen_lua(base_lua_source: str) -> str:
    """Append the idempotent `Vic6AutoStart` hook to a vanilla `LoadScreen.lua` source."""
    if HOOK_MARKER in base_lua_source:
        return base_lua_source
    sep = "" if base_lua_source.endswith("\n") else "\n"
    return f"{base_lua_source}{sep}{VIC6_AUTOSTART_LUA_HOOK}"


@dataclass(frozen=True, slots=True)
class AutoStartModStatus:
    """Current installation & activation status of `Vic6AutoStart`."""

    installed: bool
    mod_dir: Path | None
    mods_root: Path | None
    source_loadscreen: Path | None
    enabled_in_sqlite: bool | None


def _windows_known_documents_dir() -> Path | None:
    """Query exact Windows `FOLDERID_Documents` (handles OneDrive redirection accurately)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_Documents = {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        folder_id = _GUID(
            0xFDD39AD0,
            0x238F,
            0x46AF,
            (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7),
        )
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return None
        path_ptr = ctypes.c_wchar_p()
        hr = windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr)
        )
        if hr == 0 and path_ptr.value:
            res = Path(path_ptr.value)
            windll.ole32.CoTaskMemFree(path_ptr)
            return res
    except Exception:
        return None
    return None


def candidate_civ6_user_data_dirs(env: dict[str, str] | None = None) -> list[Path]:
    """Return prioritized Civ 6 user-data directories (parent of `Mods/` and `Mods.sqlite`)."""
    e = env if env is not None else dict(os.environ)
    candidates: list[Path] = []

    # 1. Parent directories of candidate AppOptions.txt locations (includes %LOCALAPPDATA% & OneDrive)
    for app_opt in candidate_appoptions_paths(env=e):
        candidates.append(app_opt.parent)

    # 2. Exact Windows Known Folder Documents path (handles localized/OneDrive Documents)
    known_docs = _windows_known_documents_dir()
    if known_docs is not None:
        candidates.append(known_docs / "My Games" / "Sid Meier's Civilization VI")

    # Deduplicate preserving order
    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in candidates:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def resolve_mods_root(
    *,
    mods_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """Resolve the active Civ 6 `Mods/` directory (preferring the folder containing `Mods.sqlite`)."""
    if mods_dir_override is not None:
        return mods_dir_override

    user_dirs = candidate_civ6_user_data_dirs(env=env)
    # 1. Prefer an existing directory containing Civ 6's active Mods.sqlite (newest if multiple)
    sqlite_dirs = [d for d in user_dirs if (d / "Mods.sqlite").is_file()]
    if sqlite_dirs:
        sqlite_dirs.sort(key=lambda d: (d / "Mods.sqlite").stat().st_mtime, reverse=True)
        return sqlite_dirs[0] / "Mods"

    # 2. Next prefer an existing user-data directory containing AppOptions.txt or Mods/
    for d in user_dirs:
        if (d / "AppOptions.txt").is_file() or (d / "Mods").is_dir():
            return d / "Mods"

    # 3. Fallback to first candidate
    return user_dirs[0] / "Mods"


def candidate_civ6_install_dirs(env: dict[str, str] | None = None) -> list[Path]:
    """Return prioritized candidate Steam Civilization VI installation directories."""
    e = env if env is not None else dict(os.environ)
    candidates: list[Path] = []

    override = e.get("VIC6_CIV6_DIR")
    if override:
        candidates.append(Path(override))

    steam_roots: list[Path] = [
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
        Path(r"D:\Steam"),
        Path(r"D:\SteamLibrary"),
        Path(r"E:\SteamLibrary"),
        Path(r"F:\SteamLibrary"),
        Path.home() / ".local" / "share" / "Steam",
        Path.home() / ".steam" / "steam",
    ]
    # Parse Steam libraryfolders.vdf for custom Steam library drives
    for root in list(steam_roots):
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in _VDF_PATH_RE.finditer(text):
                    lib_path = Path(m.group(1).replace("\\\\", "\\"))
                    if lib_path not in steam_roots:
                        steam_roots.append(lib_path)
            except OSError:
                pass

    for root in steam_roots:
        candidates.append(root / "steamapps" / "common" / "Sid Meier's Civilization VI")

    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in candidates:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def find_vanilla_loadscreen_lua(
    *,
    civ6_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> Path | None:
    """Locate Civ 6's local `Base/Assets/UI/FrontEnd/LoadScreen.lua`."""
    rel = Path("Base") / "Assets" / "UI" / "FrontEnd" / "LoadScreen.lua"
    if civ6_dir_override is not None:
        if civ6_dir_override.is_file() and civ6_dir_override.name.lower() == "loadscreen.lua":
            return civ6_dir_override
        p = civ6_dir_override / rel
        return p if p.is_file() else None

    for base_dir in candidate_civ6_install_dirs(env=env):
        p = base_dir / rel
        if p.is_file():
            return p
    return None


def check_mod_enabled_in_sqlite(mods_root: Path) -> bool | None:
    """Inspect Civ 6's `Mods.sqlite` (read-only) to check whether `Vic6AutoStart` is enabled."""
    db_path = mods_root.parent / "Mods.sqlite"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cur = conn.execute(
                "SELECT Enabled FROM ModProperties mp "
                "JOIN Mods m ON mp.ModRowId = m.ModRowId "
                "WHERE m.ModId = ? LIMIT 1",
                (MOD_ID,),
            )
            row = cur.fetchone()
            if row is not None:
                return bool(row[0])
        except sqlite3.OperationalError:
            # Fallback schema used in some Civ 6 patches: Mods(ModId, ...) + ModSettings/ModProperties
            try:
                cur = conn.execute(
                    "SELECT Enabled FROM Mods WHERE ModId = ? LIMIT 1",
                    (MOD_ID,),
                )
                row = cur.fetchone()
                if row is not None:
                    return bool(row[0])
            except sqlite3.OperationalError:
                return None
        finally:
            conn.close()
    except Exception:
        return None
    return False


def inspect_autostart_mod(
    *,
    mods_dir_override: Path | None = None,
    civ6_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> AutoStartModStatus:
    """Inspect whether `Vic6AutoStart` is installed and enabled on this machine."""
    mods_root = resolve_mods_root(mods_dir_override=mods_dir_override, env=env)
    mod_dir = mods_root / MOD_DIR_NAME
    modinfo = mod_dir / MODINFO_FILENAME
    lua_file = mod_dir / "UI" / "LoadScreen.lua"
    installed = modinfo.is_file() and lua_file.is_file()
    source_ls = find_vanilla_loadscreen_lua(civ6_dir_override=civ6_dir_override, env=env)
    enabled = check_mod_enabled_in_sqlite(mods_root) if installed else None
    return AutoStartModStatus(
        installed=installed,
        mod_dir=mod_dir if installed else None,
        mods_root=mods_root,
        source_loadscreen=source_ls,
        enabled_in_sqlite=enabled,
    )


def install_autostart_mod(
    *,
    mods_dir_override: Path | None = None,
    civ6_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """Build & install `Vic6AutoStart` into Civ 6's `Mods/` directory.

    Reads the user's exact local `Base/Assets/UI/FrontEnd/LoadScreen.lua`, appends the pure-UI
    `Vic6AutoStart` hook, and writes `Vic6AutoStart.modinfo` + `UI/LoadScreen.lua`.
    """
    source_ls = find_vanilla_loadscreen_lua(civ6_dir_override=civ6_dir_override, env=env)
    if source_ls is None:
        checked = ", ".join(str(p) for p in candidate_civ6_install_dirs(env=env)[:4])
        raise FileNotFoundError(
            "Civ 6 원본 LoadScreen.lua를 찾지 못했습니다. "
            f"`--civ6-dir`로 문명 6 설치 폴더를 지정하세요. (확인 경로: {checked})"
        )

    base_lua = source_ls.read_text(encoding="utf-8", errors="replace")
    patched_lua = patch_loadscreen_lua(base_lua)

    mods_root = resolve_mods_root(mods_dir_override=mods_dir_override, env=env)
    mod_dir = mods_root / MOD_DIR_NAME
    ui_dir = mod_dir / "UI"
    ui_dir.mkdir(parents=True, exist_ok=True)

    (mod_dir / MODINFO_FILENAME).write_text(build_modinfo_xml(), encoding="utf-8")
    (ui_dir / "LoadScreen.lua").write_text(patched_lua, encoding="utf-8")
    return mod_dir


def uninstall_autostart_mod(
    *,
    mods_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> bool:
    """Remove `Vic6AutoStart` from Civ 6's `Mods/` directory. Returns True if removed."""
    mods_root = resolve_mods_root(mods_dir_override=mods_dir_override, env=env)
    mod_dir = mods_root / MOD_DIR_NAME
    if mod_dir.is_dir():
        shutil.rmtree(mod_dir)
        return True
    return False
