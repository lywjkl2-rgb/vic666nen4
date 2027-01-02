"""Live Stall Diagnostic Collector & Zero-Conflict Git Branch Reporter (`origin/live-diag`).

Captures complete in-game UI/blocker/popup/unit diagnostics + Windows Civ 6 `Lua.log` tail
whenever `vic6 play` stalls or finishes a match, saves `stall_diag.json` locally, and
optionally pushes it to a dedicated `live-diag` branch via git plumbing so the user's
`main` working tree is NEVER modified and `git pull` NEVER hits merge conflicts.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# All known Civ 6 InGame modal popups, cutscenes, and diplomatic/event screens.
KNOWN_INGAME_POPUPS: tuple[str, ...] = (
    "WonderBuiltPopup",
    "NaturalWonderPopup",
    "NaturalDisasterPopup",
    "ProjectBuiltPopup",
    "RockBandMoviePopup",
    "RockBandPopup",
    "SecretSocietyPopup",
    "CreateCorporationPopup",
    "EraCompletePopup",
    "EraReviewPopup",
    "DedicationPopup",
    "HistoricMoments",
    "ExpansionIntro",
    "TechCivicCompletedPopup",
    "BoostUnlockedPopup",
    "AdvisorPopup",
    "InGamePopup",
    "EventPopup",
    "UnitCaptured",
    "EspionagePopup",
    "EspionageEscape",
    "ChooseArtifact",
    "DeclareWarPopup",
    "LeaderScene",
    "DiplomacyActionView",
    "DiplomacyDealView",
    "WorldCrisisPopup",
    "WorldCongressPopup",
    "WorldCongressIntro",
    "WorldCongressBetweenTurns",
    "RazeCity",
    "DisloyalCityChooser",
    "GreatPeoplePopup",
    "GovernmentScreen",
    "PantheonChooser",
    "ReligionScreen",
    "EndGameMenu",
    "Automation_NarrationPopup",
    "PausePanel",
)


def build_live_diag_lua() -> str:
    """Build Lua 5.1 snippet that dumps every visible popup, interface mode, blocker, and ready unit."""
    popup_entries = ", ".join(f'"{name}"' for name in KNOWN_INGAME_POPUPS)
    return (
        "local function _s(v)\n"
        "  if v == nil then return '' end\n"
        "  local t = tostring(v)\n"
        "  t = string.gsub(t, '|', '/')\n"
        "  t = string.gsub(t, '\\n', ' ')\n"
        "  t = string.gsub(t, '\\r', ' ')\n"
        "  return t\n"
        "end\n"
        "local localID = Game.GetLocalPlayer()\n"
        "local pPlayer = Players and Players[localID] or nil\n"
        "local turn = (Game.GetCurrentGameTurn and Game.GetCurrentGameTurn()) or -1\n"
        "local turnActive = (pPlayer ~= nil and pPlayer.IsTurnActiveComplete ~= nil) and tostring(pPlayer:IsTurnActiveComplete()) or 'nil'\n"
        "local procMsg = (UI ~= nil and UI.IsProcessingMessages ~= nil) and tostring(UI.IsProcessingMessages()) or 'nil'\n"
        "local canEnd = (UI ~= nil and UI.CanEndTurn ~= nil) and tostring(UI.CanEndTurn()) or 'nil'\n"
        "local ifaceMode = 'nil'\n"
        "if UI ~= nil and UI.GetInterfaceMode ~= nil then\n"
        "  local okM, m = pcall(UI.GetInterfaceMode)\n"
        "  if okM and m ~= nil then\n"
        "    ifaceMode = tostring(m)\n"
        "    if InterfaceModeTypes ~= nil then\n"
        "      for k, v in pairs(InterfaceModeTypes) do if v == m then ifaceMode = k break end end\n"
        "    end\n"
        "  end\n"
        "end\n"
        "print('__VIC6_DIAG_BEGIN__')\n"
        "print('META|' .. tostring(turn) .. '|' .. tostring(localID) .. '|' .. turnActive .. '|' .. procMsg .. '|' .. canEnd .. '|' .. _s(ifaceMode))\n"
        "if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil then\n"
        "  local rev = {}\n"
        "  for k, v in pairs(EndTurnBlockingTypes) do if type(v) == 'number' then rev[v] = k end end\n"
        "  if NotificationManager.GetFirstEndTurnBlocking ~= nil then\n"
        "    local okF, fbt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)\n"
        "    if okF then print('FIRST_BLK|' .. _s(rev[fbt] or fbt)) end\n"
        "  end\n"
        "  if NotificationManager.GetAllEndTurnBlocking ~= nil then\n"
        "    local okA, arr = pcall(NotificationManager.GetAllEndTurnBlocking, localID)\n"
        "    if okA and arr ~= nil then\n"
        "      local names = {}\n"
        "      for i = 1, #arr do names[#names + 1] = _s(rev[arr[i]] or arr[i]) end\n"
        "      print('ALL_BLK|' .. table.concat(names, ','))\n"
        "    end\n"
        "  end\n"
        "  if NotificationManager.GetList ~= nil then\n"
        "    local okL, ids = pcall(NotificationManager.GetList, localID)\n"
        "    if okL and ids ~= nil then\n"
        "      for i = 1, #ids do\n"
        "        local okN, n = pcall(NotificationManager.Find, localID, ids[i])\n"
        "        if okN and n ~= nil and (n.IsDismissed == nil or not n:IsDismissed()) then\n"
        "          local bt = n.GetEndTurnBlocking and n:GetEndTurnBlocking() or 0\n"
        "          local tn = n.GetTypeName and n:GetTypeName() or ''\n"
        "          local msg = n.GetMessage and n:GetMessage() or ''\n"
        "          print('NOTIF|' .. tostring(ids[i]) .. '|' .. _s(tn) .. '|' .. tostring(bt) .. '|' .. _s(msg))\n"
        "        end\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "end\n"
        "if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil and PlayerManager.GetAliveIDs ~= nil then\n"
        "  local okP, pids = pcall(PlayerManager.GetAliveIDs)\n"
        "  if okP and pids ~= nil then\n"
        "    for i = 1, #pids do\n"
        "      local oid = pids[i]\n"
        "      if oid ~= localID then\n"
        "        local okS, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, oid)\n"
        "        if okS and sid ~= nil and sid >= 0 then\n"
        "          print('DIPLO|' .. tostring(sid) .. '|' .. tostring(oid))\n"
        "        end\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "end\n"
        "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
        f"  local popups = {{{popup_entries}}}\n"
        "  for i = 1, #popups do\n"
        "    local pn = popups[i]\n"
        "    local okC, ctrl = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/' .. pn)\n"
        "    if okC and ctrl ~= nil and ctrl.IsHidden ~= nil then\n"
        "      local okH, hid = pcall(ctrl.IsHidden, ctrl)\n"
        "      if okH and hid == false then\n"
        "        print('VISIBLE_POPUP|' .. pn)\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "end\n"
        "if pPlayer ~= nil and pPlayer.GetCities ~= nil then\n"
        "  for _, c in pPlayer:GetCities():Members() do\n"
        "    local bq = c.GetBuildQueue and c:GetBuildQueue() or nil\n"
        "    local sz = (bq ~= nil and bq.GetSize ~= nil) and bq:GetSize() or -1\n"
        "    local h = (bq ~= nil and bq.GetCurrentProductionTypeHash ~= nil) and bq:GetCurrentProductionTypeHash() or 0\n"
        "    local pop = c.GetPopulation and c:GetPopulation() or 0\n"
        "    local cName = c.GetName and c:GetName() or ''\n"
        "    local canB = 'nil'\n"
        "    if bq ~= nil and bq.CanProduce ~= nil and GameInfo ~= nil and GameInfo.Units ~= nil and GameInfo.Units['UNIT_BUILDER'] ~= nil then\n"
        "      local okB, rvB = pcall(bq.CanProduce, bq, GameInfo.Units['UNIT_BUILDER'].Hash, false)\n"
        "      if okB then canB = tostring(rvB) end\n"
        "    end\n"
        "    print('CITY|' .. tostring(c:GetID()) .. '|' .. _s(cName) .. '|' .. tostring(pop) .. '|' .. tostring(sz) .. '|' .. tostring(h) .. '|' .. canB)\n"
        "  end\n"
        "end\n"
        "if pPlayer ~= nil and pPlayer.GetUnits ~= nil then\n"
        "  for _, u in pPlayer:GetUnits():Members() do\n"
        "    local rdy = (u.IsReadyToSelect ~= nil and u:IsReadyToSelect()) or false\n"
        "    local mv = (u.GetMovesRemaining ~= nil and u:GetMovesRemaining()) or 0\n"
        "    if rdy or mv > 0 then\n"
        "      local uRow = (GameInfo and GameInfo.Units and u.GetType) and GameInfo.Units[u:GetType()] or nil\n"
        "      local uType = uRow and uRow.UnitType or tostring(u.GetType and u:GetType() or '?')\n"
        "      local act = (UnitManager ~= nil and UnitManager.GetActivityType ~= nil) and tostring(UnitManager.GetActivityType(u)) or 'nil'\n"
        "      print('UNIT|' .. tostring(u:GetID()) .. '|' .. _s(uType) .. '|' .. tostring(u:GetX()) .. ',' .. tostring(u:GetY()) .. '|' .. tostring(mv) .. '|' .. tostring(rdy) .. '|' .. act)\n"
        "    end\n"
        "  end\n"
        "end\n"
        "print('__VIC6_DIAG_END__')\n"
    )


def parse_live_diag_wire(raw_output: str) -> dict[str, Any]:
    """Parse `__VIC6_DIAG_BEGIN__ ... __VIC6_DIAG_END__` into a JSON-serializable dict."""
    lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
    try:
        start = lines.index("__VIC6_DIAG_BEGIN__")
        end = lines.index("__VIC6_DIAG_END__", start + 1)
    except ValueError:
        return {"parse_error": "Missing diag sentinels", "raw_tail": raw_output[-500:]}

    diag: dict[str, Any] = {
        "meta": {},
        "first_blocking": "",
        "all_blocking": [],
        "notifications": [],
        "open_diplo_sessions": [],
        "visible_popups": [],
        "cities": [],
        "ready_units": [],
    }
    for line in lines[start + 1 : end]:
        parts = line.split("|")
        tag = parts[0]
        if tag == "META" and len(parts) >= 7:
            diag["meta"] = {
                "turn": int(parts[1]) if parts[1].lstrip("-").isdigit() else parts[1],
                "local_player_id": int(parts[2]) if parts[2].lstrip("-").isdigit() else parts[2],
                "is_turn_active_complete": parts[3],
                "is_processing_messages": parts[4],
                "ui_can_end_turn": parts[5],
                "interface_mode": parts[6],
            }
        elif tag == "FIRST_BLK" and len(parts) >= 2:
            diag["first_blocking"] = parts[1]
        elif tag == "ALL_BLK" and len(parts) >= 2:
            diag["all_blocking"] = [x for x in parts[1].split(",") if x]
        elif tag == "NOTIF" and len(parts) >= 5:
            diag["notifications"].append(
                {
                    "id": parts[1],
                    "type": parts[2],
                    "end_turn_blocking": parts[3],
                    "message": parts[4],
                }
            )
        elif tag == "DIPLO" and len(parts) >= 3:
            diag["open_diplo_sessions"].append({"session_id": parts[1], "other_player_id": parts[2]})
        elif tag == "VISIBLE_POPUP" and len(parts) >= 2:
            diag["visible_popups"].append(parts[1])
        elif tag == "CITY" and len(parts) >= 7:
            diag["cities"].append(
                {
                    "id": parts[1],
                    "name": parts[2],
                    "pop": parts[3],
                    "bq_size": parts[4],
                    "bq_hash": parts[5],
                    "can_builder": parts[6],
                }
            )
        elif tag == "UNIT" and len(parts) >= 7:
            diag["ready_units"].append(
                {
                    "id": parts[1],
                    "type": parts[2],
                    "coord": parts[3],
                    "moves": parts[4],
                    "ready_to_select": parts[5],
                    "activity": parts[6],
                }
            )
    return diag


def read_civ6_lua_log_tail(*, max_lines: int = 80) -> list[str]:
    """Read the tail of Windows Civilization VI `Lua.log` if accessible on this machine."""
    candidates: list[Path] = []
    userprofile = os.environ.get("USERPROFILE")
    if userprofile:
        base = Path(userprofile)
        candidates.extend(
            [
                base / "Documents" / "My Games" / "Sid Meier's Civilization VI" / "Logs" / "Lua.log",
                base
                / "OneDrive"
                / "Documents"
                / "My Games"
                / "Sid Meier's Civilization VI"
                / "Logs"
                / "Lua.log",
            ]
        )
    home = Path.home()
    candidates.append(
        home / "Documents" / "My Games" / "Sid Meier's Civilization VI" / "Logs" / "Lua.log"
    )
    for path in candidates:
        try:
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                lines = text.splitlines()
                return lines[-max_lines:]
        except OSError:
            continue
    return []


def save_stall_diagnostic(
    *,
    run_dir: Path,
    run_id: str,
    reason: str,
    turn: int,
    live_diag: dict[str, Any],
    recent_turns: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Build and write a complete `stall_diag.json` file under `run_dir`."""
    run_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "run_id": run_id,
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "reason": reason,
        "turn": turn,
        "live_diag": live_diag,
        "recent_turns": recent_turns or [],
        "lua_log_tail": read_civ6_lua_log_tail(max_lines=80),
    }
    if extra:
        payload["extra"] = extra
    out_path = run_dir / "stall_diag.json"
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path, payload


def push_diag_to_git_branch(
    diag_payload: dict[str, Any],
    *,
    branch: str = "live-diag",
    remote: str = "origin",
    repo_dir: Path | None = None,
) -> tuple[bool, str]:
    """Push `latest_diag.json` + history snapshot to `origin/live-diag` via pure git plumbing.

    NEVER modifies `main`, HEAD, staging index, or any working directory file -> zero merge conflicts.
    """
    cwd = str(repo_dir) if repo_dir is not None else None

    def _git(args: list[str], *, stdin_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            input=stdin_bytes,
            capture_output=True,
            check=False,
            timeout=25,
        )

    # Check we are in a git repo
    chk = _git(["rev-parse", "--git-dir"])
    if chk.returncode != 0:
        return False, "Not inside a git repository"

    # Fetch remote branch tip if it already exists so history stays linear (no force-push needed).
    parent_sha: str | None = None
    existing_entries: dict[str, tuple[str, str, str]] = {}  # name -> (mode, type, sha)
    fetch = _git(["fetch", remote, f"refs/heads/{branch}:refs/remotes/{remote}/{branch}"])
    if fetch.returncode == 0:
        rev = _git(["rev-parse", f"refs/remotes/{remote}/{branch}"])
        if rev.returncode == 0:
            parent_sha = rev.stdout.decode("utf-8", errors="replace").strip()
            ls = _git(["ls-tree", parent_sha])
            if ls.returncode == 0:
                for line in ls.stdout.decode("utf-8", errors="replace").splitlines():
                    # format: "<mode> <type> <sha>\t<name>"
                    if "\t" not in line:
                        continue
                    meta_part, name = line.split("\t", 1)
                    cols = meta_part.split()
                    if len(cols) == 3:
                        existing_entries[name] = (cols[0], cols[1], cols[2])

    # Write JSON blob directly into git object store
    json_bytes = (json.dumps(diag_payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    h_obj = _git(["hash-object", "-w", "--stdin"], stdin_bytes=json_bytes)
    if h_obj.returncode != 0:
        return False, f"git hash-object failed: {h_obj.stderr.decode('utf-8', errors='replace').strip()}"
    blob_sha = h_obj.stdout.decode("utf-8", errors="replace").strip()

    run_id = str(diag_payload.get("run_id", "unknown")).replace("/", "_")
    turn = diag_payload.get("turn", 0)
    hist_name = f"diag_{run_id}_T{turn}.json"

    existing_entries["latest_diag.json"] = ("100644", "blob", blob_sha)
    existing_entries[hist_name] = ("100644", "blob", blob_sha)

    # Keep tree compact: latest_diag.json + last 30 history files
    hist_keys = sorted(k for k in existing_entries if k.startswith("diag_"))
    for stale in hist_keys[:-30]:
        existing_entries.pop(stale, None)

    tree_lines = [
        f"{mode} {obj_type} {sha}\t{name}"
        for name, (mode, obj_type, sha) in sorted(existing_entries.items())
    ]
    mk_tree = _git(["mktree"], stdin_bytes=("\n".join(tree_lines) + "\n").encode("utf-8"))
    if mk_tree.returncode != 0:
        return False, f"git mktree failed: {mk_tree.stderr.decode('utf-8', errors='replace').strip()}"
    tree_sha = mk_tree.stdout.decode("utf-8", errors="replace").strip()

    msg = f"diag: {diag_payload.get('reason', 'report')} T{turn} ({run_id})"
    commit_args = [
        "-c",
        "user.name=vic6-diag",
        "-c",
        "user.email=diag@vic6.local",
        "commit-tree",
        tree_sha,
        "-m",
        msg,
    ]
    if parent_sha:
        commit_args.extend(["-p", parent_sha])
    c_tree = _git(commit_args)
    if c_tree.returncode != 0:
        return False, f"git commit-tree failed: {c_tree.stderr.decode('utf-8', errors='replace').strip()}"
    commit_sha = c_tree.stdout.decode("utf-8", errors="replace").strip()

    push = _git(["push", remote, f"{commit_sha}:refs/heads/{branch}"])
    if push.returncode != 0:
        err = push.stderr.decode("utf-8", errors="replace").strip()
        return False, f"git push {remote} {branch} failed: {err}"
    return True, f"{remote}/{branch}@{commit_sha[:7]} ({hist_name})"
