# Windows 11 Steam 실게임 퀵스타트 & 학습·오류분석 가이드 (`CivFish` / `vic6`)

> **중요**: 반드시 **Windows 11 네이티브 PowerShell 또는 Windows Terminal**에서 실행하세요. WSL2에서는 문명 6 FireTuner TCP 브리지(`127.0.0.1:4318`)가 안정적으로 붙지 않습니다.

---

## 1. 최초 1회 설치 & 최신 코드 동기화 (PowerShell)

```powershell
# 0) uv가 아직 설치되어 있지 않은 경우 1회 설치 (설치 후 PowerShell 창을 닫고 다시 열기!)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 1) 리포지토리 클론 및 진입
git clone https://github.com/lywjkl2-rgb/vic666nen4.git
cd vic666nen4

# 2) uv로 Python 3.12 + 로컬 의존성 동기화 (클라우드 API 키 불필요, $0 런타임)
uv sync --dev

# 3) 로컬 엔진 · Lua 5.1 FoW 가드 · 학습된 WinProb 모델 진단
uv run vic6 doctor

# 4) 문명 6 AppOptions.txt 자동 탐지 및 EnableTuner 1 설정 (원본 백업 자동 생성)
uv run vic6 setup-win11 --apply

# 5) 무인 자동 진입용 순수 UI 모드(Vic6AutoStart) 1회 설치 (Documents\My Games\...\Mods)
uv run vic6 install-autostart-mod
```

평소 최신 패치를 받을 때는 아래 한 줄만 실행하면 됩니다:
```powershell
git pull
```

---

## 2. 문명 6 (Steam 풀 DLC) 게임 내 권장 설정

1. `setup-win11 --apply` 및 `install-autostart-mod` 적용 후 문명 6를 **완전히 종료했다가 다시 실행**합니다 (`EnableTuner 1` 반영 + `Mods` 폴더 재스캔).
2. **메인 메뉴 → 추가 콘텐츠(Additional Content) → 모드(Mods)**:
   - **`Vic6 Auto-Start (UI Only)`** 체크(활성화) — **1회만 켜 두면** 앞으로 `vic6 play --games 5` 다중 판 실행 중 로딩 화면의 `'게임 시작'` 버튼이 창 최소화·자리비움 상태에서도 100% 자동 통과됩니다.
   - *(세이브·게임 규칙·안개 무영향 `<AffectsSavedGames>0</AffectsSavedGames>`. 설치/활성화 확인은 `uv run vic6 install-autostart-mod --status`, 제거는 `uv run vic6 install-autostart-mod --uninstall`)*
3. **게임 옵션 → 게임** 설정:
   - **`자동 턴 종료(Auto End Turn)`**: **OFF** (필수)
   - **`빠른 이동(Quick Movement)`**: **ON** (권장 — 실게임 가속)
   - **`빠른 전투(Quick Combat)`**: **ON** (권장 — 실게임 가속)
   - 게임 진입 후 **전략 뷰(2D, 화면 좌하단 아이콘)** 로 전환하면 AI 턴 처리 속도가 더 빨라집니다.
4. 별도의 `FireTuner.exe` 창은 **닫아 둡니다** (문명 6는 동시에 1개 TCP 연결만 허용).
5. **싱글플레이 새 게임** 권장 설정:
   - 난이도: **신 (Deity)**
   - 게임 속도: **온라인(250턴, 빠른 풀게임 완주 수집용)** 또는 **표준(500턴, 본 검증용)** *(엔진이 게임 속도를 자동 감지해 턴을 표준 환산하므로 온라인으로 수집한 데이터도 표준 모델과 100% 호환됩니다)*
   - 규칙: **Gathering Storm (풀 DLC)**
   - 게임 모드: **비밀 결사(Secret Societies) ON** + **독점 기업(Monopolies & Corporations) ON**
   - 문명 / 지도자: **무작위 (Random)**

---

## 3. 실시간 연결 점검 및 3가지 실행 모드

### A. 연결 & 전장의 안개(FoW) 정상 여부 확인
```powershell
uv run vic6 live-check
```
- `FoW Snapshot OK`와 현재 턴·게임 속도(`Speed=GAMESPEED_ONLINE` 등)·지도자·비밀 결사/독점 기업 활성 여부가 뜨면 준비 완료입니다.

### B. 스톡피쉬형 실시간 코칭 모드 (`advise` — 게임 조작 없음, 인간 학습용)
```powershell
uv run vic6 advise --watch
```
- 매 턴이 바뀔 때마다 자동으로 **로컬 WinProb 승률 `P(Win)`**, **하드 가드레일 경보**, **1순위 최선 수 vs 2순위 차선 수(PV) 및 점수 격차**를 출력합니다.

### C. 풀 버전 자율 플레이 & 터보 무인 수집 모드 (`play`)
```powershell
# 1) 온라인 속도(250턴) 무인 5판 풀 완주 수집 (승패 자동 기록 + 델타 스냅샷 고속화 + 반등 불가 시 조기 기권 리트)
uv run vic6 play --turbo --max-turns 260 --games 5

# 2) 표준 속도(500턴) 무인 5판 풀 완주 수집
uv run vic6 play --turbo --max-turns 510 --games 5

# 3) 조기 기권 없이 끝까지 완주하고 싶을 때 (--resign-below 0)
uv run vic6 play --turbo --max-turns 260 --games 5 --resign-below 0
```
- **조기 기권 리트 기본값**: `--resign-below 0.05 --resign-after-turn 45 --resign-streak 6` (45턴 이후 6턴 연속 승률 5% 이하일 때만 패배 `RESIGNED_HOPELESS`로 기록하고 즉시 다음 판으로 리트). 그 외에는 **항상 승리/패배 결판이 날 때까지 풀 게임으로 완주**합니다.

**매 판이 끝날 때마다 `runs/<run_id>/` 아래에 자동 생성되는 파일 4종:**
| 파일 | 용도 |
|---|---|
| `turn_trace.jsonl` | 매 턴 상태 특징량(22개), `P(Win)`, 템포, 경보, 실행 액션, 소요 시간(ms) 블랙박스 기록 |
| `keyframes.jsonl` | **주요 분기점(T1, 15, 30, 45, 60, 90, 120, 150) + 승률 급락(`-8%p`) 턴의 전체 지도/유닛/도시 `GameState` 스냅샷** (1초 오프라인 리플레이 벤치 입력용) |
| `match_outcome.json` | 게임 종료 시 최종 승패(`won: true/false`), 승리 유형, 최종 턴, 문명/지도자 자동 라벨 |
| `stall_diag.json` | 턴 정지·오류 발생 시 즉시 수집된 UI 팝업·블로커·문명 6 `Lua.log` 진단 덤프 |

---

## 4. 오류 분석 & 무충돌 Git 자동 진단 리포트 (`live-diag`)

실게임 주행 중 새로운 문명 6 팝업·블로커·Lua API 충돌로 턴이 멈추면, **로그를 직접 복사해 붙여 넣을 필요 없이** 자동으로 블랙박스 진단이 수집·업로드됩니다.

### 동작 원리
1. **`vic6 play` 실행 중 정지 발생 시 (`--auto-report`, 기본 ON)**
   - 자동으로 `runs/<run_id>/stall_diag.json`을 저장하고, 화면에 감지된 팝업과 엔진 상태를 1줄 요약 출력합니다.
   - 동시에 Git 내부 플럼빙(`hash-object` / `mktree` / `commit-tree`)으로 **전용 사서함 브랜치 `origin/live-diag`**의 `latest_diag.json`에 자동 푸시합니다.
   - **로컬 `main` 브랜치·작업 폴더를 전혀 건드리지 않으므로 나중에 `git pull` 시 충돌이 0%**입니다.
2. **현재 멈춰 있는 화면을 수동으로 즉시 올리고 싶을 때**
   ```powershell
   uv run vic6 report-diag
   ```
   - 로컬 저장만 원하면 `uv run vic6 report-diag --no-push`를 사용합니다.
3. **진단 파일(`stall_diag.json`)에 자동 수집되는 핵심 항목**
   - `live_diag.visible_popups`: 현재 화면에 열려 있는 39종 `/InGame/*` 팝업 목록 (`LeaderScene`, `SecretSocietyPopup`, `TechCivicCompletedPopup`, `WonderBuiltPopup` 등)
   - `live_diag.meta`: 현재 턴, `interface_mode`(`SELECTION`/`CINEMATIC`), `is_turn_active_complete`, `is_processing_messages`, `ui_can_end_turn`
   - `live_diag.first_blocking` / `all_blocking` / `notifications`: Firaxis 공식 `EndTurnBlockingTypes`와 활성 알림 전체
   - `live_diag.open_diplo_sessions`: 열려 있는 AI 외교 세션 ID 및 상대 플레이어 ID
   - `live_diag.ready_units`: 아직 명령 대기 중인 유닛 ID·유형·좌표·잔여 이동력·활동 상태
   - `lua_log_tail`: Windows 문명 6 `Logs\Lua.log` 마지막 80줄
4. **협업 루프 (복붙 0회)**
   - 멈춤 로그에 `[Git 자동 업로드 완료] origin/live-diag@...`가 뜨면 채팅에 **"멈췄어 확인해줘"**만 입력합니다.
   - 에이전트가 `origin/live-diag:latest_diag.json`을 직접 읽어 원인을 수정·푸시하면, 노트북에서 `git pull` 후 이어서 주행합니다.

---

## 5. 게임 종료 후 복기 · 키프레임 1초 리플레이 벤치 · 로컬 모델 재학습 루프 (복붙 0회!)

> **편의 기능**: 이제 `runs/<run_id>/turn_trace.jsonl` 같은 긴 파일 경로를 **전혀 복사·붙여넣기 할 필요가 없습니다.** 명령어에 경로를 비워두면 **가장 최근 판을 자동 선택**하고, 번호(`1`, `2`, `3`...)나 `--all` / `--from-runs`로 모든 기록을 자동 처리합니다.

### Step 0. 기록된 판 목록 & 번호 확인 (`vic6 runs`)
```powershell
uv run vic6 runs
```
- `1번(최신)`, `2번(직전)`... 순서로 지도자·최종 턴·승패 상태가 깔끔하게 출력됩니다.

### Step 1. 스톡피쉬형 실수 복기 (`vic6 autopsy`)
```powershell
# 가장 최근 판 자동 복기 (경로 입력 불필요!)
uv run vic6 autopsy

# 목록의 2번 판만 골라 복기 / 최근 3판 한 번에 복기
uv run vic6 autopsy 2
uv run vic6 autopsy --last 3

# 더 촘촘하게 승률 -5%p 이상 하락 턴까지 보기
uv run vic6 autopsy --drop 0.05
```
- **무엇을 보여주나?**
  - 해당 판의 지도자/문명, 시작~종료 턴, 전체 승률 추이(`P(Win)`)와 최종 템포 점수
  - 승률이 급락한 **블런더 턴 목록**과 그 턴에 울린 **긴급 경보(`critical_alerts`)** (예: 초반 방어력 부족, 외교 사절단 미파견, 정착 지연, 독점/비밀결사 타이밍 누락 등)

### Step 2. 실게임 키프레임 자동 저장 & 1초 오프라인 리플레이 벤치 (`vic6 replay-bench`)

실게임(`vic6 play`)을 돌리면 **별도 설정 없이 자동으로** 중요한 국면의 실제 문명 6 지도·도시·유닛·외교 상태 전체(`GameState`)가 `runs/<run_id>/keyframes.jsonl`에 촬영됩니다.

- **자동 저장되는 시점 (2종)**:
  1. **정기 체크포인트 (`CHECKPOINT`)**: `T1, T15, T30, T45, T60, T90, T120, T150`
  2. **블런더 급락 순간 (`BLUNDER`)**: 직전 턴 대비 승률 `P(Win)`이 **`-8%p` 이상 급락**한 턴 (예: 야만인·AI에게 유닛/도시 피해를 입은 직후)
- **왜 강력한가?**
  - 전략 패치(`git pull`) 후 문명 6를 1시간씩 다시 돌려보기 전에, **실제 문명 6에서 수집된 진짜 국면들(`keyframes.jsonl`) 위에서 새 AI 플래너가 어떤 수를 두는지 1초 안에 채점**할 수 있습니다. (단순 합성 시뮬레이터가 아니라 **실제 문명 6 맵·유닛 배치** 그대로 검증!)

#### 사용 명령어
```powershell
# 1) 기본 실행: 누적된 모든 실게임 키프레임 + 내장 스트레스 시나리오 5종 전체 채점 (문명 6 꺼져 있어도 동작!)
uv run vic6 replay-bench

# 2) 내 실게임 키프레임만 단독 채점 (최소 1판 이상 play 실행 후)
uv run vic6 replay-bench --live-only

# 3) 패치 전/후 점수 비교용 JSON 리포트 저장
uv run vic6 replay-bench --json-out runs\bench_before.json
git pull
uv run vic6 replay-bench --json-out runs\bench_after.json

# 4) 특정 폴더의 키프레임만 지정해 채점
uv run vic6 replay-bench --runs-dir runs
```

#### 결과표 읽는 법 (5대 전략 KPI)
| KPI 항목 | 검사 조건 (적용 국면) | 합격(`PASS`) 기준 |
|---|---|---|
| **골드 능동 지출** (`gold_spending`) | 보유 골드 `≥ 240` & 도시 보유 | 유닛 업그레이드·유닛/건물 구매·타일 매입·사절단/외교 거래 중 1개 이상 실행 |
| **민간인 야만인 회피** (`civilian_safety`) | 개척자·건설자 반경 `≤ 2`타일에 적 전투 유닛 존재 | 모든 위험 민간인이 적과 거리가 멀어지는 안전 타일로 대피 (또는 즉시 정착) |
| **방어·전투 대응** (`defense_readiness`) | 도시 반경 `≤ 5`타일에 적 출현 또는 열세 전쟁 중 | 공격·원거리 사격·업그레이드·성벽/전투 유닛 생산·구매 중 1개 이상 실행 |
| **확장·개척자 운용** (`expansion_tempo`) | 이동력이 남은 개척자 존재 | 정착(`UnitFoundCity`) 또는 후보지 이동 실행 |
| **정찰·국경 개방** (`frontier_scouting`) | 이동 가능한 정찰병 존재 또는 평화 문명 국경 미개방 | 안개 경계로 전진하거나 `OPEN_BORDERS` 외교 거래 제안 |

- 국면별 줄에 `[WARN(gold_spending)]`처럼 경고가 뜬다면 **"이 실제 문명 6 국면에서는 골드가 쌓여 있는데 안 썼다"**는 뜻이므로, 채팅에 해당 `scenario_id`와 경고 항목만 알려주시면 바로 전략 로직을 보강할 수 있습니다.

### Step 3. 블런더 턴을 영구 회귀 픽스처로 박제 (`vic6 export-regression`)
```powershell
# 가장 최근 판에서 블런더 자동 추출
uv run vic6 export-regression

# 지금까지 쌓인 모든 판에서 한 번에 추출 (추천!)
uv run vic6 export-regression --all
```
- 블런더가 발생했던 턴의 특징량·승률 낙폭·경보를 `fixtures/regressions/<run_id>_T<턴>.json`에 영구 시험지로 보관합니다.

### Step 4. 실게임 승패 로그를 합쳐 로컬 WinProb 모델 재학습 (`vic6 train-winprob --from-runs`)
```powershell
# runs/ 폴더의 모든 완료된 승리/패배 판(match_outcome.json)을 자동 스캔해 원클릭 재학습!
uv run vic6 train-winprob --from-runs
```
- **내부 동작**:
  - `runs/*/match_outcome.json`의 `won: true/false`를 자동으로 분류해 합성 시뮬레이션 캠페인(`--campaigns 140`)과 합산한 뒤 **L2-Logistic + Boosted-Stumps 앙상블 모델**을 로컬 CPU에서 수 초 만에 학습합니다.
  - 훈련/검증 데이터를 **게임 시드 단위로 엄격 분리**해 데이터 누수(과적합)를 원천 차단합니다.
  - 학습된 가중치는 [`models/civfish_winprob_v1.json`](../models/civfish_winprob_v1.json)에 저장되며, **다음 `vic6 play` / `vic6 advise` 실행부터 별도 설정 없이 자동 로드**됩니다.
- **재학습 출력 지표 읽는 법**:
  - `Accuracy`: 검증 샘플 승패 예측 정확도 (높을수록 좋음)
  - `Brier` / `LogLoss`: 확률 예측 오차 (낮을수록 좋음, `Brier < 0.15` 우수)
  - `ECE`: 확률 보정 오차 — "AI가 70%라고 말했을 때 실제로 70% 이기는가" (0에 가까울수록 정직함)
  - `추론속도`: 턴당 모델 계산 시간 (일반적으로 `< 0.1ms/턴`, 체감 지연 0)

### 한눈에 보는 전체 성장 사이클 (전부 복붙 없이 1줄 명령!)
```text
[0] 패치 적용 직후 1초 점검: git pull && uv run vic6 replay-bench
        ▼
[1] 실게임 풀버전 터보 수집: uv run vic6 play --turbo --max-turns 260 --games 5
        │   (keyframes.jsonl + turn_trace.jsonl + match_outcome.json 자동 저장)
        ├──▶ 멈춤/오류 시 ──▶ origin/live-diag 자동 업로드 ──▶ 원인 수정 & git pull
        ▼
[2] 실게임 기보 1초 재채점 : uv run vic6 replay-bench --live-only
        ▼
[3] 최신 판 블런더 복기   : uv run vic6 autopsy
        ▼
[4] 회귀 픽스처 일괄 추출 : uv run vic6 export-regression --all
        ▼
[5] 실게임 합산 재학습    : uv run vic6 train-winprob --from-runs
        ▼
    models/civfish_winprob_v1.json 자동 갱신 ──▶ [1]로 돌아가 실전 승률 상승 확인
```

---

## 6. 오프라인 벤치마크 명령어 모음 (문명 6 미실행 상태에서도 동작)

> **주의**: 아래 합성 시뮬레이터 벤치마크의 승률은 단순화된 시뮬레이터 기준이며 **실제 문명 6 신 난이도 승률 보증서가 아닙니다.** 실제 문명 6 기보 기반 검증은 **`uv run vic6 replay-bench`**를, 최종 승률 검증은 3~5절의 실게임 풀 완주 데이터로 확인합니다.

```powershell
uv run vic6 replay-bench                  # 실게임 키프레임 + 내장 스트레스 국면 1초 리플레이 채점 (추천!)
uv run vic6 bench-combat --trials 30      # Phase 2: 1UPT 전술 아레나 (신 난이도 5전사 러시 방어)
uv run vic6 bench-economy                 # Phase 3: T1~T150 거시 경제 스노우볼
uv run vic6 bench-endgame --trials 40     # Phase 4: T150~T280 우주공항·레이저·스파이 피니셔
uv run vic6 bench-deity --seeds 50        # Phase 5: 50개 무작위 문명·지도자 오프라인 회귀 벤치마크
uv run vic6 inspect-civ LEADER_BARBAROSSA # 특정 지도자/문명 프로필 규칙(유레카·결사·구획) 조회
uv run vic6 demo-eval                     # 오프라인 Lua 5.1 + FoW + Advisor 데모 출력
```
