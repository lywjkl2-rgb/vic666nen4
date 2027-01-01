# vic666nen4 (`CivFish` / `vic6`)

**100% 로컬 실행 · Stockfish/KataGo 지향 문명 6(Civilization VI: Gathering Storm Full DLC) 초고승률 AI 엔진**

> **목표**: 무치트 · 전장의 안개(FoW) 100% 준수 · **Full DLC(비밀 결사 + 독점 기업 모드 기본 채용)** · **완전 무작위 표준 문명 & 완전 무작위 지도자** 조건에서 **신(Deity) 난이도 승률 80~85%+** 달성, 그리고 체스 엔진 Stockfish / 바둑 AI KataGo처럼 **승률 평가 바·상위 후보 수(PV)·수학적 근거**를 통해 인간 플레이어가 고난이도 문명 6 전략을 직관적으로 학습할 수 있는 엔진 구축.

---

## 핵심 설계 원칙

1. **100% 로컬 실행 (클라우드 API 비용 \$0)**
   - 런타임에 외부 LLM API를 호출하지 않습니다.
   - **정밀 조합 최적화(구획/정책/경제) + 1UPT 육각 전술 빔서치 + 하드 불변식 가드레일 + 경량 로컬 학습 모델(승률/템포 가치망)** 구조로 노트북 CPU에서 턴당 1~3초 내에 동작합니다.
2. **Stockfish / KataGo형 설명 가능성 (Explainable AI)**
   - 모든 의사결정은 단순 명령 실행이 아니라 `DecisionTrace`(선택 수 + 상위 대안 후보 수 PV + 항목별 점수 분해 + 한국어 설명)와 `TurnEvaluation`(승률 추정치 `P(Win)`, 예상 승리 턴, 치명적 실수/경보)을 생성합니다.
   - 동일한 핵심 엔진 하나로 **3가지 모드**를 지원합니다:
     - `Autoplay`: 플레이어 0 슬롯을 자율 플레이하여 신 난이도를 격파
     - `Advisor / Analysis`: 인간이 직접 플레이할 때 실시간으로 최선수·승률 변동·구획/전술 근거를 제시 (추후 경량 Steam UI 오버레이 모드 연동 가능)
     - `Autopsy / Replay`: 게임 종료 후 턴별 승률 그래프 및 패인(블런더 턴) 자동 부검
3. **Full DLC · 완전 무작위 문명 & 지도자 대응**
   - 75개+ 지도자를 하드코딩 `if/else`로 분기하는 대신, **선언적 특성 조합 엔진(`CivProfile`)**과 실게임 `GameInfo` 동기화를 통해 함무라비(유레카 100%), 쿠페(해상 시작), 베트남(숲/열대우림/습지 전용 구획), 갈리아(도심 인접 구획 금지), 마야(6타일 반경), 말리(골드 구매 중심) 등 모든 특수 규칙 문명을 구조적으로 처리합니다.
4. **오프라인 우선 개발 & CI 검증 (Hexagonal Architecture)**
   - 문명 6를 띄우지 않고도 **내장 Lua 5.1 런타임(`lupa`) 기반 가짜 문명 6 브리지**와 **전투 아레나 / 거시 경제 시뮬레이터**로 모든 쿼리·FoW 누출 방지·전술·구획 공식을 초고속 검증합니다.

---

## 빠른 시작 (Phase 0 오프라인 개발/검증)

```bash
# 의존성 설치 (uv 기준)
uv sync --dev

# 전체 테스트 (FoW 누출 차단, Lua 5.1 브리지, 헥스 기하, 전투/구획할인 공식, 가드레일)
uv run pytest

# 정적 검사 및 타입 검증
uv run ruff check src tests
uv run mypy src

# CLI 상태 확인 및 샘플 문명/평가 데모
uv run vic6 doctor
uv run vic6 inspect-civ LEADER_HAMMURABI --civ CIVILIZATION_BABYLON_STK
uv run vic6 demo-eval
```

## Windows 11 Steam 실게임 연결 (Phase 1)

> ⚠️ 반드시 **Windows 11 네이티브 PowerShell / 터미널**에서 실행하세요 (WSL2에서는 FireTuner TCP 브리지가 불안정합니다).

```powershell
# 1. AppOptions.txt 자동 탐색 및 EnableTuner 1 적용 (원본 백업 자동 생성)
uv run vic6 setup-win11 --apply

# 2. 문명 6(Steam) 완전 재시작 후 인게임 옵션 -> 게임에서 '자동 턴 종료' OFF
#    (비밀 결사 + 독점 기업 ON, 신 난이도 싱글플레이 게임 진입 — FireTuner.exe는 닫아두기)

# 3. FireTuner TCP 4318 핸드셰이크 + FoW 스냅샷 + 블로커 진단
uv run vic6 live-check

# 4-A. Stockfish형 실시간 코치 (읽기 전용, 게임 조작 없음)
uv run vic6 advise --watch

# 4-B. Phase 1 완주 MVP 자율 플레이 + turn_trace.jsonl 기록
uv run vic6 play --max-turns 20

# 5. 기록된 게임 복기 및 블런더 턴 탐지
uv run vic6 autopsy runs/<run_id>/turn_trace.jsonl
```

---

## 문서

- [docs/architecture.md](docs/architecture.md) — 4계층 로컬 뉴로-심볼릭 아키텍처 및 Stockfish형 실행/학습 모드 설계
- [docs/fairness_charter.md](docs/fairness_charter.md) — 무치트 · 전장의 안개 100% 준수 · 40+판 통계 검증 헌장
- [docs/roadmap.md](docs/roadmap.md) — Phase 0 → Phase 5 단계별 빌드업 순서, 의존성 및 통과 기준(Exit Gates)