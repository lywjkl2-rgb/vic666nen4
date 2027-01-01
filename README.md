# vic666nen4 (`CivFish` / `vic6`)

**100% 로컬 실행 · Stockfish/KataGo 지향 문명 6(Civilization VI: Gathering Storm Full DLC) 초고승률 AI 엔진**

> **목표**: 무치트 · 전장의 안개(FoW) 100% 준수 · **Full DLC(비밀 결사 + 독점 기업 모드 기본 채용)** · **완전 무작위 표준 문명 & 완전 무작위 지도자** 조건에서 **신(Deity) 난이도 승률 80~85%+** 달성, 그리고 체스 엔진 Stockfish / 바둑 AI KataGo처럼 **로컬 학습 승률 평가 바(`P(Win)`) · 상위 후보 수(PV) · 수학적 근거**를 통해 인간이 고난이도 전략을 쉽게 배울 수 있는 엔진 구축.

---

## 핵심 아키텍처 (Phase 0 → Phase 5 완결)

| 레이어 | 핵심 모듈 | 역할 |
|---|---|---|
| **Domain & Rules** | `src/vic6/domain/`, `src/vic6/rules/` | 정확한 `odd-r` 육각 좌표계, 조합형 Full-DLC `CivProfile`, 비밀 결사 + 독점 기업 28종 사치자원 공식, 13종 하드 가드레일 |
| **Bridge (Win11)** | `src/vic6/bridge/` | FireTuner TCP `4318` 바이너리 클라이언트, 내장 Lua 5.1 FoW 가드(누출 0건), UI 합법 액션 컴파일러, 블로커 리졸버 |
| **Tactics (Phase 2)** | `src/vic6/tactics/` | 1UPT 전투 물리(ZoC·LoS·포위), 합동 공격 순서 빔 서치 솔버, 개척지 최적화, 3상태 초반 생존 FSM |
| **Economy (Phase 3)** | `src/vic6/economy/` | 다중 도시 구획 클러스터 최적화, 40% 구획 할인 Lock-in, 60%/50%/0% 유레카 컷, 한계 ROI 생산·건설자/독점/마그누스 라우터, 정책 델타, 교역 차익거래 |
| **Endgame (Phase 4)** | `src/vic6/endgame/` | 다중 우주공항·핑갈라·왕립학회 건설자 가속·병렬 레이저, 독점 문화/외교 피벗, 협소 입지 타이밍 전쟁·선약탈·빅토르 충성도, 방첩·로켓방해 스파이 |
| **Local ML & Eval (Phase 5)** | `src/vic6/eval/`, `src/vic6/sim/` | 100% 로컬 무의존성 `LocalWinProbModel` (L2 Logistic + Boosted Stumps GBDT, `<0.2ms` CPU 추론, `$0` API), 자동 오토시 회귀 픽스처, 50+ 무작위 문명 신 난이도 벤치마크 |

---

## 빠른 시작

```bash
# 1) 의존성 설치 및 전체 검증
uv sync --dev
uv run pytest -v
uv run ruff check src tests && uv run mypy src

# 2) 엔진 진단 & 스톡피쉬형 데모 평가
uv run vic6 doctor
uv run vic6 demo-eval

# 3) 오프라인 전 구간 벤치마크
uv run vic6 bench-combat --trials 30
uv run vic6 bench-economy
uv run vic6 bench-endgame --trials 40
uv run vic6 bench-deity --seeds 50
```

- **Windows 11 Steam 실게임 연결 & 실시간 코칭/자율 플레이 가이드**: [docs/windows11_quickstart.md](docs/windows11_quickstart.md)
- **단계별 상세 구현 & 쉬운 용어 풀이 · 일상 비유 연구 일지**: [research_journal/README.md](research_journal/README.md)

---

## 문서

- [research_journal/README.md](research_journal/README.md) — Phase 0~5 상세 연구 일지 (실제 작업 + 쉬운 용어 풀이 + 일상 비유 정리)
- [docs/windows11_quickstart.md](docs/windows11_quickstart.md) — Windows 11 Steam 실게임 실행·코칭·재학습 가이드
- [docs/architecture.md](docs/architecture.md) — 4계층 로컬 뉴로-심볼릭 아키텍처 설계
- [docs/fairness_charter.md](docs/fairness_charter.md) — 무치트 · 전장의 안개 100% 준수 · 공정 검증 헌장
- [docs/working_rules.md](docs/working_rules.md) — 연구 일지 3단 구조 및 품질 게이트 규칙