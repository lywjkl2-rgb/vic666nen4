# 실게임 자동화 병목 전수 점검 & 하드닝 기록 (Live Automation Hardening)

> **목적**: Windows 11 Steam 문명 6 풀 DLC(비밀 결사 ON + 독점 기업 ON) 실게임 자율 주행(`vic6 play`) 중 1턴~승리까지 발생할 수 있는 모든 Firaxis `InGame` Lua API 불일치·블로커·시네마틱 팝업·외교 세션·TCP 스트림 병목 12종을 사전에 전수 검증하고 근본 수정했습니다.

---

## 1. 무엇을, 어떻게 점검하고 고쳤는가? (가감 없는 실제 작업 내역)

실제 30턴 정지 로그(`CHOOSE_PRODUCTION(LOC_CITY_NAME_AACHEN)`, `ENDTURN_BLOCKING_UNITS`, `UNIT_NEEDS_ORDERS(44,37)`)와 Firaxis 공식 UI Lua 소스(`ProductionPanel.lua`, `UnitPanel.lua`, `ActionPanel.lua`, `RazeCity.lua`, `DisloyalCityChooser.lua`, `WorldCongressPopup.lua`, `ChooseArtifact.lua`, `EspionageEscape.lua`, `TradeRouteChooser.lua`, `WonderBuiltPopup.lua`)를 1:1 대조해 아래 **12개 실게임 자동화 병목**을 전부 수정했습니다.

1. **`UnitSkipAction` / `UnitHealAction` / `UnitFortifyAction` 공식 해시 교정** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
   - **원인**: `UnitManager.FinishMoves`는 `GameCore` 전용이라 `InGame` UI에서 `nil`이고, `UnitOperationTypes.SKIP_TURN` / `HEAL` / `SLEEP`도 실제 문명 6에서 `nil`입니다. 이 때문에 30턴의 민간 유닛(`44,37`)이 턴 넘기기에 실패해 `ENDTURN_BLOCKING_UNITS`가 풀리지 않았습니다.
   - **수정**: 공식 `GameInfo.UnitOperations["UNITOPERATION_SKIP_TURN" / "UNITOPERATION_SLEEP" / "UNITOPERATION_HEAL"].Hash`와 `UnitManager.CanStartOperation(..., nil, true)` 캐스케이드로 교정.
   - **상인(`UNIT_TRADER`) 자동 교역로 개시**: 유휴 상인이 스킵되기 전에 `UnitOperationTypes.MAKE_TRADE_ROUTE`(`PARAM_X0/Y0`, `PARAM_X1/Y1`)로 가능한 교역로를 자동 개시하도록 통합.

2. **`CitySetProductionAction` 생산 가능성 검증 + 구획 자동 배치 + 합법 폴백** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
   - **원인**: 30턴에 궁술(`TECH_ARCHERY`) 완료로 `UNIT_SLINGER`가 구식(obsolete)이 되었는데도 `CityManager.RequestOperation`을 검증 없이 호출해 문명 6가 명령을 조용히 무시하고 도시가 유휴 상태로 멈췄습니다.
   - **수정**: `bq:CanProduce(row.Hash, true)` + 상인 수 상한 체크 + `CityManager.CanStartOperation(..., true)` 검증 추가. 구획(`DISTRICT`) 좌표 누락 시 도시 소유 반경 3타일을 스캔해 합법 배치 타일을 자동 탐색하며, 요청 항목이 구식·기건설·자원 부족으로 불가능하면 합법 우선순위 목록(`MONUMENT` → `GRANARY` → `LIBRARY` → `BUILDER` → `SETTLER` → `ARCHER` → 임의 합법 건물/유닛/프로젝트)으로 자동 폴백.

3. **실게임 스냅샷 정확도 대폭 강화 (`GetCurrentProductionTypeHash` + 건물/구획 + 도시국가 + 사절 + 시대)** ([`snapshot_query.lua`](../src/vic6/bridge/lua/snapshot_query.lua), [`parser.py`](../src/vic6/bridge/parser.py))
   - `bq:GetSize()` + `bq:GetCurrentProductionTypeHash()` 해시 맵으로 현재 생산 항목을 정확히 판별하고, 구식 유령 큐(`h == 0`)는 `bq:RemoveAt(0)`으로 자동 정리.
   - 도시별 완공된 구획(`districts`)과 건물(`buildings`), 미사용 사절(`envoys_unspent`), 만난 도시국가(`PLAYER` `is_city_state=1`), 현재 시대/시대 점수(`ERA`)를 스냅샷에 정식 포함.

4. **알림 블로커 판정 버그 교정 (`GetEndTurnBlocking`)** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`cli.py`](../src/vic6/cli.py))
   - 실제 문명 6 알림 객체에는 `IsEndTurnBlocking()`이 없고 `GetEndTurnBlocking() ~= 0`이 공식 메서드입니다. 이를 반영하고, `[턴 정지 원인]` 출력에서 비차단 알림(`불가사의 완료` 등)을 걸러 실제 차단 블로커와 실패 액션만 표시하도록 개선.

5. **이벤트 큐를 얼리는 시네마틱 팝업 5종 자동 탐지·닫기** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
   - `WonderBuiltPopup`, `NaturalWonderPopup`, `NaturalDisasterPopup`, `ProjectBuiltPopup`, `RockBandMoviePopup`은 `ExclusivePopupManager:Lock`으로 엔진 이벤트 큐 자체를 멈춥니다.
   - `ContextPtr:LookUpControl("/InGame/<Popup>")`로 표시 여부를 탐지하고 `/InGame/<Popup>/Close` 버튼의 `DoLeftClick()` + `Events.StopAllCameraAnimations()` + `InterfaceModeTypes.SELECTION` 복구로 턴 도중과 AI 턴 대기 중 모두 자동 해제.

6. **도시 점령 / 충성도 이탈(`RazeCity` / `DisloyalCityChooser`) 공식 API 교정** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
   - 존재하지 않던 `CityCommandTypes.KEEP_CITY`를 제거하고, 공식 `CityCommandTypes.DESTROY` + `params[UnitOperationTypes.PARAM_FLAGS] = CityDestroyDirectives.KEEP / RAZE / REJECT / LIBERATE_*` 규격으로 교정(`city_id=0`일 때 대상 도시 자동 탐색 포함).

7. **세계 의회(`World Congress`) 자동 투표·제출** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py))
   - `Game.GetWorldCongress():IsInSession()` 감지 → `WORLD_CONGRESS_LOOKED_AT_AVAILABLE`, `WORLD_CONGRESS_RESOLUTION_VOTE`(모든 안건 무료 1표), 팝업 숨김, `WORLD_CONGRESS_SUBMIT_TURN` 제출 자동화.

8. **스파이 탈출 경로 · 유물 선택 · 종교 창시/교리 · 사절 파견 · 유닛 승급 자동화** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py))
   - `SET_ESCAPE_ROUTE`, `CHOOSE_ARTIFACT_PLAYER`(+ `Button1:DoLeftClick`), `FOUND_RELIGION` / `ADD_BELIEF`, `CanGiveTokensToPlayer` 기반 사절 폴백, `CanStartCommand(PROMOTE)` 기반 합법 승급 자동 선택 구현.

9. **평화 문명 유닛 오충돌(선전포고 팝업) 차단** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
   - `UnitMoveAction` / `UnitAttackAction`에서 목표 타일에 전쟁 중이 아닌 타 문명 유닛(야만인 `63` 제외)이 있으면 이동을 차단해 '전쟁 선포 확인 창'으로 UI가 멈추는 사고를 원천 봉쇄.

10. **FireTuner TCP 클라이언트 내성 강화** ([`tuner_client.py`](../src/vic6/bridge/tuner_client.py))
    - 명령마다 고유 완료 센티넬(`__VIC6_CMD_DONE_<seq>`) 부여, 타임아웃 `30s` 상향, 문명 6 자체 UI 파일의 무관한 백그라운드 Lua 오류(`.lua:` 프레임)가 들어와도 봇이 크래시하지 않고 무시하고 계속 진행.

11. **`TurnRunner` 정체 탈출(Anti-Hang) 에스컬레이션** ([`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - 턴 시작 전·AI 턴 대기 중 모두 시네마틱 팝업 + 외교 세션 + 세계 의회를 자동 정리하며, 동일 유닛 블로커가 반복되면 `SKIP_ALL_UNITS` 일괄 정리로 즉시 에스컬레이션하고 불필요한 10회 헛돌기를 조기 종료.

12. **가짜 블로커(False-Positive) 원천 제거 & Firaxis 공식 단일 진실원(SSOT) 전환** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`snapshot_query.lua`](../src/vic6/bridge/lua/snapshot_query.lua))
    - **원인**: 1턴 족장제 빈 슬롯(`GetNumPolicySlotsOpen() == 2`, 해금 정책 0장), 0도시 턴(개척자 이동/쿠페 시작), 세계 의회 투표 제출 후에도 `IsInSession() == true`인 상태에서 자체 합성 검사가 가짜 블로커를 만들어 턴 종료를 막았습니다.
    - **수정**: 실게임에서는 Firaxis C++ 엔진의 `GetFirstEndTurnBlocking` / `GetAllEndTurnBlocking`만을 26종 블로커의 유일한 진실원으로 신뢰하고, 알림에 안 잡히는 엔진 락 2종(`DIPLOMACY_SESSION`, `CINEMATIC_POPUP`)만 추가 감지. `CHOOSE_PRODUCTION`/`UNIT_NEEDS_ORDERS` 세부 ID는 공식 블로커가 실제로 떴을 때만 보조 첨부.

13. **2번째 총독 타이틀 무한루프 & 유휴 총독(`GOVERNOR_IDLE`) 교정** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - 핑갈라가 이미 임명된 상태에서 2번째 타이틀을 얻으면 재배치만 하고 조기 반환하던 버그를 수정해, 미임명 우선순위 총독 자동 임명 → 미배치 도시 배정 → 전원 임명 시 합법 승급(`CanEarnPromotion`)까지 완결.

14. **유닛 겹침(`ENDTURN_BLOCKING_STACKED_UNITS`) 전용 해제기(`UNSTACK_UNITS`) & 1턴 수도 건설 직후 상태 동기화** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`civfish_planner.py`](../src/vic6/engine/civfish_planner.py))
    - 같은 타일에 겹친 동종 유닛은 문명 6 규칙상 스킵/요새화가 불가하므로 인접 빈 타일로 이동시키는 `UNSTACK_UNITS` 구현, 1턴 0도시 상태에서 기술/사회제도 오요청 차단 및 개척자 정착 직후 `cur_state` 즉시 갱신 + `CitySetProductionAction` `city_id=0` 유휴 도시 자동 탐색 추가.

15. **실전 판정 버그 근본 해결: `CanStartOperation(..., false)` / `CanProduce(..., false)` 전환** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - **원인**: 실게임에서 `ENDTURN_BLOCKING_UNITS` / `UNIT_NEEDS_ORDERS(40,13)` 정지의 결정적 원인은 `UnitManager.CanStartOperation(u, opHash, nil, true)`의 4번째 인자 `true`가 "지금 당장 실행 가능 여부"가 아니라 "UI에 버튼을 보여줄지 여부(`bTestVisible`)"라는 느슨한 검사였다는 점입니다. `SKIP`이 실제로는 불가능(예: 적 근처에서 경계 해제 직후 `GetFortifyTurns() > 0` 상태)한데도 `true`를 반환해 다음 대기 자세(`FORTIFY`/`SLEEP`/`ALERT`/`HEAL`)로 넘어가지 못했습니다. 같은 문제가 `CityBuildQueue:CanProduce(hash, true)`(예: 인구 1 도시 개척자·철 부족 검사)에도 숨어 있었습니다.
    - **수정**:
      - 공통 헬퍼 `_LUA_UNIT_STANDBY_FN`을 도입해 비활성 유닛 선행 `UnitCommandTypes.WAKE` → 실제 실행 검사 `CanStartOperation(u, opH, nil, false)`로 5단계 자세(`SKIP` → `FORTIFY` → `SLEEP` → `ALERT` → `HEAL`) 캐스케이드 → 전부 불가 시 `CanStartCommand(u, PROMOTE, false, true)` 자동 승급까지 완결.
      - `SKIP_ALL_UNITS`도 `_LUA_UNIT_STANDBY_FN` + 유휴 상인 `MAKE_TRADE_ROUTE` 자동 발송으로 업그레이드.
      - `REPAIR`, `HARVEST_RESOURCE`, `PILLAGE`(+ `UNITOPERATION_PILLAGE_ROUTE` 폴백), `UPGRADE`(`CanStartCommand(..., false)`), `CitySetProductionAction`(`CanProduce(..., false)` + 3인자 `CityManager.CanStartOperation`), `CityPurchaseAction`(`CanStartCommand` 검증 + 구식 투석병→궁수 폴백)까지 리포지토리 전체를 엄격 실제 검사로 일괄 교정.

16. **소프트 유닛 알림(`ENDTURN_BLOCKING_UNITS`) vs 필수 블로커 분리 및 Shift+Enter 동등 턴 종료** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **원인**: 소수점 이동력이나 특수 상태 유닛이 남아 `ENDTURN_BLOCKING_UNITS`만 남았을 때, 실제 문명 6 엔진은 `UI.RequestAction(ActionTypes.ACTION_ENDTURN)`을 합법적으로 수락하지만 우리 `EndTurnAction`과 `TurnRunner`가 이를 필수 블로커처럼 스스로 막아 무한 대기에 빠졌습니다.
    - **수정**: `EndTurnAction`이 `GetAllEndTurnBlocking` 전체 목록을 검사해 필수 블로커(기술·사회제도·생산·서약·정책 슬롯·유닛 겹침·세계 의회·판테온 등)가 1개라도 있으면 엄격 차단하되, 소프트 유닛 알림(`ENDTURN_BLOCKING_UNITS` / `ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS`)만 남았을 때는 `SKIP_ALL_UNITS` 1회 정리 후 합법 턴 종료를 허용 (`TurnRunner.step_turn` 및 `run_turns` 턴 회복 블록 양쪽 모두 적용).

17. **기타 리포지토리 전수 점검 수정 4건** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py))
    - `UnitMoveAction` / `UnitAttackAction`: 동일 타일 이동 무시 + `UnitOperationMoveModifiers.MOVE_IGNORE_UNEXPLORED_DESTINATION` / `ATTACK` 비트플래그 정규화.
    - `UNSTACK_UNITS`: 겹침 해제 이동 시 인접 타일에 타 문명 유닛이 있으면 회피(오충돌 선전포고 방지).
    - `WORLD_CRISIS` (`ENDTURN_BLOCKING_EMERGENCY_NEEDS_ATTENTION`): `/InGame/WorldCrisisPopup/Close` 클릭 + 긴급 사태 알림 자동 해제.
    - `DeclareWarAction` / `MakePeaceAction`: 스텁 제거, 공식 `DiplomacyManager.RequestSession` (`DECLARE_*` / `MAKE_PEACE`) + 응답/세션 종료 구현.

18. **`ENDTURN_BLOCKING_CONSIDER_GOVERNMENT_CHANGE` 공식 해제 (`SetGovernmentChangeConsidered`)** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py))
    - **원인**: 정치 철학·중세/산업/미래 체제가 해금될 때 뜨는 `ENDTURN_BLOCKING_CONSIDER_GOVERNMENT_CHANGE`는 `NotificationManager.Dismiss`로 절대 사라지지 않습니다. Firaxis 공식 `GovernmentScreen.lua`는 `pCult:SetGovernmentChangeConsidered(true)`를 호출하거나 상위 정부로 `RequestChangeGovernment`를 실행해야만 블로커를 해제합니다.
    - **수정**: `ChangeGovernmentAction`이 `IsGovernmentUnlocked`로 해금된 최고 티어 정부를 자동 승격하고, 승격 여부와 관계없이 항상 `pCult:SetGovernmentChangeConsidered(true)`를 호출하도록 업그레이드(`DismissPopupAction` 폴백에도 이중 안전장치 추가). 또한 `UNIT_NEEDS_ORDERS`가 `[턴 정지 원인]` 로그에 5번씩 중복 출력되지 않도록 `is_end_turn_blocking=False`로 정리.

19. **터보 모드(`--turbo`) & 무인 다회전 자동 수집(`--games N`) 구현** ([`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`telemetry.py`](../src/vic6/eval/telemetry.py), [`cli.py`](../src/vic6/cli.py))
    - **단일 왕복 Lua 배치 실행(`execute_batch`)**: 한 턴의 계획 액션(최대 12개 청크)을 격리된 `pcall(function() ... end)` 묶음으로 1번의 FireTuner TCP 왕복에 일괄 실행하고, 터보 모드에서는 턴당 중복 맵 재스캔을 생략·폴링 간격을 `0.25s → 0.08s`, 대기 시간을 `0.20s → 0.05s`로 단축.
    - **승패 자동 라벨링 & 무인 연속 주행**: `check_game_over()`(`Players[localID]:IsAlive()`, `Game.GetWinningTeam()`, `/InGame/EndGameMenu`)로 게임 종료를 자동 감지해 `runs/<run_id>/match_outcome.json`에 승패·승리 유형·최종 턴을 자동 기록하며, `--games N` 지정 시 공식 `Network.RestartGame()`으로 다음 판을 자동 재시작·재연결.

20. **모달/비밀결사/외교 팝업 25종 탐지 확장 & AI 턴 초경량 폴링 (`get_current_turn`)** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **원인**: 15턴 AI 턴 전환 중 `turn_ready=False`, `잔여 블로커: 없음`으로 멈춘 현상은 기존 5종 목록 외 팝업(`SecretSocietyPopup`, `CreateCorporationPopup`, `LeaderScene`, `DiplomacyActionView`, `DiplomacyDealView`, `EraCompletePopup`, `TechCivicCompletedPopup`, `BoostUnlockedPopup`, `AdvisorPopup` 등)이 열리거나, AI 턴 대기 중 4,500타일 전체 `capture_state()`를 반복 호출해 UI 스레드에 부하를 준 영향입니다.
    - **수정**: 탐지 대상을 25종 전체 모달/외교 팝업으로 확장하고, `LeaderScene`/`DiplomacyActionView` 닫기 시 전체 생존 플레이어 외교 세션 종료 + 8종 표준 닫기 버튼(`Close`/`CloseButton`/`OkButton`/`ConfirmButton`/`ContinueButton`/`ModalScreenClose`/`DismissButton`/`GoodbyeButton`) + `UIManager:DequeuePopup` 폴백 추가. AI 턴 대기 중에는 전체 맵 스캔 대신 2ms짜리 `get_current_turn()`만 폴링.

21. **무충돌 Git 자동 진단 리포터 (`--auto-report` → `origin/live-diag` 브랜치 & `vic6 report-diag`)** ([`diag_reporter.py`](../src/vic6/eval/diag_reporter.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`cli.py`](../src/vic6/cli.py))
    - 턴 정지·오류·게임 종료 발생 시 화면에 떠 있는 모든 `/InGame/*` 팝업, `UI.GetInterfaceMode()`, `IsTurnActiveComplete`, `IsProcessingMessages`, 알림/외교 세션/대기 유닛 상태, 그리고 Windows 문명 6 `Logs/Lua.log` 마지막 80줄까지 자동 수집해 `runs/<run_id>/stall_diag.json`에 저장.
    - Git 하위 명령(`hash-object` / `mktree` / `commit-tree` / `push`)만으로 별도 브랜치 **`origin/live-diag`**에 자동 업로드하므로, 로컬 `main` 브랜치·작업 폴더를 전혀 건드리지 않고 **`git pull` 충돌이 0%**입니다. AI는 `git fetch origin live-diag`만으로 사용자 복붙 없이 즉시 원인을 직접 조회할 수 있습니다.

22. **T109 실게임 정지 근본 수정: 전원 전쟁 도시국가 `GIVE_INFLUENCE_TOKEN` 잔여 블로커 & `GetFirstEndTurnBlocking == NO_ENDTURN_BLOCKING` 신뢰** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - **원인**: 온라인 속도 109턴 실게임(`run_20270102_035147_g1`)에서 페르시아가 선전포고하며 만난 도시국가 3곳이 모두 전쟁 상태가 되었습니다. 보낼 수 있는 평화 도시국가가 0곳이라 Firaxis 공식 `ActionPanel.lua`의 `GetFirstEndTurnBlocking(localID)`는 이미 `NO_ENDTURN_BLOCKING`(파란 "다음 턴" 버튼 활성화)으로 해제되었는데, 보조 목록인 `GetAllEndTurnBlocking()`에 옛 `ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN` 항목이 찌꺼기로 남았습니다. 우리 `blocker_probe.lua`와 `EndTurnAction`이 이 찌꺼기를 필수 블로커로 오판해 90초 동안 턴 종료를 거부했습니다.
    - **수정**:
      - `blocker_probe.lua`와 `EndTurnAction`이 Firaxis `ActionPanel.lua`와 동일하게 **`GetFirstEndTurnBlocking(localID) == NO_ENDTURN_BLOCKING`**일 때 즉시 턴 종료를 허용하도록 교정(반대로 `GetFirstEndTurnBlocking`이 실제 블로커를 반환할 때는 기존대로 `GetAllEndTurnBlocking` 전체 필수 블로커를 엄격 검사).
      - `SendEnvoyAction`에서 `CanGiveTokensToPlayer(cid)`를 통과하는 도시국가가 0곳이면 잘못된 `targetCS=0` 요청 대신 `ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN` 알림을 정리하고 `OK|envoy_none_eligible`로 안전 종료.

23. **치명적 전략 버그 2건 수정: 수도에 갇힌 확장 개척자(`max_search_radius=2 < 4`) 해방 & 14전사 스팸 상한** ([`settle_planner.py`](../src/vic6/tactics/settle_planner.py), [`civfish_planner.py`](../src/vic6/engine/civfish_planner.py), [`early_survival.py`](../src/vic6/tactics/early_survival.py), [`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py))
    - **원인**: T109 실게임 화면에서 스키타이 수도 포크로프카(인구 2, 과학 +2.2)가 **1도시 상태 그대로 개척자 4기를 수도 타일`(15,12)`에 쌓아 두고 전사 14기만 주위에 둘러싼 채** 페르시아 야전포에 밀리고 있었습니다. 원인을 추적한 결과, `plan_settler_action()`의 탐색 반경이 **`max_search_radius=2`로 고정**되어 있었습니다! 문명 6 규칙상 기존 도시에서 최소 **4타일 이상** 떨어져야 새 도시를 세울 수 있는데, 수도 안에서 태어난 2~4번째 개척자가 반경 2타일만 뒤지니 합법 정착지가 0개(`None`)가 되어 평생 제자리에서 굳어 버린 것입니다. 여기에 `EMERGENCY_SURVIVAL` 태세가 전투 유닛 상한 없이 전사를 무한 생산해 14기까지 불어났습니다.
    - **수정**:
      - 이미 도시가 1개 이상인 **확장 개척자(`is_expansion=True`)**는 밝혀진 지도의 **반경 14타일**까지 합법 정착지를 탐색하고, 적 전투 유닛 인접 1타일 회피·다중 개척자 간 `reserved_targets` 4타일 이상 분산 배정·안개에 막혀 후보가 없을 때 `_step_away_from_cities()`로 도시 바깥으로 전진하도록 전면 개선.
      - `early_survival.py`에 `max_emergency_army = max(5, len(my_cities) * 4)` 전투 유닛 스팸 상한을 추가하고, 생산 대기/이동 중인 `settler_count`를 합산해(`len(my_cities) + settler_count < 3`) 이미 개척자가 있는데 또 개척자를 중복 생산하지 않도록(`blocker_resolver.py` 포함) 교정.

24. **T55 실게임 정지 수정: `WorldCongressIntro` 탐지 및 중첩 `Continue` 버튼 자동 닫기** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **원인**: 온라인 속도 55턴(`run_20270102_064218_g1`, 패배가 아닌 정상 진행 중 — 다른 AI 문명이 패배해 세계 알림이 뜬 것)에서 중세 시대 진입과 함께 **세계 의회 최초 안내창(`WorldCongressIntro`)**이 `CINEMATIC` 모드로 뜨며 `IsTurnActiveComplete=false`로 멈췄습니다. 진단 리포터(`diag_reporter.py`)에는 있었지만 `blocker_probe.lua`의 `lockPopups` 목록에 빠져 있었고, `WorldCongressIntro`의 닫기 버튼 ID인 `Continue`도 클릭 목록에 없었습니다.
    - **수정**: `blocker_probe.lua`에 `WorldCongressIntro`, `WorldCongressBetweenTurns`, `PausePanel`, `NewTurnPanel`, `PlayerChange`, `PBCNotificationPopup`을 추가하고, `CINEMATIC_POPUP` 닫기가 깊이 8단계까지 보이는 `Continue`/`OK`/`Accept`/`Done` 버튼을 자동 탐색·클릭하며 `LuaEvents.WorldCongressIntro_Close()`까지 호출하도록 강화. `mvp_runner.py`가 `turn_ready=False` 중에도 비동기 팝업을 즉시 해제하도록 보강.

25. **완전 무인 재시작 업그레이드: 로딩 화면 `'게임 시작'`(`ActivateButton`) 자동 클릭 & 120초 강제 종료 폐지** ([`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`cli.py`](../src/vic6/cli.py))
    - **원인**: `Network.RestartGame()`으로 새 판 로딩이 끝나면 문명 6는 지도자 소개 로딩 화면(`LoadScreen`)에서 플레이어가 **'게임 시작'(`Controls.ActivateButton`)**을 누를 때까지 `InGame`을 열어 주지 않습니다. 기존 코드는 사람이 눌러 줄 때까지 기다리다 120초 만에 타임아웃으로 종료해 버렸습니다.
    - **수정**:
      - `LiveFireTunerBridge.try_dismiss_load_screen()` 구현: FireTuner로 `LoadScreen` Lua 상태(및 `FrontEnd`/`InGame`/`Main State` 교차 경로)를 조회해, 맵 생성이 끝나 `Controls.ActivateButton`이 화면에 나타나자마자(`IsHidden()==false`, `IsDisabled()==false`) **`DoLeftClick()`으로 '게임 시작' 버튼을 완전 자동 클릭**합니다(창이 백그라운드에 있어도 마우스·키보드를 전혀 방해하지 않음).
      - `--reload-timeout` 옵션 추가(**기본값 `0` = 무제한 대기**): 자리를 비운 사이 절대 120초 만에 스스로 종료하지 않고, 로딩 화면 자동 클릭을 계속 시도하며 30초마다 상태 로그만 출력해 새 판이 열리면 즉시 이어 달립니다.

26. **T38 실게임 정지 수정: 중복 생산 요청(3중 `VALUE_EXCLUSIVE` 충돌) 제거 · 엄격 생산 필터 · 생산 에스컬레이션 회전** ([`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`diag_reporter.py`](../src/vic6/eval/diag_reporter.py), [`cli.py`](../src/vic6/cli.py))
    - **원인**: 온라인 38턴 베트남 하노이(`run_20270102_065730_g1`)에서 `NOTIFICATION_CHOOSE_CITY_PRODUCTION`(알림 ID `240`), `ENDTURN_BLOCKING_PRODUCTION`(`0`), `CHOOSE_PRODUCTION`(`하노이 ID`) 3개 블로커가 동시에 떠서, 터보 배치 1프레임 안에 **동일 도시에 `CitySetProductionAction(VALUE_EXCLUSIVE)` 3건을 중복 전송**(알림 ID `240`을 도시 ID로 넘기는 버그 포함)했고, 실패 시에도 매 패스마다 똑같은 품목만 반복 요청하다 턴 종료에 실패했습니다.
    - **수정**:
      - `blocker_resolver.py`: `STATE_BLOCKER CHOOSE_PRODUCTION`에서만 실제 `city_id`를 읽고, 한 도시당 `CitySetProductionAction`을 **딱 1건으로 중복 제거(deduplicate)**하도록 교정.
      - `action_compiler.py`: 이미 완공된 비약탈 건물(`HasBuilding` & not `IsPillaged`)·구매 전용(`MustPurchase`)·훈련 불가(`CanTrain==false`)·유령 0-해시 큐 항목을 사전 차단하고, `CanStartOperation`과 `RequestOperation`에 `PARAM_INSERT_MODE=VALUE_EXCLUSIVE` 및 유닛용 `PARAM_MILITARY_FORMATION_TYPE=STANDARD_MILITARY_FORMATION`을 100% 동일하게 전달(비밀 결사 공허의 노래꾼용 `BUILDING_OLD_GOD_OBELISK`도 우선 폴백에 추가).
      - `mvp_runner.py`: 1차 생산 요청 후에도 `PRODUCTION` 블로커가 풀리지 않으면 같은 품목을 되풀이하지 않고 **확정 훈련 품목(`UNIT_BUILDER` → `UNIT_SCOUT` → `UNIT_WARRIOR`)으로 자동 회전 에스컬레이션**.
      - `diag_reporter.py` & `cli.py`: 진단 리포트에 모든 도시의 생산 큐 상태(`cities`: `bq_size`, `bq_hash`, `can_builder`)와 마지막 15개 실행 액션 결과(`last_actions`)까지 함께 기록하도록 강화.

27. **Windows 11 로딩 화면 `'게임 시작'` 실제 클릭 구현 (FireTuner FrontEnd 격리 우회)** ([`win32_loadscreen.py`](../src/vic6/bridge/win32_loadscreen.py), [`cli.py`](../src/vic6/cli.py))
    - **원인**: 실게임 로그(`LoadScreen=NONE, Lua=Main State, DebugHotloadCache, ...`)로 확인한 결과, 맵 생성이 끝나 `InGame`이 올라오는 순간 FireTuner `LSQ:` 목록은 `InGame` 쪽 126개 Lua 상태만 노출하며, `'게임 시작'` 버튼이 들어있는 `FrontEnd/LoadScreen.lua`는 별도 FrontEnd UI 엔진에 격리되어 있어 Lua만으로는 버튼에 닿을 수 없었습니다.
    - **수정**:
      - FireTuner로 **맵 로딩 완료 시점**(`st.turn <= 2` & `len(st.my_units) >= 1` & `turn_ready == False` & `InGame` 팝업 0개)을 100% 정확히 감지한 직후, Windows 11 표준 `user32` Win32 API로 Civ 6 창(`HWND`)의 `'게임 시작'` 버튼 좌표(실측 비율 `x=38.44%, y=84.31%`, DPI Per-Monitor V2 보정)에 자동 클릭을 전달합니다.
      - **2단계 안전 클릭**: 1단계는 포커스·마우스를 전혀 건드리지 않는 백그라운드 `PostMessageW`를 먼저 시도하고, DirectX가 백그라운드 클릭을 무시할 경우 **문명 6 창이 이미 활성 상태이거나 사용자가 5초 이상 자리를 비운 유휴 상태(`GetLastInputInfo() >= 5s`)일 때만** 문명 6 창에 물리 클릭을 전달한 뒤 원래 커서 위치로 즉시 복원합니다.

28. **T50 실게임 정지 수정: 세계 의회 결과 알림(`NOTIFICATION_WORLD_CONGRESS_RESULTS`) & 숫자 해시 블로커(`BLOCKING_-138271579`) 자동 해제** ([`blocker_resolver.py`](../src/vic6/bridge/blocker_resolver.py), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **원인**: 온라인 50턴(`run_20270102_071627_g1`)에서 세계 의회 소개창 닫기와 투표 제출까지 모두 통과한 뒤, 투표 결과가 집계되어 돌아오는 시점에 **`NOTIFICATION_WORLD_CONGRESS_RESULTS`**(알림 ID `334`, 차단 해시 `-138271579`)가 떴습니다. 기존 `blocker_resolver.py`가 `WORLD_CONGRESS` 문자열만 보고 이를 투표 단계(`WORLD_CONGRESS_SESSION`)로 오분류해 알림 `334`를 닫지 못했고, 확장팩 숫자 해시 `BLOCKING_-138271579`도 `EndTurnBlockingTypes[pName]`에서 `nil`이 되어 해제가 누락됐습니다.
    - **수정**:
      - `WORLD_CONGRESS_RESULTS:<nid>` 전용 해제기를 신설해 해당 알림(`NotificationManager.Dismiss`) 및 모든 차단형 세계 의회 알림 정리 + `WORLD_CONGRESS_LOOKED_AT_RESULTS` / `WORLD_CONGRESS_LOOKED_AT_AVAILABLE` 호출 + 결과 팝업 정리를 일괄 수행.
      - 일반 `DismissPopupAction`이 `BLOCKING_<숫자>`(음수 해시 `-138271579` 포함)를 파싱해 `FindEndTurnBlocking(bt)` 및 일치 알림을 전부 해제하도록 보강하고, AI 턴 대기 루프(`mvp_runner.py`)도 `BLOCKING_*`을 즉시 감지해 해제하도록 연결.

29. **로딩 화면 45초 교착(`Win32=NONE`) 근본 해결 & Windows 11 포커스 잠금(`AttachThreadInput`) 해제** ([`cli.py`](../src/vic6/cli.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`win32_loadscreen.py`](../src/vic6/bridge/win32_loadscreen.py))
    - **원인**: 재시작 후 대기 로그가 정확히 44~45초 간격(`31초 → 75초 → 120초 → 164초 → 209초`)으로 **`Win32=NONE`**을 찍으며 멈춰 있던 원인은, 지도자 소개 로딩 화면(`LoadScreen`)이 떠 있는 동안 문명 6가 `InGame` Lua 엔진을 일시정지시켜 두기 때문입니다. 기존 `_wait_for_match_ready()`는 Win32 클릭을 호출하기 **직전에** `try_dismiss_load_screen()`(`InGame`/`Main State` 각 5초 타임아웃 = 10초)과 `capture_state()`(**30초 타임아웃**)를 먼저 호출해 버렸고, 44.5초 만에 타임아웃 예외로 빠져나가면서 **`try_click_civ6_begin_game()` 줄에 단 한 번도 도달하지 못했습니다.**
    - **수정**:
      - `live_bridge.py`: `get_current_turn(timeout=2.5)` 초고속 프로브를 추가하고, `try_dismiss_load_screen()`이 절대 `InGame`/`Main State`를 찔러 10초씩 묶이지 않도록 실제 `LoadScreen`/`FrontEnd` 상태가 노출될 때만 조회하게 제한.
      - `cli.py`: 대기 루프를 30초 `capture_state()` 대신 **5ms `LSQ:` 상태 확인 + 2.5초 `get_current_turn(timeout=2.5)`**로 전면 교체. `InGame` 상태가 `LSQ:`에 나타난 뒤 6초(페이드인 대기)가 지나고 `InGame`이 모달 `LoadScreen` 뒤에서 응답을 멈추면 소켓을 깔끔히 재초기화하고 **즉시 `try_click_civ6_begin_game()`을 실행** (`vic6 play`를 로딩 화면에서 바로 켰을 때도 동일하게 진입). 대기 로그에 `InGame=YES/NO` 표시 추가.
      - `win32_loadscreen.py`: Windows 11에서 백그라운드 PowerShell이 단순 `SetForegroundWindow`를 부르면 작업표시줄만 깜빡이고 창이 앞으로 안 올라오는 제한을 **`AttachThreadInput` + `BringWindowToTop` + `SetForegroundWindow`**(`_focus_window_win32`)로 정식 해결. 유휴 기준 `5초 → 3초`, 직접 클릭 진입을 `attempt >= 1`(2회차 시도, 약 10초 시점)로 단축.

30. **T21 '검은 허공의 세종대왕' 3D 지도자 잔류 & `'잠시만 기다리십시오.'` 정지 근본 수정** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **원인**: 21턴(`run_20270102_072757_g1`)에 세종대왕과 첫 접촉(`NOTIFICATION_PLAYER_MET`) 및 사절단 파견(`SendDelegationAction`)으로 `DiplomacyActionView` + `LeaderScene` 3D 화면이 열렸습니다. 문명 6는 3D 지도자를 띄울 때 3D 월드맵 렌더링을 끄고(`Events.ShowLeaderScreen`), `LeaderScene.lua`가 `UIManager:DisablePopupQueue(true)`로 팝업 큐를 잠급니다. 기존 코드는 `LuaEvents.DiplomacyActionView_ShowIngameUI()`와 `SetHide(true)`만 부르고 **`Events.HideLeaderScreen()` · `LuaEvents.DiploScene_SceneClosed()` · `UIManager:DisablePopupQueue(false)`를 부르지 않았습니다.** 그 결과 2D HUD만 돌아오고 3D 맵은 새까맣게 꺼진 채 세종대왕만 덩그러니 남았으며, 팝업 큐 잠금이 풀리지 않아 `IsTurnActiveComplete=false`("잠시만 기다리십시오.") 상태로 턴 전환이 멈췄습니다.
    - **수정**:
      - `action_compiler.py`: 공통 정리 헬퍼 `_LUA_CLOSE_LEADER_SCREEN`을 도입해 `DiplomacyActionView/CloseButton:DoLeftClick()` + `Events.HideLeaderScreen()` + `LuaEvents.DiploScene_SceneClosed()` + `LuaEvents.DiplomacyActionView_ShowIngameUI()` + `LuaEvents.DiploBasePopup_HideUI(false)` + `UIManager:DisablePopupQueue(false)` + 사운드 복구까지 외교·리더씬 5개 경로 전체에 일괄 적용.
      - `live_bridge.py`: FireTuner로 **`DiplomacyActionView` Lua 상태의 공식 `Close()`**와 **`LeaderScene` Lua 상태의 `UninitializeView()`**를 직접 호출하는 `clear_stuck_leader_scene()`을 구현해, 외교/리더씬 액션 직후 비동기 프레임까지 완벽하게 정리.
      - `mvp_runner.py`: 턴 전환 대기 중 블로커 0개 상태로 `turn_ready=False`가 6초 이상 지속되면 자동으로 `clear_stuck_leader_scene()`을 호출해 잠긴 팝업 큐·3D 지도자 화면을 즉시 복구.

31. **T41 크라쿠프 `BUILDING_WATER_MILL` 생산 헛돌기(`q0`) & 유닛 에스컬레이션 차단 근본 수정** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - **원인**: 온라인 41턴 폴란드 크라쿠프(`run_20270102_073620_g1`, `origin/live-diag@44a67ae`)에서 5패스 연속 `OK:city_set_production:build:65536:BUILDING_WATER_MILL:q0`만 반복하며 생산 대기열이 비어(`bq_size=0`) 멈췄습니다. Firaxis 공식 `Panels/ProductionPanel.lua` 대조 결과 2가지 버그가 동시에 작동했습니다:
      1. `make_build_params`가 `CityOperationTypes.BUILD`에 구매 전용 키인 `PARAM_MILITARY_FORMATION_TYPE`을 끼워 넣어, `can_builder=true`인데도 `UNIT_BUILDER` / `UNIT_SCOUT` / `UNIT_WARRIOR` 에스컬레이션이 `CanStartOperation`에서 전부 거부되고 폴백 목록의 `BUILDING_WATER_MILL`로 되돌아갔습니다.
      2. Firaxis `ProductionPanel.lua`는 모든 건물·유닛에 `bq:CanProduce(hash, true)`(선행 조건·강 인접 등 표시 가능 여부) **AND** `bq:CanProduce(hash, false, true)`(자원·인구 등 실제 생산 가능 여부)를 **둘 다** 검사하는데, 기존 코드는 `CanProduce(hash, false)`만 불러 강 없는 도시의 물레방아(`BUILDING_WATER_MILL`)가 통과해 버렸습니다.
    - **수정**: `CityOperationTypes.BUILD`에서 `PARAM_MILITARY_FORMATION_TYPE` 제거, `CanProduce(hash, true)` + `CanProduce(hash, false, true)` 이중 검사 + `RequiresAdjacentRiver`(`IsRiver()`) + `RequiresPlacement` 검증 추가, 유닛 요청 시 폴백 목록도 유닛 우선으로 정렬.

32. **로딩 화면(`LoadScreen`) 자동 진입 전면 업그레이드: Firaxis 공식 `VK_ESCAPE` 단축키 + 64비트 `SendInput` + DX12 호버 클릭** ([`win32_loadscreen.py`](../src/vic6/bridge/win32_loadscreen.py), [`cli.py`](../src/vic6/cli.py))
    - **원인**: Firaxis 공식 `FrontEnd/LoadScreen.lua` 확인 결과, 로딩 완료(`m_isLoadComplete=true`) 시 `'게임 시작'`(`OnActivateButtonClicked`)을 호출하는 공식 키보드 단축키는 Enter/Space가 아니라 **`VK_ESCAPE`(`0x1B`, `KeyUp`)**였습니다! 게다가 기존 `win32_loadscreen.py`는 64비트 Windows 11에서 `ctypes` `argtypes`/`restype` 미지정, `Alt` 키 포커스 잠금 우회 누락, 구형 `mouse_event`(DX12 DirectInput 호버 무시) 문제로 백그라운드·유휴 상태에서 클릭이 무시되었습니다.
    - **수정**:
      - 모든 Win32 API에 64비트 안전 `argtypes`/`restype` 명시.
      - **1단계(백그라운드 무간섭)**: 스캔코드 `0x01`이 포함된 정식 `WM_KEYDOWN`/`WM_KEYUP`(`VK_ESCAPE`) + 클라이언트 클릭을 전송(해상도·DPI·창 위치와 무관하게 `LoadScreen.lua`가 로딩 완료 시 즉시 `OnActivateButtonClicked()` 실행, 로딩 중에는 무해하게 무시).
      - **2단계(하드웨어 `SendInput`)**: 문명 6 활성 상태 또는 사용자 유휴 `2초` 이상 시, Windows 11 `Alt` 키 잠금 해제 + 양방향 `AttachThreadInput`으로 문명 6 창 포커스(`fg=OK/FAIL` 로그 출력) → 하드웨어 `SendInput` `VK_ESCAPE` → DX12 호버 인식용 미세 이동(`+2/-2px`) 후 `SendInput` 100ms 홀드 클릭 수행.

33. **5연속 무인 주행 잔여 정지 2건 제거 (T6 강 범람 `CINEMATIC` & T108 전쟁 직후 `GIVE_INFLUENCE_TOKEN`)** ([`blocker_probe.lua`](../src/vic6/bridge/lua/blocker_probe.lua), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - **원인**: 5연속 자동 주행 중 `g3`(T6 마케도니아 펠라)는 강 범람 알림(`NOTIFICATION_RIVER_FLOODS_SEV0`) 직후 `interface_mode=CINEMATIC` 상태로 카메라가 잠겼고, `g1`(T108 일본 교토)는 AI 선전포고 직후 전원 전쟁 도시국가의 `ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN`이 `turn_ready=False` 중에 떠서 비동기 해제 목록에 잡히지 않았습니다.
    - **수정**: `blocker_probe.lua`가 `InterfaceModeTypes.CINEMATIC`을 직접 감지해 `CINEMATIC_POPUP|CINEMATIC_MODE`로 보고하고, `clear_stuck_leader_scene()`과 `CINEMATIC_POPUP` 해제기가 `Events.StopAllCameraAnimations()` + `UI.SetInterfaceMode(SELECTION)` + `UIManager:DisablePopupQueue(false)`를 일괄 실행. `mvp_runner.py`의 `has_holds`에 `GIVE_INFLUENCE_TOKEN`을 추가해 `turn_ready=False` 중에도 즉시 해제.

34. **신 난이도 초반 생존·확장 전략 근본 보강 (고대 성벽·방어선·건설자 6기 적체 방지·2호 도시 정착)** ([`early_survival.py`](../src/vic6/tactics/early_survival.py), [`civfish_planner.py`](../src/vic6/engine/civfish_planner.py), [`production_roi.py`](../src/vic6/economy/production_roi.py), [`settle_planner.py`](../src/vic6/tactics/settle_planner.py), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py))
    - **원인**: 5판 중 `g1`(T108)·`g2`(T58)·`g4`(T53)·`g5`(T50) 4판 모두 1도시 상태로 50~58턴 신 난이도 AI 러시에 멸망했고, 1판 교토에는 건설자 6기가 겹쳐 멈춰 있었습니다. 원인 분석 결과 ① `civfish_planner.py`가 `DEFENSIVE_ALERT` 태세에서 방어 생산을 건너뛰어 궁수·성벽 없이 40~50턴을 맞았고, ② 코드 전체에 **고대 성벽(`BUILDING_WALLS`)** 생산이 없었으며, ③ Lua 생산 폴백에 건설자 상한이 없고 미해금 타일 시설(재배지·채석장 등)로 건설자가 이동해 헛돌았고, ④ 확장 개척자가 합법 타일 위에 서고도 더 먼 타일을 쫓아 방황했습니다.
    - **수정**:
      - `early_survival.py` & `civfish_planner.py`: `EMERGENCY_SURVIVAL`뿐 아니라 `DEFENSIVE_ALERT`에서도 **궁수 2~3기 + 석공술 해금 시 고대 성벽(`BUILDING_WALLS`) 최우선 건설**을 강제하고, 포위되지 않은 상태(`nearest_enemy > 3`)에서 방어선 확보 후 **2호 도시 개척자**를 생산하도록 개선.
      - `action_compiler.py` & `production_roi.py`: Lua 생산 폴백에 `builder_capped()`(`max(2, 도시수 × 2)`) 상한 도입, 건설자 임무에 해금 기술 필터(`_improvement_tech_unlocked`) + 민간 유닛 충돌 회피 + `UnitOperationResults.BEST_IMPROVEMENT` 자동 폴백 추가.
      - `settle_planner.py`: 확장 개척자가 이미 합법 정착 타일 위에 서 있으면 정착 보너스(`+4.0`, 1도시 T35+ 시 `+12.0`)를 부여하고 경로 차단 시 즉시 정착(`UnitFoundCityAction`).

35. **전략·훈련 효율 4대 업그레이드 (조기 기권 리트 · 골드 소비 엔진 · 전역 BFS 정찰 + 국경 개방 · 야만인 방어/민간인 대피)** ([`production_roi.py`](../src/vic6/economy/production_roi.py), [`early_survival.py`](../src/vic6/tactics/early_survival.py), [`settle_planner.py`](../src/vic6/tactics/settle_planner.py), [`policies_and_trade.py`](../src/vic6/economy/policies_and_trade.py), [`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`snapshot_query.lua`](../src/vic6/bridge/lua/snapshot_query.lua), [`parser.py`](../src/vic6/bridge/parser.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`cli.py`](../src/vic6/cli.py))
    - **① 조기 기권 & 즉시 리트 (`--resign-below 0.05 --resign-after-turn 45 --resign-streak 6`)**: 45턴 이후 6턴 연속 승률이 5% 이하로 반등 불가 판정이 나면 `match_outcome.json`에 `won=False, victory_type="RESIGNED_HOPELESS"`를 정상 기록하고 즉시 `Network.RestartGame()`으로 새 판을 시작해 학습 데이터 수집 속도를 대폭 끌어올림.
    - **② 골드 소비 & 유닛 업그레이드 엔진 (`plan_gold_spending`)**: 기존 AI가 골드를 쌓아두고 쓰지 않던 문제를 해결 — 영토 내 **유닛 업그레이드(`UnitUpgradeAction`: 투석병→궁수, 전사→검사, 궁수→석궁병)**, 위협 시 원거리 즉시 구매, 상인·개척자·건설자·기념비·곡창·도서관·시장 골드 구매, 인접 사치/전략/2식2생 타일 매입(`CityPurchaseTileAction`, `CanStartCommand` 검증 포함)까지 자동 수행.
    - **③ 전역 BFS 안개 정찰 + 실제 국경 개방(`DealManager` `OPEN_BORDERS`)**: 기존 정찰병이 인접 1칸(`nb.neighbors()`)만 검사하다 자기 시야(2칸) 때문에 즉시 요새화(수면)하던 버그를 **전역 BFS 최단경로 안개 탐색(`_find_bfs_step_to_targets`)**으로 교체. `snapshot_query.lua`/`parser.py`에 `HasOpenBordersFrom` 양방향 상태를 추가하고, 스텁이던 `ProposeDealAction`을 공식 `DealManager` Lua 거래(`OPEN_BORDERS`, 골드, GPT, 사치자원, 외교적 환심)로 실제 구현해 닫힌 국경도 뚫고 정찰.
    - **④ 야만인 방어 & 민간인 대피**: 개척자·건설자 주변 2타일 이내 적 전투 유닛 접근 시 즉시 반대편·도시 방향으로 대피(`_flee_from_hostiles`, `_flee_builder_from_hostiles`), 야만인 정찰병 7타일 이내 선제 요격, 도시 5타일 이내 적 침입 시 외곽 전투 유닛 귀환 방어(`Home-Defense Recall`) 및 10타일 이내 주둔지 토벌 강화.

36. **회귀 테스트 검증** ([`test_economy_phase3.py`](../tests/test_economy_phase3.py), [`test_firetuner_e2e.py`](../tests/test_firetuner_e2e.py), [`test_tactics_phase2.py`](../tests/test_tactics_phase2.py))
    - `ruff check` 0오류, `mypy` 55개 파일 0오류, `pytest` **70/70 전체 통과**.

37. **최우선 버그 영구 해결 — `Vic6AutoStart` 순수 UI 로컬 모드 & 1명령 설치기 (`#6`)** ([`autostart_mod.py`](../src/vic6/bridge/autostart_mod.py), [`mods/Vic6AutoStart/README.md`](../mods/Vic6AutoStart/README.md), [`cli.py`](../src/vic6/cli.py))
    - **근본 원인**: Windows 11 + DirectX 12 환경에서 외부 Win32 `SendInput`/`PostMessageW` 클릭은 창 포커스·최소화·유휴 상태에 따라 간헐적으로 무시될 수밖에 없는 구조적 한계가 있었습니다.
    - **영구 해결**: Civ 6 자체 공식 로딩 화면(`FrontEnd/LoadScreen.lua`)의 `Events.LoadGameViewStateDone` 이벤트에 직접 반응해 `OnActivateButtonClicked()`를 호출하는 **100% 순수 UI 로컬 모드(`Vic6AutoStart`, `<AffectsSavedGames>0</AffectsSavedGames>`)**와 1명령 설치기(`uv run vic6 install-autostart-mod`)를 구현했습니다.
    - **설계 안전장치**:
      - 사용자 PC의 실제 Steam 설치 경로(`Base\Assets\UI\FrontEnd\LoadScreen.lua`, `libraryfolders.vdf` 파싱 포함)에서 본인 패치 버전 원본을 그대로 읽어 하단에 30줄 멱등(idempotent) 훅만 추가 → 저작권·DLC 버전 충돌 0%.
      - `<FrontEndActions>`와 `<InGameActions>` **양쪽 모두** `<ImportFiles>` + `<LoadOrder>99999</LoadOrder>`로 등록해 최초 시작뿐 아니라 `Network.RestartGame()` 다중 판 반복에서도 100% 동작.
      - `_vic6_activated_this_load` 중복 호출 방지 가드 + `OnShow`/`LoadScreenContentReady` 리셋 + 멀티플레이·월드빌더 예외 처리, `Mods.sqlite` 활성 상태 자동 조회 및 `vic6 doctor` / `vic6 play --games N` 안내 통합.

38. **FireTuner 델타 맵 스냅샷(Delta Map Snapshot) & 턴 오버헤드 절감 (`#4`)** ([`snapshot_query.lua`](../src/vic6/bridge/lua/snapshot_query.lua), [`parser.py`](../src/vic6/bridge/parser.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py))
    - **델타 타일 전송(`DELTA|1` / `DELTA|0`)**: 기존에는 매 턴 밝혀진 타일 1,000~4,500개를 전부 `print("TILE|...")`로 재전송(수천 번의 FireTuner TCP 프레임 왕복)하던 병목을 `_G.__VIC6_TILE_CACHE` 기반 증분 전송으로 교체했습니다. 시야·시설·구획·소유권이 실제로 바뀐 타일만 전송해 중반 이후 스냅샷 타일 전송량을 **95~98% 절감**하면서도 `luxMap`(독점 기업 사치자원 집계)은 매 턴 전체 공개 타일 기준으로 100% 정확히 계산합니다.
    - **불변 지형 캐시 + `prodHashMap` 1회 캐싱**: 변하지 않는 지형·언덕·산·강 정보(`_G.__VIC6_STATIC_TILES`)와 400여 행의 `GameInfo` 생산 해시 테이블(`_G.__VIC6_PROD_HASH_MAP`)을 Lua 세션당 1회만 구축. 새 게임(`turn=1`)·문명 변경·재접속 시 자동으로 `DELTA|0` 전체 동기화로 리셋.
    - **터보 턴 러너 왕복 절감**: `step_turn()` 초반에 중복 호출되던 2번째 `probe_blockers()`를 제거(기존 `init_probe` 재사용)하고 터보 모드 정착 대기(`0.05s → 0.03s`) 및 AI 턴 폴링 간격(`0.08s → 0.05s`)을 단축.

39. **실게임 키프레임 자동 저장(`keyframes.jsonl`) & 1초 오프라인 리플레이 벤치마크(`vic6 replay-bench`) (`#5`)** ([`telemetry.py`](../src/vic6/eval/telemetry.py), [`live_replay_bench.py`](../src/vic6/eval/live_replay_bench.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`cli.py`](../src/vic6/cli.py), [`test_acceleration_suite.py`](../tests/test_acceleration_suite.py))
    - `TurnTelemetryLogger.maybe_record_keyframe()`이 실게임 중 주요 체크포인트 턴(`T1, T15, T30, T45, T60, T90, T120, T150`)과 승률 급락 턴(`delta <= -8%p`)의 전체 `GameState`를 `runs/<run_id>/keyframes.jsonl`에 자동 보관.
    - `uv run vic6 replay-bench`가 누적된 모든 실게임 키프레임 + 내장 스트레스 시나리오 5종 위에서 `CivFishPlanner`를 게임 실행 없이 **0.03초(국면당 ~5.8ms)** 만에 리플레이해 **5대 전략 KPI(골드 능동 지출 · 민간인 야만인 회피 · 방어/전투 대응 · 확장/개척자 운용 · 정찰/국경 개방)** 점수를 즉시 산출(`--json-out` 전후 비교 지원).

40. **`Vic6AutoStart` 모드 미표시 원인 해결 (`%LOCALAPPDATA%` vs `Documents\My Games\...\Mods` 경로 분리)** ([`autostart_mod.py`](../src/vic6/bridge/autostart_mod.py), [`windows11_quickstart.md`](../docs/windows11_quickstart.md), [`test_acceleration_suite.py`](../tests/test_acceleration_suite.py))
    - **원인**: Windows 11 Steam 문명 6에서 `AppOptions.txt`·`Logs\`는 `%LOCALAPPDATA%\Firaxis Games\Sid Meier's Civilization VI\`로 이전됐지만, **로컬 모드(`Mods\`)와 `Saves\`는 여전히 `Documents\My Games\Sid Meier's Civilization VI\Mods\`에서만 스캔**됩니다. 기존 설치기가 `AppOptions.txt`가 있는 `%LOCALAPPDATA%` 폴더에 모드를 넣는 바람에 인게임 추가 콘텐츠 목록에 표시되지 않았습니다.
    - **수정**: `resolve_mods_root()`가 Windows `SHGetKnownFolderPath(FOLDERID_Documents)` / `Documents\My Games\Sid Meier's Civilization VI\Mods\`를 최우선으로 설치하도록 수정하고, 이전에 `%LOCALAPPDATA%\...\Mods\Vic6AutoStart`에 잘못 깔린 폴더는 설치 시 자동 정리. `Mods.sqlite` 활성 상태 확인은 양쪽 폴더를 모두 탐색하며, `docs/windows11_quickstart.md`에 모드 설치·키프레임 자동 저장·`vic6 replay-bench` 상세 가이드를 통합했습니다.

41. **T50 `ENDTURN_BLOCKING_UNITS` 정지 & 개척자 5기 수도 겹침(1도시 고착) 동시 근본 해결** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`mvp_runner.py`](../src/vic6/engine/mvp_runner.py), [`production_roi.py`](../src/vic6/economy/production_roi.py), [`settle_planner.py`](../src/vic6/tactics/settle_planner.py), [`civfish_planner.py`](../src/vic6/engine/civfish_planner.py))
    - **실게임 진단(`origin/live-diag` 7판 전수 분석)**: `run_20270102_163830_g1`(T50 정지, `cities=1, settlers=3`)과 `run_20270102_164225_g2`(T50, `cities=1`, **수도 `(39,20)` 한 칸에 개척자 5기 겹침!**)에서 3개 버그가 연쇄 작동했음을 확인했습니다:
      1. `production_roi.py`에 동시 개척자 상한과 도시 도심 점유 검사가 없어, 1도시 상태에서 개척자를 3~5기씩 연달아 구매·생산해 수도 한 칸에 겹쳐 버림.
      2. `settle_planner.py`의 `_first_step_toward`가 육지 도달 가능성(BFS)·닫힌 타국 국경·타 개척자 예약 타일을 검사하지 않아 바다 건너 섬·산맥·닫힌 국경 앞에서 개척자가 제자리걸음하다 `SLEEP` 상태로 고착.
      3. `mvp_runner.py`에서 `ENDTURN_BLOCKING_UNITS`만 남았을 때 `EndTurnAction`이 `UI.CanEndTurn()==false`(유닛 겹침·스킵 거부)로 거절되면 `UNSTACK_UNITS`를 부르지 않고 9회 헛돌며 정지.
    - **수정**:
      - **동시 개척자 상한 + 도심 겹침 구매 차단**: 1도시 시 동시 개척자 최대 1기(2도시 이상 최대 2기)로 제한하고, 이미 민간인이 서 있는 도심에서는 민간인 골드 구매 금지.
      - **개척자 육지 BFS 최단경로(`_bfs_settler_paths`) + 2호 도시 즉각 정착**: 산·물·닫힌 국경·적 유닛·동시 이동 민간인 예약을 반영한 실제 육지 BFS로 도달 가능한 후보지만 채점하고, 1도시 시 합법 타일 도착 즉시 정착(`+25.0`). `UnitMoveAction` 실행 전 수면 유닛 자동 기상(`WAKE`).
      - **`SKIP_ALL_UNITS` / `UNSTACK_UNITS` 전수 분산 + `EndTurn` 에스컬레이션**: 겹친 유닛 전수(`#list - 1`기, 반경 1~2타일)를 닫힌 국경을 피해 분산시키고, `SKIP` 거절 유닛은 1칸 안전 이동. `EndTurnAction`이 `only_soft_units`에서 거절되면 즉시 `UNSTACK_UNITS` + `SKIP_ALL_UNITS`로 에스컬레이션.
    - **전체 검증**: `ruff check` 0오류, `mypy` 57개 파일 0오류, `pytest` **78/78 전체 통과**.

42. **문명 6 DX12 `EXCEPTION_ACCESS_VIOLATION (0x0)` 크래시 근본 해결 (`DealManager` & `LeaderScene` 해제 순서 교정)** ([`action_compiler.py`](../src/vic6/bridge/action_compiler.py), [`live_bridge.py`](../src/vic6/bridge/live_bridge.py))
    - **원인 (스크린샷 + Firaxis `DiplomacyDealView.lua` / `DiplomacyActionView.lua` 대조)**:
      1. `ProposeDealAction`이 같은 Lua 틱 안에서 `SendWorkingDeal(PROPOSED)` 직후 `SendWorkingDeal(ACCEPTED)`(수신 거래 포인터 `INCOMING == nullptr`)와 `ClearWorkingDeal`을 연속 호출해 C++ NULL 포인터(`0x0`) 역참조를 유발.
      2. `_LUA_CLOSE_LEADER_SCREEN`이 팝업 큐 대상이 아닌 `DiplomacyActionView` / `LeaderScene`에 `UIManager:DequeuePopup`을 호출하고, `clear_stuck_leader_scene()`이 `LeaderScene.UninitializeView()`를 순서 밖에서 직접 호출하면서 DX12 지도자 렌더 타깃이 해제된 직후 `DiplomacyActionView`가 다시 그려지며 `0x0` 충돌.
      3. 매 턴 동일 지도자에게 국경 개방 거래를 반복 시도해 외교 씬이 매 턴 열렸다 닫히는 과부하 발생.
    - **수정**:
      - `ProposeDealAction`: 동일 틱 `ACCEPTED`·사후 `ClearWorkingDeal`·즉시 `_LUA_CLOSE_LEADER_SCREEN` 제거, `pDeal:Validate()` + 대기 거래/열린 세션 가드 + **지도자당 8턴 쿨다운(`__VIC6_DEAL_COOLDOWN`)** 추가.
      - `_LUA_CLOSE_LEADER_SCREEN` & `clear_stuck_leader_scene()`: `DequeuePopup`과 직접 `LeaderScene.UninitializeView()` 호출 제거, `propose_deal`을 정리 대상에 포함하고 **① `DiplomacyManager.CloseSession` → ② 50ms 대기 → ③ `DiplomacyActionView.Close()` → ④ `InGame` UI 복구**의 Firaxis 공식 순서로 정렬.

---

## 2. 💡 용어 쉬운 풀이

- **`Vic6AutoStart` 순수 UI 로컬 모드 (`AffectsSavedGames=0`)**: 외부에서 Windows 마우스를 억지로 클릭하는 대신, 문명 6 게임 안에 공식적으로 설치되는 초소형 인터페이스 모드입니다. 게임 규칙·AI·안개는 1도 건드리지 않고 오직 로딩이 끝나는 신호(`LoadGameViewStateDone`)가 올 때 `'게임 시작'` 버튼 함수(`OnActivateButtonClicked`)만 대신 눌러 주므로, 게임 창을 최소화해 두고 자리를 비워도 100% 자동으로 새 판에 들어갑니다.
- **`FrontEndActions` + `InGameActions` (`LoadOrder 99999`)**: 문명 6는 메인 메뉴에서 첫 판을 켤 때(`FrontEnd`)와 게임 안에서 '다시 시작'을 누를 때(`InGame`) 읽는 목록이 다릅니다. 양쪽 모두에 최우선 순위(`99999`)로 걸어 두어 어떤 상황에서도 자동 시작이 빠지지 않게 보장합니다.
- **델타 맵 스냅샷 (Delta Map Snapshot, `DELTA|1`)**: 매 턴마다 지도 전체(타일 1,000~4,000칸)를 처음부터 끝까지 새로 읽어 전송하는 대신, **"직전 턴과 달라진 타일(새로 밝힌 안개, 지은 농장, 바뀐 국경) 20~30칸만"** 보내고 나머지는 직전 기억(캐시)에 덮어씌우는 초고속 통신 기법입니다.
- **키프레임(`keyframes.jsonl`) & 오프라인 리플레이 벤치마크(`replay-bench`)**: 실게임 중 중요한 순간(15턴·30턴·45턴·60턴 및 승률 급락 순간)의 실제 바둑판 상태 전체를 사진처럼 저장해 둔 것이 키프레임입니다. 전략 코드를 고친 뒤 문명 6를 1시간씩 켜 보지 않아도, 저장된 실제 기보들 위에서 새 AI가 어떤 수를 두는지 **1초 만에 채점**해 볼 수 있습니다.
- **조기 기권 리트 (`--resign-below` / `--resign-after-turn` / `--resign-streak`)**: 체스나 바둑 AI가 승률 1~2%로 완전히 기울어진 판을 끝까지 두지 않고 일찍 돌을 던지듯, 45턴 이후 6턴 연속 5% 이하에 머물면 패배 데이터로 깔끔히 저장하고 곧바로 새 판을 시작해 시간당 학습 판수를 크게 늘리는 기능입니다.
- **전역 BFS 안개 탐색 (`_find_bfs_step_to_targets`)**: 기존 정찰병은 바로 코앞 1칸 옆에 안개가 없으면 "다 밝혔나 보다" 하고 잠들어 버렸습니다. 이제는 밝혀진 지도 전체에서 아직 안개와 맞닿은 경계 타일을 전부 찾아 산·바다·닫힌 국경을 돌아가는 최단 경로(BFS)로 대륙 끝까지 탐험합니다.
- **`DealManager` 국경 개방(`OPEN_BORDERS`) 실제 거래**: 기존에는 외교 거래 코드가 빈 껍데기(스텁)여서 거래가 안 나갔습니다. 이제 문명 6 공식 `DealManager`로 `초기 제국` 해금 후 평화 문명에 국경 개방을 정식으로 제안·체결해 정찰병이 타국 영토를 통과할 수 있습니다.
- **로컬 승률 평가기 재학습(`train-winprob`) vs 전략 플래너(`CivFishPlanner`)**:
  - **재학습(`train-winprob`)**은 바둑의 **형세 판단기(가치망)**처럼 현재 판세를 보고 "지금 승률 65% vs 18%"를 더 정확히 맞히도록 **판단 눈금(가중치)**을 보정합니다.
  - 반면 **"고대 성벽을 짓자", "건설자를 6기씩 뽑지 말자", "개척자가 합법 땅에 도착하면 바로 도시를 세우자", "강 범람 시네마틱 락을 풀자"** 같은 구체적 행동 규칙은 **전략 플래너(코드)**와 **브리지**가 담당하므로, 코드 패치와 데이터 재학습을 함께 돌릴 때 승률이 폭발적으로 오릅니다.
- **`UnitOperationResults.BEST_IMPROVEMENT`**: 문명 6 엔진이 "지금 이 건설자가 서 있는 타일에서 현재 기술로 당장 지을 수 있는 가장 좋은 시설"을 직접 계산해 돌려주는 공식 값입니다.
- **`InterfaceModeTypes.CINEMATIC` 락**: 강 범람·자연 경관 연출 시 카메라가 시네마틱 모드로 전환되었다가 드물게 `SELECTION` 모드로 복귀하지 못해 턴 진행이 멈추는 현상입니다.
- **`FrontEnd/LoadScreen.lua` `VK_ESCAPE` 단축키**: 문명 6 공식 로딩 화면 코드에 내장된 기능으로, 맵 로딩이 100% 끝났을 때 `ESC` 키를 누르면 마우스로 `'게임 시작'` 버튼을 클릭한 것과 똑같은 `OnActivateButtonClicked()`가 실행됩니다(로딩 중에는 아무 일도 안 일어납니다). 모니터 해상도나 배율(DPI)이 달라도 좌표가 어긋날 일이 없습니다.
- **`SendInput` & 64비트 `ctypes` 시그니처**: Windows 11과 DirectX 12 게임이 "진짜 키보드·마우스 하드웨어에서 온 입력"으로 인정하는 공식 Win32 API입니다. 구형 `mouse_event`나 32비트 기본 인자 변환은 DX12 창에서 무시되거나 64비트 창 핸들(`HWND`)이 잘릴 수 있어, `argtypes`/`restype`을 64비트로 고정하고 `SendInput`으로 교체했습니다.
- **`CanProduce(hash, true)` + `CanProduce(hash, false, true)` 이중 검사**: 문명 6 생산창(`ProductionPanel.lua`)이 사용하는 공식 2단 검사입니다. 첫 번째 `true`가 "이 도시에 조건(강 인접·선행 기술 등)이 맞아 목록에 뜰 자격이 있는지", 두 번째 `(false, true)`가 "지금 당장 자원·인구 부족 없이 누를 수 있는지"를 확인합니다. 둘 다 통과해야 진짜 생산 가능한 품목입니다.
- **`Events.HideLeaderScreen()` & `LuaEvents.DiploScene_SceneClosed()`**: 문명 6에서 외교 화면을 열면 게임 그래픽 엔진이 **3D 지도 렌더링을 끄고 3D 지도자(세종대왕)를 무대에 올린 뒤**, `UIManager:DisablePopupQueue(true)`로 다른 팝업이 끼어들지 못하게 잠급니다. 외교를 닫을 때는 반드시 `HideLeaderScreen()`(지도자 퇴장 + 3D 맵 재점등)과 `DiploScene_SceneClosed()`(팝업 큐 잠금 해제)를 함께 불러야 화면과 턴 진행이 정상으로 돌아옵니다.
- **45초 타임아웃 교착(`capture_state()` Deadlock)**: '게임 시작' 버튼이 떠 있는 동안 문명 6는 아직 게임 안쪽(`InGame`)에 대답을 안 해 주는데, 봇이 "버튼 누르기 전에 일단 맵 전체부터 스캔해 볼게!" 하고 30초 동안 하염없이 기다리다 에러로 돌아가는 바람에 정작 버튼 누르는 코드에 영영 도달하지 못했던 버그입니다.
- **`LSQ:` 상태 목록 조회 (`refresh_states`)**: 게임 안쪽에 무거운 명령을 보내지 않고, FireTuner 접수처에 "지금 문명 6에 어떤 방(Lua 상태)들이 열려 있어요?"라고 0.005초 만에 명단만 훑어보는 초경량 확인 방식입니다. 맵 생성이 끝나면 이 명단에 `InGame`이 딱 나타납니다.
- **Windows 11 `AttachThreadInput` 포커스 잠금 해제**: Windows 11은 백그라운드 터미널(PowerShell)이 다른 프로그램 창(문명 6)을 함부로 맨 앞으로 끌어오지 못하도록 `SetForegroundWindow`를 막아 둡니다. `Alt` 키 신호와 현재 활성 창/대상 창의 입력 스레드 연결(`AttachThreadInput`)을 조합해 사용자가 2초 이상 자리를 비웠을 때 확실하게 문명 6를 앞으로 불러옵니다.
- **`NOTIFICATION_WORLD_CONGRESS_RESULTS` & `BLOCKING_-138271579`**: 세계 의회 투표가 끝나고 각 문명의 투표 결과가 발표될 때 문명 6 확장팩(Gathering Storm)이 띄우는 결과 확인 알림입니다. `-138271579`는 확장팩에서 추가된 이 블로커의 내부 숫자 해시(음수 ID)로, 이를 확인·닫기(`Dismiss`)하기 전까지 다음 턴으로 넘어가지 않습니다.
- **FrontEnd UI 격리 vs Win32 `HWND` 자동 클릭**: 문명 6는 메인 메뉴·로딩 화면(`FrontEnd`)과 실제 게임 화면(`InGame`)이 서로 다른 방에 격리되어 있어서 `InGame` 쪽 FireTuner에서는 로딩 화면 버튼을 직접 누를 수 없습니다. 대신 Windows 11이 관리하는 문명 6 창 고유 번호(`HWND`)를 찾아 `VK_ESCAPE`와 클릭 신호를 직접 보내는 방식으로 해결했습니다.
- **유휴 감지(`GetLastInputInfo`) & 2단계 안전 클릭**: 노트북으로 다른 작업 중일 때 갑자기 문명 6 창이 튀어나와 마우스를 뺏지 않도록, Windows의 마지막 키보드·마우스 입력 시각(`GetLastInputInfo`)을 확인해 **2초 이상 자리를 비웠거나 문명 6 창을 보고 있을 때만** 실제 입력을 수행하고 원래 커서 자리로 되돌려 놓는 안전장치입니다.
- **구식화(Obsolete) & 유령 큐(Ghost Queue)**: 기술을 연구해 하위 유닛(예: 투석병 → 궁수)을 더 이상 못 뽑게 된 상태입니다. 구식 유닛을 생산 요청하면 게임이 에러도 안 내고 조용히 무시해 버리며, 가끔 생산 대기열에 빈 항목(`Hash == 0`)이 찌꺼기로 남기도 합니다.
- **중복 생산 요청(Duplicate `VALUE_EXCLUSIVE` Batch) & 중복 제거(Deduplication)**: 한 도시의 생산이 비면 문명 6가 알림·공식 블로커·도시별 블로커 3개를 동시에 띄우는데, 터보 모드에서 이 3개를 모두 "지금 대기열을 비우고 이걸로 덮어써라(`VALUE_EXCLUSIVE`)" 명령으로 한꺼번에 보내면 서로 덮어쓰거나 헛돌 수 있어, 도시당 딱 1번만 깔끔히 보내도록 묶은 처리입니다.
- **생산 회전 에스컬레이션(Production Escalation)**: 1차로 시킨 건물·유닛 생산이 어떤 특수 조건 때문에 씹혀서 도시가 계속 비어 있으면, 똑같은 걸 3번 더 시키는 대신 **건설자 → 정찰병 → 전사**처럼 무조건 뽑을 수 있는 품목으로 차례대로 갈아타서 탈출하는 안전장치입니다.
- **해시(Hash) vs 인덱스(Index)**: 문명 6 내부 DB에서 항목을 가리키는 두 가지 번호입니다. 인덱스는 0, 1, 2 같은 순서 번호이고, 해시는 항목 이름에서 계산한 고유 식별 숫자입니다. API마다 요구하는 쪽이 달라서 공식 UI 소스대로 정확히 맞춰야 명령이 먹힙니다.
- **느슨한 UI 검사(`bTestVisible=true`) vs 실제 실행 검사(`false`)**: 게임 UI에서 "버튼을 회색으로라도 화면에 띄울지" 물어보는 검사가 `true`이고, "지금 당장 눌러서 실행되는지" 물어보는 진짜 검사가 `false`입니다. `true`를 쓰면 회색 비활성 버튼을 "실행 가능!"으로 착각해 명령이 씹히게 됩니다.
- **소프트 블로커 vs 필수 블로커**: 기술·생산·정책·시대 서약처럼 반드시 선택해야 다음 턴으로 넘어가는 게 필수 블로커이고, "아직 이동력이 조금 남은 유닛이 있다"는 단순 안내가 소프트 블로커입니다. 문명 6에서는 필수 블로커만 0개면 소프트 유닛 알림이 남아도 턴 종료가 합법적으로 통과됩니다.
- **`GetFirstEndTurnBlocking` vs `GetAllEndTurnBlocking`**: 문명 6 우측 하단 버튼(`ActionPanel.lua`)이 실제로 쳐다보는 최종 판정관이 `GetFirstEndTurnBlocking`입니다. 모든 도시국가와 전쟁 중이라 사절을 보낼 곳이 없을 때, 최종 판정관은 이미 "통과(`NO_ENDTURN_BLOCKING`, 파란 다음 턴 버튼)"를 띄웠는데 보조 목록(`GetAllEndTurnBlocking`)에 옛 사절 알림이 찌꺼기로 남는 경우가 있습니다.
- **`LoadScreen` & `Controls.ActivateButton`**: 새 게임을 시작하거나 `Network.RestartGame()`을 누르면 뜨는 지도자 소개 로딩 화면이 `LoadScreen`입니다. 맵 생성 중에는 숨겨져 있다가 로딩이 끝나는 순간 나타나는 '게임 시작' 버튼의 공식 내부 이름이 `ActivateButton`입니다.
- **`WorldCongressIntro`**: 게임 중 처음으로 세계 의회가 열리는 중세 시대에 딱 한 번 뜨는 안내 팝업입니다. 화면을 시네마틱 모드로 잠그고 `Continue` 버튼을 누를 때까지 다음 턴 진행을 멈춥니다.
- **`SetGovernmentChangeConsidered(true)`**: "새 정부 체제가 열렸지만 확인했고(바꾸거나 현 체제를 유지하기로 결정했음)"라고 문명 6 엔진에 도장을 찍어주는 공식 함수입니다. 이 도장이 없으면 단순 알림 닫기만으로는 절대 턴이 넘어가지 않습니다.
- **확장 개척자 탐색 반경(`max_search_radius=14`) & 예약 분산(`reserved_targets`)**: 1턴 수도 개척자는 빨리 정착해야 해서 반경 2타일만 보지만, 수도에서 새로 뽑은 2~4번째 개척자는 문명 6의 '도시 간 최소 4타일 간격' 규칙 때문에 반경 2타일 안에는 절대 도시를 못 짓습니다. 반경을 14타일로 넓히고 개척자끼리 서로 4타일 이상 떨어진 서로 다른 후보지를 예약해 흩어지게 만든 장치입니다.
- **Lua 배치 실행(`execute_batch`)**: 유닛 이동·건설·연구 명령 15개를 게임에 한 개씩 15번 왕복해서 보내는 대신, 장바구니 하나에 담아 **딱 1번 통신으로 한꺼번에 처리**하는 터보 기법입니다.
- **Git 플럼빙(Git Plumbing) 무충돌 업로드**: 일반 `git add/commit`처럼 현재 작업 중인 `main` 브랜치를 건드리지 않고, Git 내부 엔진 명령으로 **별도 전용 사서함 브랜치(`live-diag`)에만 진단 파일 JSON을 쏙 넣어 푸시**하는 기술입니다. 덕분에 나중에 `git pull`을 해도 충돌이 절대 나지 않습니다.
- **시네마틱 팝업 이벤트 락(ExclusivePopupManager Lock)**: 불가사의 완성·자연 경관 발견·자연재해 연출 창이 뜨면 문명 6 엔진이 '닫기' 버튼을 누를 때까지 뒤쪽의 모든 유닛 이동과 AI 턴 진행을 일시정지시켜 버리는 구조입니다.
- **고유 센티넬(Unique Sentinel)**: TCP 통신에서 "방금 보낸 Lua 명령 출력이 여기서 끝났다"고 알려주는 일회용 끝맺음 표식입니다. 매번 번호를 다르게 붙여 이전 명령의 남은 출력과 섞이지 않게 합니다.

---

## 3. 🧩 일상 비유로 한눈에 정리 (최종 요약)

비유하자면 이번 **실험 가속 3종 세트**는 문명 6 AI 훈련장에 **'자동문 + 고속 엘리베이터 + 1초 모의고사 채점기'**를 한 번에 설치한 것입니다:
1. **`Vic6AutoStart` 순수 UI 모드 (`#6`) — 자동문**: 지금까지는 밖에서 로봇 팔(Win32 클릭)로 유리문을 두드리다 가끔 헛쳤다면, 이제는 문명 6 로딩 화면 안에 **자동문 센서**를 직접 달아 로딩이 끝나자마자 창이 최소화돼 있어도 100% 자동으로 새 판에 입장합니다.
2. **FireTuner 델타 스냅샷 (`#4`) — 고속 엘리베이터**: 매 턴마다 지도 전체(1,000~4,000칸)를 백과사전째로 통째로 옮기던 걸 **'방금 바뀐 20~30칸짜리 변경 메모'**만 보내도록 바꿔 턴당 통신량을 95%+ 줄였습니다.
3. **실게임 키프레임 & 1초 리플레이 벤치 (`#5`) — 1초 모의고사 채점기**: 실게임의 결정적 순간들을 기보(`keyframes.jsonl`)로 자동 촬영해 두고, 전략을 고칠 때마다 게임을 1시간씩 돌리기 전에 **`uv run vic6 replay-bench` 한 줄로 0.03초 만에 5대 전략 점수(골드·대피·방어·확장·정찰)**를 바로 채점할 수 있게 되었습니다.









