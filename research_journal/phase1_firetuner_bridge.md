# Phase 1 연구 일지 — FireTuner TCP 4318 브리지 · 블로커 프로브 · 텔레메트리

- **상태**: 완료 (`17260d6`, `main` 병합)
- **목표**: 외부 100% 로컬 Python 엔진이 실행 중인 Windows 11 Steam 문명 6와 안전하게 실시간 통신하며 턴을 읽고·명령하고·기록하는 파이프라인 완성

---

## 1. 무엇을, 어떻게 구현했는가?

1. **FireTuner TCP 4318 바이너리 클라이언트** (`src/vic6/bridge/tuner_client.py`)
   - 문명 6 공식 디버그 프로토콜인 `[4바이트 길이][4바이트 태그][UTF-8 페이로드 + NUL]` 패킷을 직접 송수신합니다.
   - `APP:` / `LSQ:` 핸드셰이크로 `InGame` Lua 상태를 자동 탐색하고, 완료 표시(센티넬)로 명령 종료를 대기 시간 없이 정확히 판별합니다.
2. **Windows 11 Steam 설정 헬퍼** (`src/vic6/bridge/win11_setup.py`, `vic6 setup-win11`)
   - Windows 11 `AppOptions.txt` 경로를 자동 탐지해 백업 후 `EnableTuner 1`을 켜고, WSL2 실행 실수나 포트 충돌을 사전 진단합니다.
3. **UI 합법 액션 컴파일러 & 블로커 프로브** (`src/vic6/bridge/action_compiler.py`, `blocker_resolver.py`, `lua/blocker_probe.lua`)
   - Python 액션 객체(이동·공격·생산·기술·사회제도·총독·비밀 결사 등)를 문명 6 공식 UI API(`UnitManager.RequestOperation`, `CityManager.RequestOperation`, `UI.RequestPlayerOperation`) Lua 코드로 변환합니다.
   - 턴 종료를 막는 모든 팝업/선택 대기(기술·사회제도·생산·유닛 명령·외교 알림 등)를 자동 감지해 풀어주는 블로커 리졸버를 구현했습니다.
4. **턴 루프 & JSONL 텔레메트리 / 스톡피쉬 복기(Autopsy)** (`src/vic6/engine/mvp_runner.py`, `eval/telemetry.py`)
   - 매 턴 상태·승률·선택 이유·소요 시간을 `turn_trace.jsonl`에 기록하고, `vic6 autopsy`로 승률이 급락한 실수 턴(Blunder)을 자동 추출합니다.
5. **실제 TCP 루프백 가짜 FireTuner 서버** (`src/vic6/sim/fake_tuner_server.py`)
   - 문명 6 게임을 켜지 않고도 Linux 환경에서 실제 TCP 소켓 + 내장 Lua 5.1로 E2E 자동 테스트가 돌아가도록 검증 서버를 구축했습니다.

---

## 2. 💡 용어 쉬운 풀이

- **FireTuner TCP 바이너리 클라이언트**: 문명 6가 공식 지원하는 통신 통로(포트 `4318`)에 접속해, 게임 화면 정보를 읽고 정상적인 클릭 명령을 보내는 통역 프로그램입니다.
- **블로커 프로브 (Blocker Probe)**: 문명 6에서 "기술을 선택하세요", "도시 생산을 고르세요" 같은 알림이 남아 있으면 다음 턴 버튼이 안 눌립니다. 이런 막힘(블로커)을 미리 스캔해서 자동 해결해 주는 탐지기입니다.
- **액션 컴파일러 (Action Compiler)**: AI가 결정한 추상적 명령(예: "궁수 11번이 (4,2)를 사격하라")을 문명 6 게임 엔진이 알아듣는 Lua 코드 한 줄로 번역하는 변환기입니다.
- **텔레메트리 (Telemetry) & JSONL 로그**: 비행기 블랙박스처럼 매 턴 게임 상황, 승률 변화, AI 판단 근거를 한 줄씩 기록해 두는 파일입니다. 나중에 실수 복기와 Phase 5 로컬 AI 학습 데이터로 쓰입니다.
- **오토시 (Autopsy, 복기 분석)**: 게임이 끝난 뒤 블랙박스 로그를 훑어 "48턴에 승률이 -15% 급락했다(개척자 피랍)"처럼 패배 원인을 콕 집어 주는 체스 복기 기능입니다.
