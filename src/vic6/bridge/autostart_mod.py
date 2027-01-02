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


def candidate_mods_parent_dirs(env: dict[str, str] | None = None) -> list[Path]:
    """Return prioritized Civ 6 local `Mods/` parent directories (`Documents/My Games/...`).

    IMPORTANT: On Windows 11 Steam Civ 6, `AppOptions.txt` and `Logs/` live in
    `%LOCALAPPDATA%\\Firaxis Games\\Sid Meier's Civilization VI`, whereas local unpacked
    mods (`Mods\\<ModName>\\*.modinfo`) and `Saves\\` are scanned from
    `Documents\\My Games\\Sid Meier's Civilization VI\\Mods` (including OneDrive-redirected
    Documents via `SHGetKnownFolderPath(FOLDERID_Documents)`).
    """
    e = env if env is not None else dict(os.environ)
    candidates: list[Path] = []

    # 1. Exact Windows Known Folder Documents path (exact Win32 API Civ 6 itself calls!)
    known_docs = _windows_known_documents_dir()
    if known_docs is not None:
        candidates.append(known_docs / "My Games" / "Sid Meier's Civilization VI")

    # 2. Standard %USERPROFILE%\Documents\My Games\Sid Meier's Civilization VI
    userprofile = e.get("USERPROFILE")
    if userprofile:
        candidates.append(
            Path(userprofile) / "Documents" / "My Games" / "Sid Meier's Civilization VI"
        )

    # 3. OneDrive-redirected Documents fallback
    onedrive = e.get("OneDrive") or e.get("ONEDRIVE")
    if onedrive:
        candidates.append(
            Path(onedrive) / "Documents" / "My Games" / "Sid Meier's Civilization VI"
        )

    # 4. Cross-OS fallbacks (macOS / Linux)
    home = Path.home()
    candidates.extend(
        [
            home / "Documents" / "My Games" / "Sid Meier's Civilization VI",
            home
            / "Library"
            / "Application Support"
            / "Sid Meier's Civilization VI"
            / "Mods",
            home / ".local" / "share" / "aspyr-media" / "Sid Meier's Civilization VI",
        ]
    )

    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in candidates:
        parent = p.parent if p.name == "Mods" else p
        if parent not in seen:
            seen.add(parent)
            ordered.append(parent)
    return ordered


def candidate_civ6_user_data_dirs(env: dict[str, str] | None = None) -> list[Path]:
    """Return all Civ 6 user-data directories (both `Documents/My Games` and `%LOCALAPPDATA%`)."""
    e = env if env is not None else dict(os.environ)
    candidates: list[Path] = list(candidate_mods_parent_dirs(env=e))
    for app_opt in candidate_appoptions_paths(env=e):
        if app_opt.parent not in candidates:
            candidates.append(app_opt.parent)
    return candidates


def resolve_mods_root(
    *,
    mods_dir_override: Path | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """Resolve the active Civ 6 local `Mods/` directory (`Documents/My Games/.../Mods`)."""
    if mods_dir_override is not None:
        return mods_dir_override

    doc_dirs = candidate_mods_parent_dirs(env=env)
    # 1. Prefer an existing Documents\My Games\Sid Meier's Civilization VI dir with Saves/ or Mods/
    for d in doc_dirs:
        if (d / "Saves").is_dir() or (d / "Mods").is_dir() or (d / "Mods.sqlite").is_file():
            return d / "Mods"

    # 2. Next prefer an existing Documents\My Games\Sid Meier's Civilization VI folder
    for d in doc_dirs:
        if d.is_dir():
            return d / "Mods"

    # 3. Fallback to the primary Known-Folder Documents path (created on install)
    return doc_dirs[0] / "Mods"


def cleanup_misplaced_localappdata_mod(env: dict[str, str] | None = None) -> Path | None:
    """Remove any old copy mistakenly placed under `%LOCALAPPDATA%\\Firaxis Games\\...\\Mods`."""
    e = env if env is not None else dict(os.environ)
    local_appdata = e.get("LOCALAPPDATA")
    if not local_appdata:
        return None
    stale = (
        Path(local_appdata)
        / "Firaxis Games"
        / "Sid Meier's Civilization VI"
        / "Mods"
        / MOD_DIR_NAME
    )
    if stale.is_dir():
        shutil.rmtree(stale)
        return stale
    return None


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


def check_mod_enabled_in_sqlite(
    mods_root: Path,
    *,
    env: dict[str, str] | None = None,
    search_global_user_dirs: bool = True,
) -> bool | None:
    """Inspect Civ 6's `Mods.sqlite` (read-only) to check whether `Vic6AutoStart` is enabled."""
    db_candidates: list[Path] = [mods_root.parent / "Mods.sqlite"]
    if search_global_user_dirs:
        for d in candidate_civ6_user_data_dirs(env=env):
            p = d / "Mods.sqlite"
            if p not in db_candidates:
                db_candidates.append(p)
    existing_dbs = [p for p in db_candidates if p.is_file()]
    if not existing_dbs:
        return None
    existing_dbs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    db_path = existing_dbs[0]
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
    enabled = (
        check_mod_enabled_in_sqlite(
            mods_root,
            env=env,
            search_global_user_dirs=(mods_dir_override is None),
        )
        if installed
        else None
    )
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
    """Build & install `Vic6AutoStart` into Civ 6's `Documents/My Games/.../Mods/` directory.

    Reads the user's exact local `Base/Assets/UI/FrontEnd/LoadScreen.lua`, appends the pure-UI
    `Vic6AutoStart` hook, and writes `Vic6AutoStart.modinfo` + `UI/LoadScreen.lua`.
    Also cleans up any stale copy previously installed under `%LOCALAPPDATA%`.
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

    if mods_dir_override is None:
        cleanup_misplaced_localappdata_mod(env=env)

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
    """Remove `Vic6AutoStart` from Civ 6's `Mods/` directory (and any stale LocalAppData copy)."""
    removed = False
    if mods_dir_override is None and cleanup_misplaced_localappdata_mod(env=env) is not None:
        removed = True
    mods_root = resolve_mods_root(mods_dir_override=mods_dir_override, env=env)
    mod_dir = mods_root / MOD_DIR_NAME
    if mod_dir.is_dir():
        shutil.rmtree(mod_dir)
        removed = True
    return removed
