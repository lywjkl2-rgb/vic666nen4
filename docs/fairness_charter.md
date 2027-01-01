# Fairness & Benchmark Charter (`vic666nen4`)

"신(Deity) 난이도 승률 80~85%+" 주장이 꼼수나 체리피킹이 아닌 **과학적으로 검증된 실력**임을 보증하기 위한 불변 헌장입니다.

---

## 1. 공정성 불변 규칙 (Non-Negotiable Rules)

1. **전장의 안개 100% 준수 (Zero Fog-of-War Peeking)**
   - Lua 쿼리 단일 관문에서 `PlayersVisibility[localPlayerID]:IsRevealed(x, y)`가 `false`인 타일은 **절대 출력하지 않습니다**.
   - `IsVisible(x, y)`가 `false`인 타일의 적 유닛, 야만인 이동, 미확인 주둔지 생성 정보는 **절대 읽지 않습니다**.
   - 미조우 문명(`HasMet == false`)의 상세 수치·위치 정보는 읽지 않습니다.
   - Python 수신 계층(`fow_guard.py`)에서 2차 무결성 검사를 수행하며, CI에 **숨겨진 비밀 타일/적 유닛 침투 누출 차단 테스트(`test_fow_no_leak.py`)**를 영구 포함합니다.
2. **무치트 합법 명령 (Zero Cheats / UI-Legal Actions Only)**
   - 게임 메모리 변조, `GameCore_Tuner`를 통한 자원/유닛 생성, 난수 조작을 일절 금지합니다.
   - 오직 인간 플레이어가 UI에서 수행할 수 있는 합법 명령(`UnitManager.RequestOperation`, `CityManager.RequestOperation`, `DealManager.SendWorkingDeal`, `UI.RequestPlayerOperation` 등)만 실행합니다.
3. **무세이브로드 (Zero Save-Scumming)**
   - 평가 런에서는 단 한 번의 되돌리기(Reload)도 허용하지 않습니다. 게임 크래시로 인한 자동 재기동 시에도 직전 자동저장 턴에서 동일 시드로 이어서 진행하며 크래시 발생 횟수를 리포트에 명시합니다.
4. **인공적 치즈/익스플로잇 배제**
   - AI의 명백한 버그성 무한 골드 착취(예: 패치 전 무한 거래 버그 등)를 금지하고, 정상적인 Gathering Storm 최신 스팀 패치 규칙 내의 공정한 거래만 사용합니다.

---

## 2. 표준 벤치마크 규격 (Standard Full-DLC Random Deity Benchmark)

| 설정 항목 | 표준 규격 |
| :--- | :--- |
| **버전 / DLC** | Civilization VI Steam 최신 빌드, Gathering Storm + Full DLC 전체 활성 |
| **난이도** | 신 (Deity, 플레이어 0 = 인간 보너스 0%, 상대 AI = 표준 신 난이도 보너스) |
| **플레이어 문명 & 지도자** | **100% 완전 무작위 문명 & 완전 무작위 지도자** (대체 지도자/페르소나 포함) |
| **게임 속도 / 맵 크기** | 보통 속도 (Standard), 소형(6인) 및 표준(8인) 균형 배분 |
| **맵 유형** | 대륙 (Continents) 50% + 판게아 (Pangaea) 50% (추후 7대양/군도 보조 테스트) |
| **자원 / 시작 위치 / 재난** | 모두 표준 (Standard), 재난 강도 2 |
| **게임 모드 (기본 채용)** | **비밀 결사 (Secret Societies) ON + 독점 기업 (Monopolies & Corporations) ON** (사용자 표준 환경, 이외 영웅·좀비·아포칼립스·극적인 시대 등은 OFF) |
| **승리 조건** | 과학, 문화, 정복, 종교, 외교 활성 (독점 관광 배수 급증에 따른 조기 문화 승리/패배 감지 포함) |

---

## 3. 통계적 검증 프로토콜

- **Dev / Tuning Suite (20 고정 시드)**: 개발 중 회귀 비교 및 알고리즘 개선 측정용 (초반 러시 5, 협소 스타팅 5, 특수 규칙 지도자 5, 표준 혼합 5).
- **Held-Out Evaluation Suite ($N \ge 40$ 미공개 무작위 시드)**: 최종 승률 산출용. 튜닝에 절대 사용하지 않은 새 시드와 완전 무작위 문명/지도자로만 실행.
- **필수 보고 지표**:
  1. 승률 및 **95% Wilson 신뢰구간** (목표: 점추정 80~85%+)
  2. 승리 유형 분포 (과학 / 정복 / 문화 / 외교) 및 승리 턴 중앙값·IQR
  3. 턴 마일스톤 KPI (T50 도시수, T100 도시수/과학/문화, T150 과학/생산)
  4. **패배 원인 분류표** (`EARLY_RUSH`, `BARBARIANS`, `CRAMPED_SPAWN`, `RIVAL_RELIGION`, `RIVAL_CULTURE`, `RIVAL_SCIENCE`, `LOYALTY_COLLAPSE`, `RUNTIME_BUG`)
  5. FoW 누출 검사 결과 (항상 `0`) 및 평균 턴당 소요 시간
