# Vic6 Auto-Start (Pure UI Mod)

`Vic6AutoStart`는 문명 6 로딩 화면(`LoadScreen`)에서 로딩이 끝나자마자 **'게임 시작 / 계속하기'(`OnActivateButtonClicked`)를 게임 내부 Lua 이벤트로 즉시 눌러 주는 100% 순수 UI 로컬 모드**입니다.

- **세이브·공정성 영향 0%**: `<AffectsSavedGames>0</AffectsSavedGames>`, 게임플레이·안개(FoW)·밸런스를 일절 수정하지 않습니다.
- **버전 충돌 0%**: `uv run vic6 install-autostart-mod` 실행 시 사용자 PC에 설치된 최신 Steam 원본 `Base\Assets\UI\FrontEnd\LoadScreen.lua`를 읽어 하단에 30줄짜리 자동 진입 훅만 안전하게 덧붙입니다.
- **창 최소화·자리비움 완벽 대응**: Win32 마우스 클릭이나 포커스에 의존하지 않고 Civ 6 자체 `Events.LoadGameViewStateDone` 이벤트로 진입합니다.

## 1회 설치 방법 (Windows 11 PowerShell)

```powershell
uv run vic6 install-autostart-mod
```

설치 후 **문명 6 → 추가 콘텐츠 → 모드 → `Vic6 Auto-Start (UI Only)` 체크(활성화)**를 1회만 켜 두면 이후 모든 `uv run vic6 play --turbo --games N` 다중 판 실험에서 로딩 화면이 100% 자동 통과됩니다.

## 제거 방법

```powershell
uv run vic6 install-autostart-mod --uninstall
```
