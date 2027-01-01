# Architecture Specification — `vic6` (`CivFish`)

## 1. 최종 비전과 실행 형태 결정

본 프로젝트의 최종 목표는 단순히 신(Deity) 난이도를 이기는 블랙박스 봇이 아니라, **체스 엔진 Stockfish / 바둑 AI KataGo처럼 압도적 실력(신 난이도 80~85%+ 승률)과 투명한 수 읽기·평가 근거를 동시에 제공하여 인간 플레이어가 문명 6 고난이도 전략을 쉽게 습득할 수 있는 엔진**을 만드는 것입니다.

### 왜 "외부 로컬 엔진(FireTuner TCP 4318) + 선택적 경량 UI 오버레이 모드"인가?

| 비교 항목 | 인게임 NPC AI 모드 (SQL/BehaviorTree/Lua) | 외부 로컬 엔진 (`vic6`) + 선택적 UI 오버레이 모드 **(채택)** |
| :--- | :--- | :--- |
| **연산 능력** | 문명 6 C++ DLL 비공개로 탐색·정수계획·신경망 불가 | Python/Cython/OR-Tools/ONNX 로컬 연산 100% 활용 가능 |
| **신 난이도 80~85% 승률** | 1UPT 전술 솔버/클러스터 최적화 부재로 구조적 한계 | 전술 빔서치 + 구획 CP-SAT + 할인/유레카 정밀 제어로 달성 가능 |
| **인간 학습 (Stockfish형)** | 상대 AI 강화만 가능, 플레이어에게 수 근거 제시 불가 | **승률 바, Top-K 대안(PV), 타일 하이라이트, 블런더 부검** 완벽 지원 |
| **비용 / Steam 호환** | 무료, Steam Workshop 배포 가능 | **100% 로컬 무료(API \$0)**, Steam판 `EnableTuner 1` 즉시 연결 + 경량 UI 모드는 Steam 모드 폴더에 그대로 탑재 가능 |
| **향후 모드 이식성** | 처음부터 모드 형식 | Phase 5 검증 완료 후, 핵심 매크로 가중치·빌드 규칙을 SQL/Lua 모드로 **증류(Distill) 이식** 가능 |

---

## 2. 단일 엔진 · 3가지 실행 모드 (Unified Engine Modes)

1. **`Autoplay` 모드 (Deity Crusher)**
   - 로컬 Steam 문명 6의 플레이어 0 슬롯에 FireTuner TCP(포트 4318)로 연결해 전 턴을 합법적 `InGame` UI 명령으로 자율 수행합니다.
2. **`Advisor / Analysis` 모드 (Stockfish / KataGo 코치)**
   - 인간 플레이어가 직접 게임을 진행할 때, 엔진은 명령을 실행하지 않고 현재 보드의 `TurnEvaluation`(**승률 바 `P(Win)`**, **예상 승리 턴**, **긴급 가드레일 경보**, **상위 3개 추천 수와 점수 분해 근거**)을 실시간 출력합니다.
   - 추후 경량 인게임 UI 오버레이 모드를 추가하면 추천 구획 타일·공격 경로·위협 범위를 문명 6 맵 위에 직접 하이라이트할 수 있습니다.
3. **`Autopsy / Replay` 모드 (복기 및 블런더 탐지)**
   - 모든 게임의 `turn_trace.jsonl`을 저장해 턴별 승률 변화 곡선과 결정적 실수(예: `-15%p` 이상 승률 급락 턴)를 자동 진단하고, 회귀 테스트 픽스처로 편입합니다.

---

## 3. 4계층 100% 로컬 뉴로-심볼릭 아키텍처

```text
+-----------------------------------------------------------------------+
| Layer 4: Local Strategic Commander & Value Net (100% Local, $0 API)   |
|  - WinProb & Tempo Value Model (Heuristic -> Local LightGBM / ONNX)   |
|  - Macro Stance & Dynamic Victory Pivot (Science/Dom/Culture/Diplo)   |
|  - Full-DLC Random Civ & Leader Compositional Profile Engine          |
+-----------------------------------------------------------------------+
| Layer 3: Exact Economic & Empire Optimizer                            |
|  - Global City Settle Planner + Cluster District Adjacency Solver     |
|  - Exact 40% District Cost Discount Tracker (B >= A and C_t < B/A)    |
|  - Dynamic Eureka/Inspiration Stop Scheduler (60% / 50% / 0% Babylon) |
|  - Marginal ROI Production Queue + Feudalism/Magnus Chop Scheduler    |
|  - Policy Card Exact Delta Optimizer + AI Trade Arbitrage + Era Pacer |
+-----------------------------------------------------------------------+
| Layer 2: 1UPT Tactical Combat & Micro Engine                          |
|  - Exact Civ 6 Combat Math + Joint-Order Beam-Search Tactical Solver  |
|  - Barbarian Scout Interception & Camp Clearing FSM                   |
|  - Fog-Frontier Explorer + Builder Charge TSP Router                  |
+-----------------------------------------------------------------------+
| Layer 1: Hard Invariants, Explainable Trace & Hexagonal Game Bridge   |
|  - FireTuner TCP 4318 Client + InGame Lua Read/Write + Blocker Solver |
|  - Single-Chokepoint Fog-of-War Filter (Lua + Python Double Guard)    |
|  - Pre-EndTurn Hard Invariant Guardrails (CivBench Failure Prevention)|
|  - Offline Fake Civ 6 Lua 5.1 Harness + Tactical/Macro Simulators     |
+-----------------------------------------------------------------------+
```

---

## 4. 핵심 아키텍처 계약 (Hexagonal Ports)

- `StateSource`: `capture_state() -> GameState` (구현체: `LiveFireTunerSource`, `FakeCiv6LuaSource`, `ReplayFixtureSource`)
- `ActionExecutor`: `execute(action: Action) -> ActionResult` (구현체: `LiveFireTunerExecutor`, `FakeCiv6LuaExecutor`, `DryRunAdvisorExecutor`)
- `CivProfileResolver`: `(civ_type, leader_type) -> CivProfile` (Full DLC 모든 문명 + 대체 지도자 페르소나를 특성 조합으로 해석)
- `GuardrailSuite`: `audit(state, profile) -> list[GuardrailAlert]` (하드 불변식 경보)
- `PositionEvaluator`: `evaluate(state, profile) -> TurnEvaluation` (Stockfish형 승률/템포/PV 평가기 — Phase 0 휴리스틱 베이스라인에서 Phase 5 로컬 학습 LightGBM/ONNX 모델로 무중단 교체 가능)

---

## 5. Full DLC 완전 무작위 문명/지도자 설계 원칙

문명 6 Full DLC(Gathering Storm + Rise & Fall + New Frontier Pass + Leader Pass)에는 기본 규칙을 깨는 예외 문명이 다수 존재합니다. 이를 개별 `if`문으로 덕지덕지 붙이지 않고, **모든 엔진 모듈이 참조하는 선언적 제약/수정자 구조(`CivProfile`)**로 모델링합니다.

- `district_rules`: 갈리아(도심 인접 전문 구획 불가), 베트남(숲/열대우림/습지 위만 배치), 콩고 음벰바(성지 불가), 한국(서원 언덕·인접 구획 페널티), 독일(한자 상업 인접 +2) 등
- `settle_rules`: 마오리 쿠페(1턴 해상 시작, 보너스 수확 불가), 마야(수도 6타일 내 +10%/밖 -15%, 담수 주거 보너스 없음), 러시아/캐나다(툰드라 고가치), 말리/누비아(사막 고가치) 등
- `tech_civic_rules`: 바빌론 함무라비(`eureka_boost_fraction = 1.0`, `eureka_stop_threshold = 0.0`), 중국(`0.50` / `0.50`), 일반 문명(`0.40` / `0.60`)
- `economy_rules`: 말리(생산 -30% → 골드/신앙 구매 가중치 상향), 포르투갈(해상 국제 교역 전용), 영락제(리가 프로젝트 활용), 길가메시(첫 만남 즉시 우호 선언)
- `live_gameinfo_sync` (Phase 1): 실게임 연결 시 `GameInfo` 테이블을 동적으로 읽어 누락된 DLC 고유 유닛/구획/건물까지 자동 매핑합니다.

---

## 6. 기본 게임 모드 통합 설계 (비밀 결사 + 독점 기업)

본 프로젝트는 **비밀 결사(Secret Societies)**와 **독점 기업(Monopolies & Corporations)** 모드를 디폴트로 간주하고, 별도 애드온이 아닌 **엔진 1급 도메인(First-Class Domain)**으로 설계합니다.

1. **비밀 결사(Secret Societies) 최적화**:
   - 4대 결사(미네르바의 부엉이 / 공허의 노래꾼 / 헤르메스 결사 / 핏빛 서약)의 발견 상태·초기 무료 총독 타이틀·가입 불가역성을 상태 모델에 명시합니다.
   - 문명 특성(`CivProfile`)·신앙 산출 잠재력·인접 이웃 위협도·승리 루트에 따라 최적 결사를 선택합니다(범용 1순위 **미네르바의 부엉이**, 신앙/문화/기념비성 시너지 **공허의 노래꾼**, 협소 정복 피벗 **핏빛 서약**, 지맥 RNG 리스크가 큰 **헤르메스 결사**는 지맥 기대값 검증 시에만 선택).
   - 타 문명과 결사가 다를 때 발생하는 **외교 우호도 페널티**를 초반 생존/외교 평가에 반영합니다.
2. **독점 기업(Monopolies & Corporations) 최적화**:
   - 사치자원별 보유 수량 및 세계 점유율(`>= 60%` 독점 판정)을 추적하여 **통화(Currency) 직후 산업 시설(2개+)**, **경제학(Economics) 직후 위대한 상인 기업 전환(3개+)** 및 **제품(Product) 생산 → 핵심 도시(수도/핑갈라/우주공항) 집중 슬롯 배치**를 스케줄링합니다.
   - **결사 × 독점 시너지**: 미네르바(황금 금고·상업중심지·위대한 상인 폭증 → 기업/증권거래소 제품 슬롯) 및 공허의 노래꾼(고대 신의 오벨리스크 → 초반 전 도시 제품 슬롯 확보) 시너지를 점수 함수에 통합합니다.
   - **독점 관광 경보**: 신 난이도 AI가 사치자원 독점으로 +100~300% 관광 배수를 터뜨려 조기 문화 승리를 노리는 패턴을 `RIVAL_VICTORY_IMMINENT` 가드레일에서 상시 감시합니다.

