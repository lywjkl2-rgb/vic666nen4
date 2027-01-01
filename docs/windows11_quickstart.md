# Windows 11 Steam 실게임 퀵스타트 가이드 (`CivFish` / `vic6`)

> **중요**: 반드시 **Windows 11 네이티브 PowerShell 또는 Windows Terminal**에서 실행하세요. WSL2에서는 문명 6 FireTuner TCP 브리지(`127.0.0.1:4318`)가 안정적으로 붙지 않습니다.

---

## 1. 최초 1회 설치 (PowerShell)

```powershell
# 0) uv가 아직 설치되어 있지 않은 경우 1회 설치 (설치 후 PowerShell 창을 닫고 다시 열기!)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 1) 리포지토리 클론 및 진입
git clone https://github.com/lywjkl2-rgb/vic666nen4.git
cd vic666nen4

# 2) uv로 Python 3.12 + 로컬 의존성 동기화 (클라우드 API 키 불필요)
uv sync --dev

# 3) 로컬 엔진 · Lua 5.1 FoW 가드 · 학습된 WinProb 모델 진단
uv run vic6 doctor

# 4) 문명 6 AppOptions.txt 자동 탐지 및 EnableTuner 1 설정 (원본 백업 자동 생성)
uv run vic6 setup-win11 --apply
```

---

## 2. 문명 6 (Steam 풀 DLC) 게임 내 설정

1. 문명 6를 **완전히 종료했다가 다시 실행**합니다 (`EnableTuner 1` 반영).
2. **게임 옵션 → 게임**에서 **`자동 턴 종료(Auto End Turn)`를 OFF**로 둡니다.
3. 별도의 `FireTuner.exe` 창은 **닫아 둡니다** (문명 6는 동시에 1개 TCP 연결만 허용).
4. **싱글플레이 새 게임** 설정:
   - 난이도: **신 (Deity)**
   - 규칙: **Gathering Storm (풀 DLC)**
   - 게임 모드: **비밀 결사(Secret Societies) ON** + **독점 기업(Monopolies & Corporations) ON**
   - 문명 / 지도자: **무작위 (Random)**

---

## 3. 실시간 연결 점검 및 실행 모드

### A. 연결 & 전장의 안개(FoW) 정상 여부 확인
```powershell
uv run vic6 live-check
```
- `FoW Snapshot OK`와 현재 턴·지도자·비밀 결사/독점 기업 활성 여부가 뜨면 준비 완료입니다.

### B. 스톡피쉬형 실시간 코칭 모드 (`Advisor` — 게임 조작 없음, 인간 학습용)
```powershell
uv run vic6 advise --watch
```
- 매 턴이 바뀔 때마다 자동으로 **로컬 GBDT 승률 `P(Win)`**, **하드 가드레일 경보**, **1순위 최선 수 vs 2순위 차선 수(PV) 및 점수 격차**를 출력합니다.

### C. 자율 플레이 모드 (`Autoplay` — 신 난이도 AI 단독 실행)
```powershell
uv run vic6 play --max-turns 50
```
- 매 턴 플레이와 동시에 `runs/run_YYYYMMDD_HHMMSS/turn_trace.jsonl` 블랙박스 텔레메트리를 기록합니다.

---

## 4. 게임 종료 후 복기 · 회귀 픽스처 · 로컬 모델 재학습 루프

```powershell
# 1) 승률 급락(블런더) 턴 자동 복기
uv run vic6 autopsy runs/<run_id>/turn_trace.jsonl

# 2) 실수 턴을 영구 회귀 테스트 픽스처(JSON)로 자동 추출
uv run vic6 export-regression runs/<run_id>/turn_trace.jsonl --out fixtures/regressions

# 3) 실게임 로그를 반영해 로컬 WinProb 모델(models/civfish_winprob_v1.json) 재학습
uv run vic6 train-winprob --campaigns 120 --trace-won runs/<win_run>/turn_trace.jsonl
```

---

## 5. 오프라인 벤치마크 명령어 모음 (문명 6 미실행 상태에서도 동작)

```powershell
uv run vic6 bench-combat --trials 30      # Phase 2: 1UPT 전술 아레나 (신 난이도 5전사 러시 방어)
uv run vic6 bench-economy                 # Phase 3: T1~T150 거시 경제 스노우볼
uv run vic6 bench-endgame --trials 40     # Phase 4: T150~T280 우주공항·레이저·스파이 피니셔
uv run vic6 bench-deity --seeds 50        # Phase 5: 50개 무작위 문명·지도자 풀게임 신 난이도 승률
```
