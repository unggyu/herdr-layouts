# 출처와 라이선스

Herdr 앱의 기본 모드에서 파생한 레이아웃과 모드는 [herdrdev/herdr-app](https://github.com/herdrdev/herdr-app)의 Apache-2.0 코드를 기반으로 합니다. 해당 라이선스는 LICENSE에 보관합니다. 이 프로젝트의 변경 사항도 Apache-2.0 조건으로 제공합니다.

Mac Native Glass 레이아웃, 미리보기, `mac-native-*` 모드의 원출처는 **kppv/herdr-mac-native**입니다. 원본의 Apache-2.0 고지와 Lucide 아이콘의 ISC 고지는 [NOTICE](NOTICE)에 보존했습니다. [비교한 원본 커밋](https://github.com/kppv/herdr-mac-native/tree/7cd88bcd6de40c073918833761075177bfa83214)

이 브랜치는 원본 `layouts/mac-native-glass.json`에 터미널 우클릭 메뉴와 WSL 클립보드 모드를 연결하고, `mods/mac-native-tabs/main.js`에 탭 순서 이동 단축키 처리를 추가했습니다. 모드의 `cloned_from` 항목에는 기반이 된 Herdr 모드와 버전이 기록되어 있습니다. Sync panes의 라이선스는 `payload/mods/sync-panes/LICENSE`에 보존했습니다.

빌드에서 내려받는 Windows embedded Python의 라이선스는 생성된 ZIP의 `runtime/LICENSE.txt`에 포함됩니다. Python 실행 파일과 ZIP 배포 산출물은 Git에 넣지 않습니다.

`payload/mods/mac-native-pane-drag/pane.js`는 Herdr App 0.1.18의 기본 패인 헤더 원본입니다. 같은 폴더의 `main.js`에서 드래그 이벤트를 연결합니다.
