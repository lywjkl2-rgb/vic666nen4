# CivFish (`vic6`) 연구 일지 (Research Journal)

문명 6 신(Deity) 난이도 **승률 80~85%+** 달성 및 인간 전략 학습용 **100% 로컬 스톡피쉬형 AI 엔진** 개발 기록입니다.  
채팅 보고는 핵심 요약만 간결하게 유지하고, 모든 페이즈 일지는 아래 **3단 구조**로 통일해 기록합니다:
1. **무엇을, 어떻게 구현했는가?** (가감 없는 실제 작업·기술 용어·벤치마크 수치)
2. **💡 용어 쉬운 풀이** (등장한 어려운 전문 용어 풀이)
3. **🧩 일상 비유로 한눈에 정리 (최종 요약)** (전체 과정을 일상 비유 하나로 쉽게 묶은 마무리)

---

## 페이즈별 일지 목차

| 단계 | 제목 | 상태 | 커밋 | 일지 파일 |
|---|---|---|---|---|
| **Phase 0** | 아키텍처·도메인 모델·풀 DLC 규칙·전장의 안개(FoW) 가드 | 완료 | `3386442` | [phase0_foundation.md](./phase0_foundation.md) |
| **Phase 1** | FireTuner TCP 4318 바이너리 브리지·블로커 프로브·텔레메트리 | 완료 | `17260d6` | [phase1_firetuner_bridge.md](./phase1_firetuner_bridge.md) |
| **Phase 2** | 1UPT 전투 물리·빔 서치 전술 솔버·개척지 최적화·초반 생존 FSM | 완료 | `e974389` | [phase2_tactics_and_survival.md](./phase2_tactics_and_survival.md) |
| **Phase 3** | 수학적 거시 경제 엔진 (구획 클러스터·40% 할인·60% 유레카·ROI·정책/교역) | 완료 | `88e7f0b` | [phase3_mathematical_economy.md](./phase3_mathematical_economy.md) |
| **Phase 4** | 종반 과학 피니셔·적응형 타이밍 전쟁·라이벌 방해/스파이·Live Advisor 고도화 | 완료 | `9e71f4e` | [phase4_endgame_and_counterplay.md](./phase4_endgame_and_counterplay.md) |
| **Phase 5** | 대규모 신 난이도 무작위 문명 검증·오토시 자동 회귀·로컬 경량 WinProb 모델 학습 | 완료 | `90b200f` | [phase5_validation_and_local_ml.md](./phase5_validation_and_local_ml.md) |
| **Live Hardening** | 실게임 자동화 병목 12종 전수 점검·Firaxis 공식 API 교정·안티행 하드닝 | 완료 | *(최신)* | [live_hardening_log.md](./live_hardening_log.md) |

---

## 기본 프로젝트 설정 요약

- **실행 환경**: Windows 11 Steam 문명 6 풀 DLC (외부 100% 로컬 Python 엔진 ↔ FireTuner TCP `4318`)
- **기본 게임 모드**: 비밀 결사(Secret Societies) **ON** + 독점 기업(Monopolies & Corporations) **ON**
- **검증 문명 풀**: 100% 무작위 표준 문명 + 100% 무작위 지도자(대체 페르소나 포함)
- **런타임 비용**: 100% 로컬 실행 (클라우드 API 비용 `$0`)
- **공정성 원칙**: 치트 0, 전장의 안개(FoW) 훔쳐보기 0, 세이브 로드 0
