# Herdr Mac Native Glass Custom

Windows x64와 WSL에서 사용하는 Herdr 커스텀 레이아웃입니다. 원본의 유리 효과, 사이드바, 탭과 Files·Changes 패널을 유지하면서 `herdr-layouts`의 작업 흐름을 추가했습니다. [원본 kppv/herdr-mac-native](https://github.com/kppv/herdr-mac-native/tree/main)

| 기능 | 조작 |
|---|---|
| 탭 순서 이동 | 상단 탭 드래그 또는 `Ctrl+Shift+Alt+←/→` |
| 다른 탭으로 패인 이동 | 패인 헤더나 중앙 그립을 같은 공간의 다른 상단 탭으로 드래그 |
| 패인 그리드 켜기·끄기 | 현재 탭에서 `Ctrl+Shift+G` |
| 기본 앱으로 파일 열기 | 터미널에서 경로 선택 → 우클릭 → **기본 앱으로 열기** |
| 탐색기에서 파일 표시 | 경로 선택 → 우클릭 → **파일 탐색기에서 보기** 또는 `Ctrl+Shift+F12` |
| 터미널 ID 복사 | 터미널 우클릭 → **터미널 ID 복사** |
| 탭에 최신 Codex ID 붙여넣기 | 터미널 우클릭 → **현재 탭에 최신 Codex ID 붙여넣기** |
| pane에 최신 Codex ID 붙여넣기 | 터미널 우클릭 → **이 pane에 최신 Codex ID 붙여넣기** |
| 이전 Codex 세션 ID 붙여넣기 | 터미널 우클릭 → **Codex 세션 기록** → 제목과 UUID로 항목 선택 |
| Windows 클립보드의 텍스트·이미지 붙여넣기 | `Ctrl+V` 또는 `Ctrl+Shift+V` |
| 여러 pane에 동기 입력 | `Ctrl+Shift+Y` |

Herdr가 WSL의 Codex 세션을 확인하면 pane별로 제목과 UUID를 기록합니다. 탭 전체에 붙여넣을 때는 각 pane에 해당 pane의 최신 UUID가 들어갑니다. 붙여넣기는 Enter를 입력하지 않습니다. 기록은 Windows의 Herdr 앱 데이터에 저장되어 WSL, Herdr, PC 재시작 후에도 복원된 pane에서 사용할 수 있습니다. 첫 수집과 이후 변경 반영에는 시간이 걸릴 수 있습니다.

우클릭 메뉴의 **모든 스페이스의 모든 탭 복원**은 이 Herdr 코어에 저장된 모든 로컬 스페이스와 탭을 대상으로 합니다. **현재 탭 복원**은 선택한 탭만 대상으로 합니다. 두 항목은 비어 있는 셸마다 저장된 최신 ID로 `codex --yolo resume <ID>`를 입력하고 Enter를 보냅니다. 이미 프로그램이 실행 중이거나 초안이 있는 패널, 기록이 없는 패널은 건너뜁니다. **Codex 세션 ID** 메뉴에서는 현재 탭의 패널별 저장된 ID를 보고 선택해 붙여넣을 수 있습니다.

WSL 작업 경로는 파일을 열 때 확인합니다. 파일 열기는 선택한 텍스트를 사용합니다. 지원하는 형식에는 Windows 경로, `/mnt/c/...`, `/home/...`, 그리고 WSL Codex pane의 상대 경로가 포함됩니다.

이동한 패인은 대상 탭의 패인 오른쪽에 분할됩니다. 터미널과 프로그램은 계속 실행되며, 마지막 패인을 옮기면 비워진 탭이 사라집니다. 같은 탭 안에서 패인 위치를 바꿀 때는 헤더 중앙의 기존 그립을 사용하세요.

그리드를 켠 탭은 패인 4개까지 한 줄에 배치하고, 5~7개는 첫 줄에 4개, 마지막 줄에 나머지를 배치합니다. 8개가 되면 8열 한 줄로 재배치하고 이후 8개씩 다음 줄에 채웁니다. 새 패인은 끝에 붙고, 패인을 닫으면 남은 개수에 맞춰 다시 정렬합니다. 그리드를 끌 때는 현재 배치를 유지합니다.

각 줄의 패인이 그 줄의 전체 너비를 균등하게 나눕니다. 패인 7개라면 위 4개는 각각 1/4, 아래 3개는 각각 1/3 너비를 사용합니다.

## 빌드와 설치

Herdr 데스크톱 앱과 herdr-core를 Windows에 설치하고 앱을 한 번 실행하세요. WSL 연동에는 배포판의 `/usr/bin/python3`가 필요합니다.

```bash
git clone --branch mac-native-glass https://github.com/unggyu/herdr-layouts.git
cd herdr-layouts
python3 -m unittest discover -s tests
python3 build.py
```

빌드에는 Python 3.11 이상이 필요합니다. 첫 빌드에서는 `runtime.lock.json`에 지정된 Windows embedded Python을 내려받아 체크섬을 검증합니다. 기존 런타임을 사용하려면 `python3 build.py --runtime-dir /path/to/windows-embedded-python`을 실행하세요.

`dist/Herdr-Mac-Native-Glass-Custom.zip` 전체를 압축 해제하고 Windows에서 `install.cmd`를 실행하세요. 설치 시 덮어쓰는 파일은 Herdr 설정 폴더의 `backups/mac-native-glass-*/`에 저장합니다. Herdr가 실행 중이면 설치 프로그램이 `mac-native-glass`를 선택합니다. 앱이 닫혀 있다면 다음 실행에서 **설정 → Look**을 사용하세요.

## 관리

`payload/layouts/mac-native-glass.json`에 레이아웃을, `payload/mods/`에 모드를, `keys.patch.json`에 추가 단축키를 관리합니다. Glass 전용 단축키는 `mac-native-tabs` 모드에서 처리합니다. `terminals`와 `herdr-98`는 각각 기존 레이아웃을 관리합니다. 출처와 라이선스는 [NOTICE.md](NOTICE.md)를 참고하세요.
