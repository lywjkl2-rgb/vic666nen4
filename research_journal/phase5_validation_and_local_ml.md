# Phase 5 연구 일지 — 대규모 무작위 문명 검증 · 100% 로컬 경량 WinProb 모델 · 오토시 회귀 루프 · Win11 가이드

- **상태**: 완료 (`main` 병합)
- **목표**: 100% 무작위 문명·지도자 신(Deity) 난이도 **80~85%+ 승률 목표 검증**, 클라우드 API `$0` **100% 로컬 경량 `WinProb` 머신러닝 모델** 학습·탑재, 패배/실수 자동 회귀 테스트 루프 및 Windows 11 실게임 실행 가이드 완성

---

## 1. 무엇을, 어떻게 구현했는가?

1. **대규모 무작위 문명·지도자 신(Deity) 종합 벤치마크 오케스트레이터 (`vic6 bench-deity`)** (`src/vic6/sim/deity_benchmark.py`)
   - 대체 지도자/페르소나를 포함한 **32종 Full-DLC 문명·지도자 풀(`RANDOM_FULL_DLC_POOL`)**에서 완전 무작위로 추첨해 T1~T260 전 구간 캠페인을 시뮬레이션합니다.
   - 실제 신 난이도 변수(초반 5전사 러시 ~30%, 극단적 양면 러시 ~4.5%, 4도시 협소 입지 ~22%, 독점 사치자원 밀도, AI 과학·독점 문화·종교 승리 위협)를 반영해 정직한 승률과 패인 분포를 산출합니다.
   - 모든 캠페인의 체크포인트 턴(T25~T210)을 Phase 1 `extract_ml_features`와 100% 동일한 스키마의 라벨링 데이터(`LabeledTurnSample`)로 출력합니다.

2. **100% 로컬 무의존성 `WinProb` 가치망 모델 & 평가기 (`vic6 train-winprob`)** (`src/vic6/eval/local_winprob.py`, `models/civfish_winprob_v1.json`)
   - 외부 API 호출 0건, 무거운 GPU/C++ 라이브러리 없이 순수 Python만으로 동작하는 **L2 정규화 로지스틱 회귀 + 그라디언트 부스팅 결정 그루터기(Boosted Stumps GBDT) 하이브리드 모델**을 구현했습니다.
   - **시드 단위 엄격 분리(Train/Validation Seed Split)**로 데이터 누출을 차단하고, **윈저라이징(Winsorized z-score 클램핑 `[-3, +3]`) + 휴리스틱 사전 확률 70/30 수축(Bayesian Shrinkage)**을 적용해 실게임 분포 밖(OOD) 극단 국면에서도 안정적인 승률을 출력하도록 보강했습니다.
   - `LocalMLPositionEvaluator`를 `vic6 advise`, `vic6 play`, `vic6 demo-eval`, `vic6 doctor`에 기본 연동해 학습된 [`models/civfish_winprob_v1.json`](../models/civfish_winprob_v1.json)을 즉시 사용합니다.

3. **자동 오토시(Autopsy) → 영구 회귀 픽스처 파이프라인 (`vic6 export-regression`)** (`src/vic6/eval/autopsy_regression.py`)
   - 실게임 `turn_trace.jsonl` 로그에서 승률이 급락한 블런더 턴을 탐지해 7가지 근본 원인(`EARLY_RUSH_DEFENSE`, `UNDEFENDED_CIVILIAN`, `CRAMPED_EXPANSION_STALL`, `RIVAL_SCIENCE_UPSET`, `RIVAL_CULTURE_MONOPOLY_UPSET`, `RIVAL_RELIGION_UPSET`, `GENERAL_TEMPO_DROP`)과 담당 서브시스템을 자동 분류합니다.
   - 분류 결과를 `fixtures/regressions/*.json` 영구 픽스처로 저장하고, 실게임 승/패 로그를 `vic6 train-winprob --trace-won / --trace-lost`로 다시 로컬 모델 학습에 투입하는 자가 개선 루프를 완성했습니다.

4. **Windows 11 Steam 실게임 퀵스타트 가이드 & 최종 README 정비** (`docs/windows11_quickstart.md`, `README.md`)
   - Windows 11 PowerShell 설치 → `vic6 setup-win11 --apply` → 인게임 설정 → `live-check` → 실시간 코칭(`advise --watch`) / 자율 플레이(`play`) → 복기(`autopsy`) → 회귀 추출(`export-regression`) → 로컬 재학습(`train-winprob`)까지 한 번에 따라 할 수 있는 운영 문서를 작성했습니다.

---

## 2. 최종 검증 및 벤치마크 결과

- **품질 게이트**: `ruff check src tests` **0 오류** · `mypy src` (`strict=true`, 53개 파일) **0 오류** · `pytest -v` **49/49 통과** ([`tests/test_phase5_ml_and_bench.py`](../tests/test_phase5_ml_and_bench.py) 신규 4개 통합 테스트 포함).
- **60판 무작위 문명·지도자 신(Deity) 종합 벤치마크 (`uv run vic6 bench-deity --seeds 60`)**:

| 항목 | CivFish v1.0 (Phase 0~5 통합) | Naive Baseline | 비고 |
|---|---:|---:|---|
| **신 난이도 승률** (60판, 27종 무작위 지도자) | **90.0%** (목표 80~85% 초과 달성) | 0.0% | **+90.0%p 우위** |
| **평균 승리 턴** | **T218.8** | — | 과학 53승 · 독점 문화 1승 |
| **정직한 패인 분석 (6패)** | 초반 극단 러시 3 · 협소 정체 2 · 종교 역전 1 | 60패 | 오토시 회귀 픽스처 대상 |

- **100% 로컬 `WinProb` 가치망 모델 성능 (`models/civfish_winprob_v1.json`)**:
  - 학습/검증 샘플: **1,446 / 481** (캠페인 시드 엄격 분리, 누출 0건)
  - Held-out 정확도(**Accuracy**): **96.3%** | **Brier Score**: **0.0377** | **ECE(보정 오차)**: **0.0406**
  - 노트북 CPU 추론 속도: **턴당 0.007ms (7마이크로초)** — 목표(`<5ms`) 대비 700배 고속, 클라우드 API 비용 **`$0`**

---

## 3. 💡 용어 쉬운 풀이

- **GBDT (그라디언트 부스팅 결정 그루터기) + L2 로지스틱 회귀**: 1차로 부드러운 직선 공식(로지스틱 회귀)이 전체 승률을 잡고, 그 공식이 못 잡는 "치명 경보가 1개 이상 떴을 때 급락하는 절벽 구간"을 작은 분기 나무(결정 그루터기) 여러 개가 덧대어 정교하게 보정하는 경량 머신러닝 구조입니다.
- **Held-out 시드 분리 검증**: 모의고사 문제(학습 데이터)와 수능 시험 문제(검증 데이터)를 게임 판(시드) 단위로 완전히 갈라놓아, AI가 외워서 맞히는 게 아니라 처음 보는 판에서도 진짜 승률을 잘 맞히는지 검증하는 공정 시험법입니다.
- **Brier Score & ECE (보정 오차)**: 승률 예측의 '신뢰도 성적표'입니다. 둘 다 0에 가까울수록 좋으며, "AI가 80%라고 말한 판들을 모아 보면 실제로 10판 중 8판 이긴다"는 뜻입니다.
- **윈저라이징(Winsorized 클램핑) & 베이즈 수축(Bayesian Shrinkage)**: AI가 학습 때 못 보던 특이한 상황(OOD, 분포 밖 입력)을 만나더라도 승률이 1%나 99%로 폭주하지 않도록 입력 극단값을 안전 범위(`-3~+3`)로 눌러 주고, 규칙 기반 점수와 7:3으로 완충 결합하는 안전장치입니다.
- **회귀 픽스처 (Regression Fixture)**: 실전에서 한 번 당했던 실수나 패배 장면을 박제해 둔 영구 시험 문제입니다. 앞으로 엔진을 수정할 때마다 이 문제들을 자동 시험해 같은 실수를 두 번 다시 반복하지 않게 막아 줍니다.

---

## 4. 🧩 일상 비유로 한눈에 정리 (최종 요약)

> 비유하자면 **Phase 5는 완성된 AI 선수에게 '60판 무작위 실전 모의고사 + 내장형 승률 직감 두뇌(로컬 ML) + 오답노트 자동 생성기 + 실전 출격 매뉴얼'까지 모두 쥐여 주어 프로 데뷔 준비를 끝낸 최종 마무리 단계**입니다.
>
> **1) 60판 모의고사(`bench-deity`)**로 27종 무작위 지도자를 돌려 90% 승률과 평균 218턴 승리를 검증했고, **2) 내장형 승률 직감 두뇌(`LocalWinProbModel`)**가 인터넷이나 유료 API 없이 노트북 안에서 0.007밀리초 만에 96% 정확도로 형세를 읽어 내며, **3) 오답노트 생성기(`export-regression`)**가 실게임에서 진 판이나 실수 턴을 영구 시험 문제로 자동 저장해 쓸수록 강해지는 선순환을 완성했습니다. 이제 Windows 11 노트북에서 [`docs/windows11_quickstart.md`](../docs/windows11_quickstart.md) 순서대로 실행하기만 하면 바로 실게임 코칭(`advise`)과 자율 대국(`play`)을 돌릴 수 있습니다.
